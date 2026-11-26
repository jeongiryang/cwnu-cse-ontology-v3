"""Record student-visible chat streams in the private ledger of the serving environment."""
import asyncio
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import sqlite3
import time
import uuid
from contextlib import closing


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def without_tokens(value):
    if isinstance(value, list):
        return [without_tokens(item) for item in value]
    if isinstance(value, dict):
        hidden = {"conversation_id", "audit_id", "lease", "token"}
        location = value.get("loc")
        if isinstance(location, (list, tuple)) and any(part in hidden for part in location if isinstance(part, str)):
            hidden.add("input")
        return {key: without_tokens(item) for key, item in value.items() if key not in hidden}
    return value


class Ledger:
    def __init__(self, directory, environment, build):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.database = self.directory / "traffic.sqlite3"
        self.environment = environment
        self.build = build
        with closing(sqlite3.connect(self.database, timeout=5)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value BLOB NOT NULL)")
            db.execute("INSERT OR IGNORE INTO settings VALUES ('token_key',?)", (os.urandom(32),))
            self.secret = db.execute("SELECT value FROM settings WHERE key='token_key'").fetchone()[0]
            db.execute("""CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, environment TEXT NOT NULL, build TEXT NOT NULL, received_utc TEXT NOT NULL,
                path TEXT NOT NULL, question TEXT, previous_question TEXT, room_key TEXT, audit_key TEXT,
                finished_utc TEXT, http_status INTEGER, outcome TEXT, answer TEXT, first_ms REAL,
                complete_ms REAL, trace_json TEXT, result_json TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS request_time ON requests(received_utc)")
            db.execute("CREATE INDEX IF NOT EXISTS conversation ON requests(room_key,received_utc)")

    def key(self, value):
        if not isinstance(value, str) or not value:
            return None
        return hmac.new(self.secret, value.encode(), hashlib.sha256).hexdigest()

    def save(self, row):
        columns = tuple(row)
        names = ",".join(columns)
        updates = ",".join(f"{name}=excluded.{name}" for name in columns if name != "id")
        try:
            with closing(sqlite3.connect(self.database, timeout=3)) as db, db:
                db.execute(f"INSERT INTO requests ({names}) VALUES ({','.join('?' for _ in columns)}) "
                           f"ON CONFLICT(id) DO UPDATE SET {updates}", tuple(row.values()))
        except sqlite3.Error:
            logging.exception("Could not append to the traffic database")
            # Preserve the observation and keep the stream usable if SQLite is temporarily busy.
            try:
                with (self.directory / (row["id"] + ".jsonl")).open("a", encoding="utf8") as log:
                    log.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                logging.exception("Traffic checkpoint could not be persisted for request %s", row["id"])


class Journal:
    def __init__(self, application, ledger):
        self.application = application
        self.ledger = ledger

    async def __call__(self, scope, receive, send):
        path = scope.get("path")
        identity = [(b"x-cwnu-environment", self.ledger.environment.encode("ascii")),
                    (b"x-cwnu-build", self.ledger.build.encode("ascii"))]
        if os.environ.get("CWNU_SLOT"):
            identity.append((b"x-cwnu-slot", os.environ["CWNU_SLOT"].encode("ascii")))
        if scope["type"] == "http" and path == "/api/health":
            async def health(event):
                if event["type"] == "http.response.start":
                    event = {**event, "headers": [*event.get("headers", []), *identity]}
                await send(event)
            return await self.application(scope, receive, health)
        if scope["type"] != "http" or scope["method"] != "POST" or path not in ("/api/chat", "/api/audit"):
            return await self.application(scope, receive, send)
        started = time.monotonic()
        row = dict(id=uuid.uuid4().hex, environment=self.ledger.environment, build=self.ledger.build,
                   received_utc=utc(), path=path, outcome="received")
        await asyncio.to_thread(self.ledger.save, row.copy())
        incoming, buffer = bytearray(), bytearray()
        answers = []
        streaming = False
        first = None
        status = None
        last_save = started
        complete = False

        async def request():
            event = await receive()
            if path == "/api/chat" and event["type"] == "http.request":
                if len(incoming) <= 1024 * 1024:
                    incoming.extend(event.get("body", b"")[:1024 * 1024 + 1 - len(incoming)])
                if not event.get("more_body") and len(incoming) <= 1024 * 1024:
                    try:
                        body = json.loads(incoming)
                    except (ValueError, UnicodeError):
                        body = {}
                    if isinstance(body, dict):
                        row.update(question=body.get("question") if isinstance(body.get("question"), str) else None,
                                   previous_question=body.get("previous_question") if isinstance(body.get("previous_question"), str) else None,
                                   room_key=self.ledger.key(body.get("conversation_id")), audit_key=self.ledger.key(body.get("audit_id")))
                        await asyncio.to_thread(self.ledger.save, row.copy())
            return event

        def frame(raw):
            nonlocal first
            lines = raw.splitlines()
            kind = next((v[6:].strip() for v in lines if v.startswith(b"event:")), b"")
            payload = b"\n".join(v[5:].lstrip() for v in lines if v.startswith(b"data:"))
            if not payload:
                return
            try:
                data = json.loads(payload)
            except (ValueError, UnicodeError):
                logging.warning("Unreadable streaming event for request %s", row["id"])
                return
            if not isinstance(data, dict):
                return
            if kind == b"delta" and isinstance(data.get("text"), str):
                answers.append(data["text"])
                if first is None and data["text"].strip():
                    first = round((time.monotonic() - started) * 1000, 3)
            elif kind == b"conversation":
                row["room_key"] = self.ledger.key(data.get("id"))
            elif kind in (b"done", b"error"):
                row["outcome"] = kind.decode("ascii")
                row["trace_json"] = json.dumps(without_tokens({k: data[k] for k in ("trace", "timings", "type", "code", "detail") if k in data}),
                                               ensure_ascii=False)

        async def respond(event):
            nonlocal streaming, status, complete, last_save
            if event["type"] == "http.response.start":
                event = {**event, "headers": [*event.get("headers", []), *identity,
                         (b"x-cwnu-request-id", row["id"].encode("ascii"))]}
            await send(event)
            if event["type"] == "http.response.start":
                status = event["status"]
                headers = dict(event.get("headers", []))
                streaming = b"text/event-stream" in headers.get(b"content-type", b"")
            elif event["type"] == "http.response.body":
                buffer.extend(event.get("body", b""))
                if streaming:
                    while b"\n\n" in buffer:
                        packet, _, rest = buffer.partition(b"\n\n")
                        buffer[:] = rest
                        frame(packet)
                    if first is not None and ("first_ms" not in row or time.monotonic() - last_save >= 1):
                        row.update(first_ms=first, answer="".join(answers), http_status=status)
                        await asyncio.to_thread(self.ledger.save, row.copy())
                        last_save = time.monotonic()
                complete = not event.get("more_body")

        try:
            await self.application(scope, request, respond)
        finally:
            if not streaming and buffer:
                try:
                    data = json.loads(buffer)
                    if isinstance(data, dict):
                        if data.get("audit_id"):
                            row["audit_key"] = self.ledger.key(data["audit_id"])
                        fields = ("status", "coursework_status", "graduation_certification", "supported", "department",
                                  "rules", "pages", "code", "detail", "audit_trace")
                        row["result_json"] = json.dumps(without_tokens({k: data[k] for k in fields if k in data}), ensure_ascii=False)
                        detail = data.get("detail")
                        if path == "/api/chat" and status and status >= 400:
                            message = detail.get("message") if isinstance(detail, dict) else detail
                            if isinstance(message, str):
                                answers.append(message)
                except (ValueError, UnicodeError):
                    pass
            if row["outcome"] == "received":
                row["outcome"] = "http" if complete and not streaming else "interrupted"
            row.update(finished_utc=utc(), http_status=status, first_ms=first,
                       complete_ms=round((time.monotonic() - started) * 1000, 3), answer="".join(answers))
            await asyncio.shield(asyncio.to_thread(self.ledger.save, row))


def create():
    from evaluation.rc12_app import app
    environment = os.environ["CWNU_ENVIRONMENT"]
    served = Journal(app, Ledger(os.environ["CWNU_TRAFFIC_DIR"], environment, os.environ["V3_BUILD_ID"]))
    origin = os.environ.get("CWNU_STUDENT_ORIGIN")
    if environment == "public" and origin:
        from starlette.middleware.cors import CORSMiddleware
        return CORSMiddleware(served, allow_origins=[origin], allow_methods=["GET", "POST"],
                              allow_headers=["Content-Type", "ngrok-skip-browser-warning"], max_age=86400,
                              expose_headers=["x-cwnu-request-id", "x-cwnu-environment", "x-cwnu-build", "x-cwnu-slot"])
    return served

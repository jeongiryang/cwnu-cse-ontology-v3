"""Capture a sealed course-question bank in actual rooms without sharing an answer key with the app."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

import httpx

from evaluation.history_replay.replay import ask
from evaluation.qa_ledger import SCHEMA, packed, save


def append(path, record):
    with path.open("a", encoding="utf8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def room_history(records):
    prior = defaultdict(list)
    for row in records:
        turns = prior[row["build"], row["scene"]]
        yield {**row, "fixture": None, "primer": "\n".join(turns), "recorded_utc": row["started_utc"]}
        turns.append(row["question"] + " / " + row["answer"])


def run_name(seal, build):
    return f"catalogue-holdout-{seal[:12]}-{build}"


def capture(bank, seal, out, builds, sockets):
    raw = bank.read_bytes()
    sealed = json.loads(seal.read_bytes())
    if sha256(raw).hexdigest() != sealed["sha256"]:
        raise ValueError("The sealed question bank has changed")
    rooms = json.loads(raw)
    if len(rooms) != sealed["sessions"] or sum(map(len, rooms.values())) != sealed["turns"]:
        raise ValueError("Question count differs from the seal")
    out.mkdir(parents=True, exist_ok=True)
    identity = {"builds": builds, "inputs_sha256": sealed["sha256"], "edition": sealed["edition"]}
    identity_file = out / "identity.json"
    if identity_file.is_file() and json.loads(identity_file.read_bytes()) != identity:
        raise ValueError("Output belongs to another comparison")
    if not identity_file.exists():
        with identity_file.open("x", encoding="utf8") as f:
            json.dump(identity, f)
    if (out / "complete.json").exists():
        return
    if any((out / log).exists() for log in ("issued.jsonl", "first-responses.jsonl")):
        raise ValueError("Partial first attempts exist. Reconcile them before resuming a room")
    clients = []
    try:
        for build, socket in zip(builds, sockets, strict=True):
            client = httpx.Client(base_url="http://slot", transport=httpx.HTTPTransport(uds=str(socket)),
                                  trust_env=False, timeout=55)
            clients.append(client)
            health = client.get("/api/health").raise_for_status().json()
            if (health["build"] != build or health["answer_mode"] != "grounded_llm_stream"
                    or set(health["models"].values()) != {"qwen3.8:27b-q4_K_M"}):
                raise ValueError("Unexpected measured build or writer")
        for i, (room, turns) in enumerate(rooms.items()):
            room_ids = [None] * len(builds)
            for j, (key, question, *_) in enumerate(turns):
                order = list(range(len(builds)))
                if (i + j) % 2:
                    order.reverse()
                for arm in order:
                    row = {"key": key, "id": key, "scene": room, "turn": j + 1, "question": question,
                           "environment": "development", "build": builds[arm],
                           "started_utc": datetime.now(timezone.utc).isoformat()}
                    append(out / "issued.jsonl", row)
                    try:
                        result = ask(clients[arm], question, room_mode=True, room_id=room_ids[arm])
                        room_ids[arm] = result.pop("_room")
                        writer=result.get("writer") or {}
                        if writer.get("source")!="model_stream" or writer.get("model")!="qwen3.8:27b-q4_K_M":
                            result["verification_error"]="Unverified Korean model output"
                    except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
                        result = {"answer": "", "first_s": None, "done_s": None, "done": False,
                                  "error": f"{type(exc).__name__}: {exc}"}
                    append(out / "first-responses.jsonl", {**row, **result,
                           "finished_utc": datetime.now(timezone.utc).isoformat()})
                    if not room_ids[arm] and j + 1 < len(turns):
                        raise ValueError("Missing room id for the remaining turns")
    finally:
        for client in clients:
            client.close()
    log = (out / "first-responses.jsonl").read_bytes()
    records = [json.loads(row) for row in log.splitlines()]
    if len(records) != len(builds) * sealed["turns"]:
        raise ValueError("Missing first response")
    with sqlite3.connect(out / "attempts.sqlite3") as db:
        db.executescript(SCHEMA)
        for build in builds:
            label = run_name(sealed["sha256"], build)
            db.execute("INSERT OR IGNORE INTO runs VALUES (?,?)",
                       (label, packed(dict(environment="development", build=build, inputs_sha256=sealed["sha256"]))))
            for i, row in enumerate(room_history(r for r in records if r["build"] == build), 1):
                save(db, label, i, row)
    temp = out / "complete.pending"
    temp.write_text(json.dumps({**identity, "responses_sha256": sha256(log).hexdigest(), "n": len(records)}))
    temp.replace(out / "complete.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bank", "seal", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--build", action="append", required=True)
    parser.add_argument("--socket", type=Path, action="append", required=True)
    args = parser.parse_args()
    if len(args.build) != len(set(args.build)) or len(args.build) != len(args.socket):
        parser.error("Use one development socket for each distinct build")
    capture(args.bank, args.seal, args.output, args.build, args.socket)

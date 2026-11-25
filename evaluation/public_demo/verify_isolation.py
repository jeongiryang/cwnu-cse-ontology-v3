"""Measure the student URL with an idle and a busy development model, using archived questions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import Event
from time import monotonic, sleep

import httpx

from evaluation.university.report import distribution


def now():
    return datetime.now(timezone.utc).isoformat()


def client(url):
    return httpx.Client(base_url=url, timeout=55, follow_redirects=True, trust_env=False,
                        headers={"User-Agent": "Mozilla/5.0 (CWNU student demonstration)"})


def ask(c, text, *, room=None, audit=None, first_token=None):
    start, began = monotonic(), now()
    chunks, first, model, ticket, finished = [], None, None, None, False
    first_at, last_at = None, None
    payload = {"question": text, "conversation_id": room}
    if audit:
        payload["audit_id"] = audit
    with c.stream("POST", "/api/chat", json=payload) as response:
        response.raise_for_status()
        request_id = response.headers["x-cwnu-request-id"]
        environment, version = (response.headers["x-cwnu-environment"], response.headers["x-cwnu-build"])
        event = ""
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            if not line.startswith("data: "):
                continue
            data = json.loads(line[6:])
            if event == "conversation":
                ticket = data["id"]
            elif event == "delta":
                chunks.append(data["text"])
                if data["text"].strip():
                    last_at = now()
                if first is None and data["text"].strip():
                    first = monotonic() - start
                    first_at = last_at
                    if first_token:
                        first_token()
            elif event == "done":
                finished = True
                model = data["trace"]["writer"]
            elif event == "error":
                raise RuntimeError(f"Student stream {request_id} failed: {data.get('code')}")
    if not (finished and first is not None and model["source"] == "model_stream" and ticket):
        raise RuntimeError("Incomplete student stream " + request_id)
    answer = "".join(chunks)
    return dict(request_id=request_id, environment=environment, build=version, question=text, answer=answer,
                received_utc=began, first_s=round(first, 4), done_s=round(monotonic()-start, 4),
                finished_utc=now(), first_token_utc=first_at, last_token_utc=last_at,
                chunks=len(chunks), answer_chars=len(answer),
                answer_sha256=sha256(answer.encode()).hexdigest()), ticket


def check_stored(root, row):
    path = root / row["environment"] / "traffic.sqlite3"
    from contextlib import closing
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        for _ in range(40):
            value = db.execute("SELECT environment,build,question,answer,received_utc,finished_utc,outcome "
                               "FROM requests WHERE id=?", (row["request_id"],)).fetchone()
            if value and value[5]:
                if value[:4] != (row["environment"], row["build"], row["question"], row["answer"]) or value[6] != "done":
                    raise ValueError("Journal differs from actual HTTP stream " + row["request_id"])
                return
            sleep(.1)
    raise ValueError("Missing completed HTTP entry " + row["request_id"])


def run(public, development, root, output, repeats):
    manifest = Path(__file__).resolve().parents[2] / "reports/history-replay/manifest.json.gz"
    archived = {r["id"]: r["question"] for r in json.loads(gzip.decompress(manifest.read_bytes()))}
    ids = ["COMMON-L1-001", "COMMON-L1-002", "COMMON-L1-003", "COMMON-L1-004"]
    output.mkdir(parents=True, exist_ok=False)
    results = []

    def record(row):
        check_stored(root, row)
        with (output / "responses.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        results.append(row)

    def load_worker(ready, stop):
        received = []
        with client(development) as dev:
            while not stop.is_set():
                row, _ = ask(dev, archived["I4-259"], first_token=ready.set)
                received.append(row)
        return received

    with client(public) as live, ThreadPoolExecutor(max_workers=1) as pool:
        for repeat in range(repeats):
            for i, key in enumerate(ids):
                order = ("idle", "busy") if (repeat+i) % 2 == 0 else ("busy", "idle")
                for mode in order:
                    ready, stop, background = Event(), Event(), None
                    if mode == "busy":
                        background = pool.submit(load_worker, ready, stop)
                    try:
                        if background and not ready.wait(45):
                            raise RuntimeError("Development did not begin streaming")
                        row, _ = ask(live, archived[key])
                        row.update(condition=mode, student_condition=key, repeat=repeat+1)
                        record(row)
                    finally:
                        stop.set()
                        if background:
                            dev_rows = background.result()
                            for dev in dev_rows:
                                record({**dev,"condition":"development_load","student_condition":"I4-259","repeat":repeat+1})
                    if mode == "busy" and not any(d["received_utc"] < row["finished_utc"] and
                                                  d["finished_utc"] > row["received_utc"] for d in dev_rows):
                        raise ValueError("No real overlap with development")
    arms = {}
    for mode in ("idle", "busy"):
        arm = [r for r in results if r["condition"] == mode]
        arms[mode] = {"n": len(arm), **{f: distribution([r[f] for r in arm]) for f in ("first_s","done_s","answer_chars")}}
    from evaluation.campus_breadth.publication import speed_findings
    proof = {"public_url": public, "development_url": development, "arms": arms,
             "real_development_streams":sum(r["condition"]=="development_load" for r in results),
             "journal_matches":len(results), "material_latency_increases":speed_findings(arms,"idle","busy")}
    (output / "results.json").write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(proof,ensure_ascii=False),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("public"); p.add_argument("development")
    p.add_argument("root", type=Path); p.add_argument("output", type=Path)
    p.add_argument("--repeats", type=int, default=5)
    run(**vars(p.parse_args()))

"""Verify a staged or live release with a public question and a synthetic transcript."""
import json
import hashlib
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

root = Path(__file__).resolve().parents[2]
base, revision = sys.argv[1:3]
capture = os.environ.get("DEMO_CHECK_ARCHIVE")
if capture:
    capture = Path(capture) / os.environ["DEMO_CHECK_PHASE"]
    capture.mkdir(mode=0o700, parents=True, exist_ok=True)

def record(name, payload):
    if capture:
        with (capture / name).open("a", encoding="utf8") as target:
            target.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")

with httpx.Client(base_url=base, timeout=25, trust_env=False,
                  headers={"ngrok-skip-browser-warning": "demo-check"}) as client:
    for attempt in range(45):
        try:
            health = client.get("/api/health")
            health.raise_for_status()
            info = health.json()
            if (info["build"] == revision and info["source_pages"] == 615 and info.get('excerpt_pages') == 19 and info["courses"] > 300
                and set(info["models"].values()) == {"qwen3.8:27b-q4_K_M"}):
                break
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Release or curriculum health check failed")
    if httpx.URL(base).host == "127.0.0.1":
        tags = client.get("http://127.0.0.1:18986/api/tags").raise_for_status().json()["models"]
        adapter = client.get("http://127.0.0.1:19804/health").raise_for_status().json()
        if not any(row["name"] == "qwen3.8:27b-q4_K_M" for row in tags):
            raise RuntimeError("November demo model is unavailable")
        if adapter["adapter"] != info["distilled_planner"]["adapter"]:
            raise RuntimeError("Unexpected distilled model revision")
    for source in ("/source.pdf","/university-source.pdf"):
        response=client.get(source,headers={"Range":"bytes=0-4"})
        response.raise_for_status()
        if response.content[:5]!=b"%PDF-":raise RuntimeError(f"PDF unavailable: {source}")
    departments=client.get("/api/departments").raise_for_status().json()
    if not {"컴퓨터공학과","간호학과"}.issubset(departments):
        raise RuntimeError("Department selection unavailable")
    case = json.loads((root / "evaluation/transcripts/cases.json").read_text())[0]
    with (root / "evaluation/transcripts" / case["file"]).open("rb") as book:
        response = client.post("/api/audit", data=case["form"],
                               files={"workbook": ("synthetic.xlsx", book)})
    response.raise_for_status()
    audit = response.json()
    record("workbooks.jsonl", {"id":case["id"],"build":revision,"form":case["form"],"expected":case["expected"],
           "sha256":hashlib.sha256((root/"evaluation/transcripts"/case["file"]).read_bytes()).hexdigest(),
           "actual":{k:v for k,v in audit.items() if k!="audit_id"},
           "differences":[] if audit.get("status")==case["expected"] else ["status"]})
    if audit["status"] != case["expected"] or not audit.get("audit_id"):
        raise RuntimeError("Transcript classification failed")
    question = {"question": "2026학번 컴퓨터공학과 단일전공의 졸업 최소학점은 몇 학점인가요?"}
    sys.path.insert(0,str(root))
    from evaluation.history_replay.replay import ask
    entry={**question,"id":"COMMON-L1-001","key":"4def3c9df9a59e9ffd2e","fixture":None,"primer":"",
           "build":revision,"recorded_utc":datetime.now(timezone.utc).isoformat()}
    record("issued.jsonl",entry)
    try:
        observation=ask(client,question["question"])
    except Exception as exc:
        record("responses.jsonl",{**entry,"done":False,"error":type(exc).__name__})
        raise
    record("responses.jsonl",{**entry,**observation})
    if not observation["done"] or observation["first_s"] is None or "130" not in observation["answer"]:
        raise RuntimeError("Streamed graduation credits check failed")
print("Verified release, graph, PDF, transcript and streamed answer", revision[:12])

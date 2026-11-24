"""Verify a staged or live release with a public question and a synthetic transcript."""
import json
import sys
import time
from pathlib import Path

import httpx

root = Path(__file__).resolve().parents[2]
base, revision = sys.argv[1:3]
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
    if audit["status"] != case["expected"] or not audit.get("audit_id"):
        raise RuntimeError("Transcript classification failed")
    question = {"question": "2026학번 컴퓨터공학과 단일전공의 졸업 최소학점은 몇 학점인가요?"}
    with client.stream("POST", "/api/chat", json=question) as response:
        response.raise_for_status()
        if "text/event-stream" not in response.headers.get("content-type", ""):
            raise RuntimeError("Missing stream")
        body, event, done = [], "", False
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event == "error":
                    raise RuntimeError("Chat returned an error")
                if event == "delta":
                    body.append(data["text"])
                if event == "done":
                    done = True
        if not done or not body or "130" not in "".join(body):
            raise RuntimeError("Streamed graduation credits check failed")
print("Verified release, graph, PDF, transcript and streamed answer", revision[:12])

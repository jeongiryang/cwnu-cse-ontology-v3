"""Log every first response and visible SSE delta on the same single connection."""
import argparse
import json
from pathlib import Path
from time import perf_counter
import httpx

root = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("base")
parser.add_argument("output", type=Path)
args = parser.parse_args()
args.output.parent.mkdir(parents=True, exist_ok=True)
def write(f, value):
    f.write(json.dumps(value, ensure_ascii=False) + "\n")
    f.flush()
with httpx.Client(base_url=args.base, trust_env=False, timeout=150,
                  headers={"ngrok-skip-browser-warning":"public-demo-evaluation"}) as client, args.output.open("x",encoding="utf-8") as out:
    build = client.get("/api/health").json()["build"]
    for case in json.loads((root/"evaluation/public_demo/questions.json").read_text(encoding="utf-8")):
        started=perf_counter(); first=None; text=[]; trace={}; timings={}; pages=[]; error=None; done=False
        try:
            with client.stream("POST","/api/chat",json={"question":case["question"]}) as response:
                response.raise_for_status()
                event=""
                for line in response.iter_lines():
                    if line.startswith("event: "):event=line[7:]
                    if not line.startswith("data: "):continue
                    data=json.loads(line[6:])
                    if event=="delta" and data["text"]:
                        if first is None:first=perf_counter()-started
                        text.append(data["text"])
                    elif event=="sources":pages=data["pages"]
                    elif event=="done":done=True;timings=data["timings"];trace=data["trace"]
                    elif event=="error":error=data
        except httpx.HTTPError as exc:error=str(exc)
        write(out,dict(**case,build=build,answer="".join(text),first_s=round(first,3) if first is not None else None,
                       done_s=round(perf_counter()-started,3),done=done,source_pages=pages,
                       routes=trace.get("routes",[]),fields=trace.get("fields",[]),validation=trace.get("validation",[]),
                       intent=trace.get("intent",{}),timings=timings,error=error))

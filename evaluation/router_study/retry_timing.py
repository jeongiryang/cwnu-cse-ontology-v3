"""Read durations of identifiable final writer retries from the study's own isolated Ollama service."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import subprocess


def http_chat_calls(unit, received, finished):
    start=datetime.fromisoformat(received).timestamp()
    end=datetime.fromisoformat(finished).timestamp()
    proc=subprocess.run(["journalctl","--user","-u",unit,"--since",f"@{int(start)}",
                         "--until",f"@{int(end)+1}","--no-pager","-o","json"],
                        check=True,capture_output=True,text=True)
    calls=[]
    for line in proc.stdout.splitlines():
        record=json.loads(line)
        done=int(record["__REALTIME_TIMESTAMP"])/1_000_000
        if not start<=done<=end:
            continue
        m=re.search(r'\[GIN\].*?\|\s*200\s*\|\s*([\d.]+)(ns|µs|μs|ms|s)\s*\|.*POST\s+"/api/chat"',record["MESSAGE"])
        if m:
            seconds=float(m[1])*{"ns":1e-9,"µs":1e-6,"μs":1e-6,"ms":.001,"s":1}[m[2]]
            # Millisecond UTC timestamps on the HTTP journal can round the start down.
            if done-seconds >= start-.003:
                calls.append({"ended_unix":done,"seconds":seconds})
    return calls


def audit(root, origins, unit):
    output=[]
    for line in (root/"results/first-answers.jsonl").read_text(encoding="utf8").splitlines():
        row=json.loads(line)
        writer=row["trace"].get("writer") or {}
        sections=writer.get("verified_sections",[])
        attempts=writer.get("field_stream_retries",0)
        regenerated=sum(max(0,v.get("generations",1)-1) for v in sections)
        if not (attempts or regenerated):
            continue
        with sqlite3.connect((origins/row["arm"]/"traffic/traffic.sqlite3").resolve().as_uri()+"?mode=ro",uri=True) as db:
            time=db.execute("SELECT received_utc,finished_utc FROM requests WHERE id=?",(row["request_id"],)).fetchone()
        http=http_chat_calls(unit,*time) if time else []
        retry_seconds=None
        # The last section is the last model call. Earlier sections must have streamed on their first attempt
        # to ascribe all repeat time to a uniquely identified suffix of this single outstanding request.
        if (sections and all(s.get("streamed") and s.get("generations",1)==1 for s in sections[:-1])
                and not sections[-1].get("streamed") and attempts <= 1):
            n=attempts+regenerated
            if n and len(http)>=len(sections)+n:
                retry_seconds=sum(x["seconds"] for x in http[-n:])
        output.append({"id":row["id"],"request":row["request_id"],"arm":row["arm"],
                       "writer_retries":attempts+regenerated,"done_seconds":row["done_s"],
                       "http_calls":http,"identifiable_retry_seconds":retry_seconds})
    dest=root/"review/writer-retry-duration.json"
    dest.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf8")
    print(len(output),sum(r["identifiable_retry_seconds"] is not None for r in output))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("round",type=Path)
    parser.add_argument("origin_directory",type=Path)
    parser.add_argument("ollama_unit")
    opts=parser.parse_args()
    audit(opts.round,opts.origin_directory,opts.ollama_unit)

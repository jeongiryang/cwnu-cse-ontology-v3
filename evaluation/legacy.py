"""Capture RC12's original streamed UI protocol from a local, unmodified checkpoint."""
import argparse
import json
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx
from .run import HERE,read,stamp

BUILD="cf47dec3ad543607"

def capture(url,path):
    endpoint=urlsplit(url)
    if endpoint.hostname not in ("127.0.0.1","localhost","::1"):raise ValueError("Use a local restored checkpoint")
    with httpx.Client(base_url=url,timeout=120,trust_env=False) as client:
        version=client.get("/healthz").json()
        if version.get("build_id")!=BUILD or version.get("version")!="0.14.0rc12":raise ValueError("Different archived build")
        if not client.get("/readyz").json().get("ready"):raise ValueError("Checkpoint is not ready")
        with path.open("x",encoding="utf-8",newline="\n") as out:
            def write(row):out.write(json.dumps(row,ensure_ascii=False)+"\n");out.flush()
            items=[q for q in read(HERE/"questions.json") if q["group"]=="교수"]
            write({"run":{"build":version,"cases":len(items),"started_at":stamp(),"concurrency":1}})
            for case in items:
                start=perf_counter()
                def elapsed():return round(1000*(perf_counter()-start),1)
                row={"id":case["id"],"question":case["question"],"started_at":stamp(),"text":"","first_text_ms":None,"chunks":0,"outcome":"incomplete"}
                try:
                    with client.stream("POST","/api/b",headers={"Origin":url,"Accept":"application/x-ndjson; progress=1"},json={"question":case["question"]}) as reply:
                        reply.raise_for_status()
                        for line in reply.iter_lines():
                            if not line:continue
                            data=json.loads(line);typ=data.get("type")
                            if typ=="answer_reset":row["text"]=""
                            elif typ=="answer_delta" and data.get("text"):
                                row["chunks"]+=1;row["text"]+=data["text"]
                                if row["first_text_ms"] is None:row["first_text_ms"]=elapsed()
                            elif isinstance(data.get("response"),dict):
                                response=data["response"]
                                row["text"]=response.get("answer") or row["text"]
                                row["status"]=response.get("status");row["outcome"]="done" if row["text"] else "empty"
                                row["diagnostics"]=data.get("diagnostics");row["server_timing"]=data.get("timing")
                                if row["text"] and row["first_text_ms"] is None:row["first_text_ms"]=elapsed()
                            elif typ=="error":row["outcome"]="error";row["error"]=data
                except Exception as exc:row.update(outcome="transport_error",error=str(exc))
                row["total_client_ms"]=elapsed()
                write(row)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--url",required=True);p.add_argument("--output",type=Path,required=True)
    args=p.parse_args();capture(args.url,args.output)

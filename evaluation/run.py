"""Capture each first result at the same public HTTP entry points students use."""
import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from time import perf_counter

import httpx

HERE = Path(__file__).resolve().parent

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def stamp():
    return datetime.now(timezone.utc).isoformat()

async def chat(http, item):
    started = perf_counter()
    def elapsed():
        return round((perf_counter()-started)*1000,1)
    result = {"id":item["id"],"question":item["question"],"started_at":stamp(),"text":"",
              "pages":[],"rows":[],"status_events":[],"chunks":0,"first_text_ms":None,"outcome":"incomplete"}
    event = None
    try:
        async with http.stream("POST","/api/chat",json={"question":item["question"]}) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("event:"):
                    event=line[6:].strip()
                if not line.startswith("data:"):
                    continue
                payload=json.loads(line[5:])
                if event=="delta" and payload["text"]:
                    if result["first_text_ms"] is None:result["first_text_ms"]=elapsed()
                    result["text"]+=payload["text"];result["chunks"]+=1
                elif event=="sources":result["pages"]=payload["pages"]
                elif event=="rows":result["rows"]=payload["rows"]
                elif event=="status":result["status_events"].append({"elapsed_ms":elapsed(),**payload})
                elif event in ("done","error"):
                    result["outcome"]=event;result["terminal"]=payload
    except Exception as exc:
        result["outcome"]="transport_error";result["detail"]=f"{type(exc).__name__} {exc}"
    result["total_client_ms"]=elapsed()
    return result

async def transcript(http,item):
    with (HERE/"transcripts"/item["file"]).open("rb") as f:
        start=perf_counter()
        try:
            reply=await http.post("/api/audit",data=item["form"],files={"workbook":(item["file"],f,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
            reply.raise_for_status()
            actual=reply.json()
        except Exception as exc:
            return {"id":item["id"],"passed":False,"error":str(exc)}
    differences=[]
    if item["expected"]!=actual.get("status"):
        differences.append({"key":"overall","expected":item["expected"],"actual":actual.get("status")})
    by_key={r["key"]:r for r in actual.get("rules",[])}
    for key,fields in item["rules"].items():
        for field,expected in fields.items():
            got=by_key.get(key,{}).get(field)
            if got!=expected:differences.append({"key":f"{key}.{field}","expected":expected,"actual":got})
    if item.get("issue") and not any(item["issue"] in x["reason"] for x in actual.get("issues",[])):
        differences.append({"key":"issue","expected":item["issue"],"actual":actual.get("issues")})
    return {"id":item["id"],"title":item["title"],"passed":not differences,"differences":differences,
            "expected":item["expected"],"actual":actual,"total_client_ms":round(1000*(perf_counter()-start),1)}

async def run(args):
    path=args.output.resolve()
    path.parent.mkdir(parents=True,exist_ok=True)
    items=read(HERE/("questions.json" if args.kind=="chat" else "transcripts/cases.json"))
    if args.ids:
        selected=set(args.ids.split(","));items=[i for i in items if i["id"] in selected]
        if len(items)!=len(selected):raise ValueError("Unknown case id")
    async with httpx.AsyncClient(base_url=args.url,trust_env=False,timeout=httpx.Timeout(180,connect=6)) as http:
        health=await http.get("/api/health");health.raise_for_status()
        if health.json()["source_pages"]!=19:raise ValueError("Wrong graph")
        gate=asyncio.Semaphore(args.concurrency)
        with path.open("x",encoding="utf-8",newline="\n") as out:
            def write(record):
                out.write(json.dumps(record,ensure_ascii=False,allow_nan=False)+"\n");out.flush()
            write({"run":{"snapshot":subprocess.check_output(["git","rev-parse","HEAD"],cwd=HERE,text=True).strip(),"started_at":stamp(),
                          "models":health.json()["models"],"cases":len(items),"concurrency":args.concurrency,"kind":args.kind}})
            async def one(item):
                async with gate:
                    row=await (chat(http,item) if args.kind=="chat" else transcript(http,item))
                    write(row)
            await asyncio.gather(*(one(i) for i in items))
    from .qa_history import REPORTS,build
    if path.is_relative_to(REPORTS) and path.suffix.lower()==".jsonl":
        build()

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind",choices=["chat","excel"])
    parser.add_argument("--url",required=True);parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--ids",help="comma-separated cases for repeated timing panels")
    parser.add_argument("--concurrency",type=int,choices=[1,4],default=1)
    asyncio.run(run(parser.parse_args()))

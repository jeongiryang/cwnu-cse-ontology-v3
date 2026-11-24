"""Replay archived input only, one request at a time, against the pinned production release."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from time import perf_counter
import httpx

def read(path):return json.loads(path.read_bytes())
def append(path,value):
    with path.open("a",encoding="utf-8",newline="\n") as f:
        f.write(json.dumps(value,ensure_ascii=False,separators=(",",":"))+"\n")
        f.flush()
def upload(client, root, sheet, dossier):
    path=(root/sheet["file"]).resolve()
    if sheet.get("reconstructed") and not path.is_file():
        root=(dossier/"fixtures").resolve()
        path=(root/Path(sheet["file"]).name).resolve()
    if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest()!=sheet["sha256"]:
        raise ValueError("Frozen workbook digest mismatch")
    t=perf_counter()
    with path.open("rb") as f:
        reply=client.post("/api/audit",data=sheet["form"],files={"workbook":(path.name,f)})
    reply.raise_for_status()
    result=reply.json()
    cap=result.pop("audit_id")
    return cap,result,round(perf_counter()-t,4)
def compare_sheet(sheet,actual):
    diff=[]
    def compare(field,expected,got):
        if isinstance(expected,list) and isinstance(got,list):expected,got=sorted(expected),sorted(got)
        if expected!=got:diff.append({"field":field,"expected":expected,"actual":got})
    compare("status",sheet["expected"],actual.get("status"))
    by_key={r["key"]:r for r in actual.get("rules",[])}
    for key,fields in sheet["rules"].items():
        for field,expected in fields.items():compare(key+"."+field,expected,by_key.get(key,{}).get(field))
    if sheet.get("issue") and not any(sheet["issue"] in a["reason"] for a in actual.get("issues",[])):
        diff.append({"field":"issues","expected":sheet["issue"]})
    return diff
def ask(client,question,ticket=None,anchor="",*,room_mode=False,room_id=None):
    t=perf_counter();first=None;parts=[];pages=[];trace={};timings={};error=None;done=False
    payload={"question":question,"previous_question":anchor}
    if room_mode:
        payload={"question":question,"conversation_id":room_id}
    observed_room=None;room_state={}
    if ticket:payload["audit_id"]=ticket
    with client.stream("POST","/api/chat",json=payload) as resp:
        resp.raise_for_status()
        if "text/event-stream" not in resp.headers.get("content-type",""):raise RuntimeError("Expected SSE response")
        event=""
        for line in resp.iter_lines():
            if line.startswith("event: "):event=line[7:]
            if not line.startswith("data: "):continue
            item=json.loads(line[6:])
            if event=="delta" and item["text"]:
                if first is None and item["text"].strip():first=perf_counter()-t
                parts.append(item["text"])
            elif event=="conversation":observed_room=item.get("id")
            elif event=="sources":pages=item["pages"]
            elif event=="done":
                done=True;trace=item.get("trace",{});timings=item.get("timings",{});room_state=item.get("conversation",{})
            elif event=="error":
                error={k:item.get(k) for k in ("stage","type","detail","code","partial")}
                trace=item.get("trace",{});timings=item.get("timings",{})
    if room_mode and (not observed_room or room_id and room_id!=observed_room):raise RuntimeError("Room identity changed")
    return {**({"_room":observed_room,"room_state":room_state} if room_mode else {}),"trace":trace,"recorded_utc":datetime.now(timezone.utc).isoformat(),"answer":"".join(parts),"done":done,"error":error,"source_pages":pages,"routes":trace.get("routes",[]),
            "writer":trace.get("writer"),"intent_route":(trace.get("intent") or {}).get("route"),"fields":trace.get("fields",[]),"validation":trace.get("validation",[]),"interview_refs":trace.get("interview_refs",[]),
            "evidence_ids":[v["id"] for v in trace.get("evidence",[]) if isinstance(v,dict) and "id" in v],
            "followup_anchor":trace.get("followup_anchor",""),"first_s":round(first,4) if first is not None else None,
            "done_s":round(perf_counter()-t,4),"timings":timings}
def main():
    p=argparse.ArgumentParser()
    for arg in ("directory","root"):p.add_argument(arg,type=Path)
    p.add_argument("build");p.add_argument("--production",default="http://127.0.0.1:19929")
    p.add_argument("--transcripts",default="http://127.0.0.1:19853")
    p.add_argument("--rooms",action="store_true",help="Use the normal browser conversation API, starting a fresh room per scenario")
    p.add_argument("--config-reference",help="Compare the candidate model and curriculum configuration with the live release")
    p.add_argument("--grounded-writer",help="Verify the single named output model and LLM-only mode; retain all other live settings")
    p.add_argument("--lookup-writer",help="Expected optional output model for field lookups")
    p.add_argument("--interview-edition",help="Check the explicitly staged graph edition against its source document")
    p.add_argument('--ledger',type=Path,help='Append this run to a shared private SQLite evaluation ledger')
    args=p.parse_args();root=args.root.resolve();d=args.directory
    cases=read(d/"cases.json");sheets=read(d/"sheets.json")
    log=d/"responses.jsonl";sheet_log=d/"workbooks.jsonl"
    ready={v["key"] for v in (map(json.loads,log.read_bytes().splitlines()) if log.exists() else [])}
    stamped={v["id"] for v in (map(json.loads,sheet_log.read_bytes().splitlines()) if sheet_log.exists() else [])}
    tickets={}
    with httpx.Client(base_url=args.production,trust_env=False,timeout=130) as prod, httpx.Client(base_url=args.transcripts,trust_env=False,timeout=130) as iso:
        def verify_build():
            checks=[client.get("/api/health").raise_for_status().json() for client in (prod,iso)]
            if checks[0]!=checks[1] or checks[0]["build"]!=args.build:raise RuntimeError("Release identity changed")
            identity=checks[0]["distilled_planner"]
            if not identity.get("adapter") or not identity.get("base"):raise RuntimeError("Missing planner identity")
            if args.config_reference:
                reference=prod.get(args.config_reference.rstrip("/")+"/api/health").raise_for_status().json()
                expected={k:v for k,v in reference.items() if k!="build"}
                actual={k:v for k,v in checks[0].items() if k!="build"}
                if args.grounded_writer:
                    expected["answer_mode"]="grounded_llm_stream"
                    expected["models"]={**expected["models"],"answer":args.grounded_writer}
                if args.lookup_writer:
                    expected["models"]={**expected["models"],"lookup_answer":args.lookup_writer}
                if args.interview_edition:
                    from curriculum.interview_graph import edition
                    digest, policies=edition()
                    if digest!=args.interview_edition:raise ValueError("Wrong interview edition")
                    expected["interview_graph"]={"edition":digest,"policies":len(policies)}
                if actual!=expected:raise RuntimeError("Candidate configuration differs from the live release")
        verify_build()
        def ensure_upload(fx):
            cap,data,elapsed=upload(iso,root,sheets[fx],d);tickets[fx]=cap
            if fx not in stamped:
                append(sheet_log,dict(id=fx,build=args.build,form=sheets[fx]["form"],sha256=sheets[fx]["sha256"],
                       expected=sheets[fx]["expected"],actual=data,differences=compare_sheet(sheets[fx],data),elapsed_s=elapsed))
                stamped.add(fx)
        for fx in sheets:ensure_upload(fx)
        for i,case in enumerate(cases):
            if case["key"] in ready:continue
            if i%100==0:verify_build()
            fx=case["fixture"];client=iso if fx else prod
            item={k:case[k] for k in ("key","id","question","fixture","primer")};item.update(build=args.build)
            room_id=None
            def ask_with_file(text,anchor=""):
                try:return ask(client,text,tickets.get(fx),anchor,room_mode=args.rooms,room_id=room_id)
                except httpx.HTTPStatusError as exc:
                    if not fx or exc.response.status_code!=410:raise
                    ensure_upload(fx)
                    item["refreshed_expired_file"]=True
                    if room_id:raise RuntimeError("Attached file expired during the sealed conversation") from exc
                    return ask(client,text,tickets[fx],anchor,room_mode=args.rooms)
            start=perf_counter()
            try:
                anchor=""
                if case["primer"]:
                    item["prior"]=ask_with_file(case["primer"])
                    room_id=item["prior"].pop("_room",None)
                    if not item["prior"]["done"]:raise RuntimeError("Prior turn did not complete")
                    anchor=item["prior"]["followup_anchor"]
                start=perf_counter()
                answer=ask_with_file(case["question"],anchor)
                answer.pop("_room",None)
                item.update(answer)
                if args.grounded_writer and answer["done"]:
                    writer=answer.get("writer") or {}
                    if writer.get("source")!="model_stream" or writer.get("model") not in {args.grounded_writer,args.lookup_writer} or not writer.get("chunks"):
                        raise RuntimeError("Missing evidence of live writer tokens")
            except (httpx.HTTPError,ValueError,RuntimeError) as e:
                item.setdefault("answer","")
                item.setdefault("recorded_utc",datetime.now(timezone.utc).isoformat())
                item.setdefault("done_s",round(perf_counter()-start,4))
                item.update(done=False,error={"stage":"stream","type":type(e).__name__,"detail":str(e)[:200]})
            append(log,item)
        verify_build()
        from evaluation.qa_ledger import SCHEMA,current
        import sqlite3
        ledger=args.ledger or d/"evaluation.sqlite3"
        ledger.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(ledger) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            current(db,d,args.build+"/"+d.name)
        print("Completed",len(cases),"recorded input scenarios and",len(stamped),"workbook forms",flush=True)
if __name__=="__main__":main()

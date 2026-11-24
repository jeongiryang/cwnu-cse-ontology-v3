"""Replay real multi-turn student scenarios, with a separate room for every student."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import httpx

from evaluation.history_replay.replay import append


def capture(client,packet):
    start=perf_counter()
    first=None; answer=[]; pages=[];trace={};timings={};room_state={};error=None;done=False;room=None;event=""
    with client.stream("POST","/api/chat",json=packet) as response:
        response.raise_for_status()
        if "text/event-stream" not in response.headers.get("content-type",""):raise ValueError("Missing SSE")
        for line in response.iter_lines():
            if line.startswith("event: "):event=line[7:]
            if not line.startswith("data: "):continue
            body=json.loads(line[6:])
            if event=="conversation":room=body["id"]
            if event=="sources":pages=body.get("pages",[])
            if event=="delta":
                if first is None and body["text"].strip():first=perf_counter()-start
                answer.append(body["text"])
            if event in ("done","error"):
                done=event=="done"
                trace=body.get("trace",{});timings=body.get("timings",{});room_state=body.get("conversation",{})
                if not done:error={k:body.get(k) for k in ("type","stage","code","detail")}
    return room,{"recorded_utc":datetime.now(timezone.utc).isoformat(),"answer":"".join(answer),"done":done,
                 "first_s":round(first,4) if first is not None else None,"done_s":round(perf_counter()-start,4),
                 "error":error,"source_pages":pages,"trace":trace,"routes":trace.get("routes",[]),
                 "writer":trace.get("writer"),"timings":timings,"room_state":room_state,"interview_refs":trace.get("interview_refs",[]),
                 "followup_anchor":trace.get("followup_anchor","")}


def main():
    parser=argparse.ArgumentParser()
    for arg in ("scenarios","directory"):parser.add_argument(arg,type=Path)
    parser.add_argument("--endpoint",required=True)
    parser.add_argument("--build",required=True)
    parser.add_argument("--mode",required=True,choices=("anchor","room"))
    parser.add_argument("--sheets",type=Path,help="Sealed workbook inputs for conversations with an attachment")
    a=parser.parse_args()
    a.directory.mkdir(parents=True,exist_ok=True)
    cases=[];scenarios=json.loads(a.scenarios.read_bytes())
    sheets=json.loads(a.sheets.read_bytes()) if a.sheets else {}
    for session in scenarios:
        fixture=session.get("fixture")
        if fixture and fixture not in sheets:raise ValueError("Unknown conversation workbook")
        keys=[];earlier=[]
        for i,turn in enumerate(session["turns"],1):
            identifier=f"{session['id']}-{i}"
            condition=[identifier,*earlier,turn["question"]]
            if fixture:condition.extend([fixture,sheets[fixture]["sha256"],sheets[fixture]["form"]])
            key=sha256(json.dumps(condition,ensure_ascii=False).encode()).hexdigest()[:20]
            cases.append({**turn,"key":key,"id":identifier,"fixture":fixture,"primer":earlier[-1] if earlier else "",
                          "prior_keys":list(keys),"scenario":session["id"],"perspective":session["perspective"]})
            keys.append(key);earlier.append(turn["question"])
    log=a.directory/"responses.jsonl"
    existing=[json.loads(s) for s in log.read_bytes().splitlines()] if log.exists() else []
    done_keys={r["key"] for r in existing}
    if len(done_keys)!=len(existing) or done_keys-{r["key"] for r in cases}:raise ValueError("Different sealed scenario inputs")
    existing_cases=a.directory/"cases.json"
    if existing_cases.exists() and json.loads(existing_cases.read_bytes())!=cases:raise ValueError("Scenario reference changed")
    existing_cases.write_text(json.dumps(cases,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    with httpx.Client(base_url=a.endpoint.rstrip("/"),trust_env=False,timeout=130) as client:
        def verify():
            health=client.get("/api/health").raise_for_status().json()
            if health["build"]!=a.build:raise ValueError("Service build changed")
            return health
        (a.directory/"health.json").write_text(json.dumps(verify(),ensure_ascii=False),encoding="utf8")
        tickets={}
        if sheets:
            from evaluation.history_replay.replay import upload, compare_sheet
            root=Path(__file__).resolve().parents[2]
            path=a.directory/"sheets.json"
            if path.exists() and json.loads(path.read_bytes())!=sheets:raise ValueError("Workbook conditions changed")
            path.write_text(json.dumps(sheets,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
            recorded=a.directory/"workbooks.jsonl"
            seen={r["id"] for r in map(json.loads,recorded.read_bytes().splitlines())} if recorded.exists() else set()
            for key,spec in sheets.items():
                cap,result,elapsed=upload(client,root,spec,a.directory)
                tickets[key]=cap
                if key not in seen:append(recorded,{"id":key,"build":a.build,"form":spec["form"],"sha256":spec["sha256"],
                        "expected":spec["expected"],"actual":result,"differences":compare_sheet(spec,result),"elapsed_s":elapsed})
        for session in scenarios:
            turns=[r for r in cases if r["scenario"]==session["id"]]
            if all(r["key"] in done_keys for r in turns):continue
            if any(r["key"] in done_keys for r in turns):raise ValueError("Incomplete sealed conversation; recover separately without replacing its first attempt")
            room=None;anchor=""
            for turn in turns:
                packet={"question":turn["question"]}
                if turn["fixture"]:packet["audit_id"]=tickets[turn["fixture"]]
                if a.mode=="room":packet["conversation_id"]=room
                else:packet["previous_question"]=anchor
                returned,obs=capture(client,packet)
                if a.mode=="room":
                    if returned is None or room is not None and room!=returned:raise ValueError("Lost conversation identity")
                    room=returned
                anchor=obs["followup_anchor"]
                append(log,{**turn,**obs,"build":a.build})
        verify()
    print("Captured",len(cases),"turns in",len(scenarios),"student conversations")


if __name__=="__main__":main()

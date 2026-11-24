"""Exercise the real type/limit/reset flow with sealed student questions."""
import argparse
import json
from pathlib import Path
from time import perf_counter
from hashlib import sha256

import httpx

from curriculum.chat_rooms import MAX_TURNS
from evaluation.history_replay.replay import append
from evaluation.university.dialogue_replay import capture


def verify(endpoint,build,cases,directory):
    directory.mkdir(parents=True,exist_ok=True)
    log=directory/"responses.jsonl"
    if log.exists():raise ValueError("Use a fresh directory to preserve the original capture")
    initial=[r for r in json.loads(cases.read_bytes()) if r["category"]=="과목명"][:MAX_TURNS+1]
    if len(initial)!=MAX_TURNS+1:raise ValueError("Missing source questions")
    room=None
    with httpx.Client(base_url=endpoint,timeout=95,trust_env=False) as client:
        health=client.get("/api/health").raise_for_status().json()
        if health["build"]!=build:raise ValueError("Wrong serving release")
        (directory/"health.json").write_text(json.dumps(health,ensure_ascii=False),encoding="utf8")
        for i,case in enumerate(initial):
            if i==MAX_TURNS:
                start=perf_counter()
                denied=client.post("/api/chat",json={"question":case["question"],"conversation_id":room})
                data=denied.json()
                if denied.status_code!=409 or data.get("detail",{}).get("code")!="room_limit":raise ValueError("Limit was not enforced")
                append(directory/"rejections.jsonl",{"id":case["id"],"question":case["question"],"status":denied.status_code,
                       "response":data,"elapsed_s":round(perf_counter()-start,4),"build":build})
                old=room;room=None
            result,obs=capture(client,{"question":case["question"],"conversation_id":room})
            if not obs["done"] or not result or room and result!=room:raise ValueError("Lost conversation during the run")
            if i==MAX_TURNS and result==old:raise ValueError("New room reused the original")
            room=result
            count=i+1 if i<MAX_TURNS else 1
            if obs["room_state"].get("turns")!=count or obs["room_state"].get("can_continue")!=(count<MAX_TURNS):
                raise ValueError("Unexpected turn budget")
            append(log,{**case,**obs,"build":build,"purpose":"normal_limit_and_restart","key":sha256((case["key"]+str(i)).encode()).hexdigest()[:20]})
        print(f"Real SSE: {MAX_TURNS} completed answers, next turn rejected, same draft completed in a new room")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("endpoint");p.add_argument("build")
    p.add_argument("cases",type=Path);p.add_argument("out",type=Path);a=p.parse_args()
    verify(a.endpoint,a.build,a.cases,a.out)

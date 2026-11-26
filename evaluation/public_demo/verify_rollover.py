"""Exercise the public stream during development and public releases and verify session boundaries."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from threading import Event
from time import monotonic, sleep, time_ns

import httpx
from evaluation.public_demo.verify_isolation import ask, check_stored, client


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def guarded_rejection(c, question, **identifiers):
    r = c.post("/api/chat", json={"question":question, **identifiers})
    if r.status_code != 410:
        raise ValueError("The other environment accepted a room or workbook")
    return {"status":r.status_code,"request_id":r.headers["x-cwnu-request-id"],"detail":r.json()["detail"]}


def run(public, development, state, build, output):
    root = Path(__file__).resolve().parents[2]
    activate = root / "ops/demo/activate-slot.sh"
    exam = root / "evaluation/additional_holdout"
    sheet = json.loads((exam/"sheets.json").read_bytes())["CSE-J001"]
    book = exam/sheet["file"]
    assert sha256(book.read_bytes()).hexdigest()==sheet["sha256"]
    case = next(c for c in json.loads((exam/"cases.json").read_bytes()) if c["fixture"]=="CSE-J001")
    question = "2026학번 컴퓨터공학과 단일전공의 졸업 최소학점은 몇 학점인가요?"
    proof = {"build":build,"rolls":[],"cross_environment_rejections":[],"within_environment":[]}
    output.parent.mkdir(parents=True,exist_ok=True)
    with client(public) as live, client(development) as dev, ThreadPoolExecutor(max_workers=2) as pool:
        sessions, audits = {}, {}
        for role,c in (("public",live),("development",dev)):
            h=c.get("/api/health",params={"check":time_ns()}).raise_for_status()
            assert h.json()["build"]==build and h.headers["x-cwnu-environment"]==role
            row,sessions[role]=ask(c,question)
            check_stored(state/"traffic",row)
            with book.open("rb") as fd:
                uploaded=c.post("/api/audit",data=sheet["form"],files={"workbook":(book.name,fd)}).raise_for_status()
            result=uploaded.json()
            assert (result["coursework_status"],result["graduation_certification"]["status"])==("충족","확인 필요")
            audits[role]=result["audit_id"]
        for other,c in (("public",dev),("development",live)):
            proof["cross_environment_rejections"].append(guarded_rejection(c,question,conversation_id=sessions[other]))
            proof["cross_environment_rejections"].append(guarded_rejection(c,question,audit_id=audits[other]))

        for role in ("development","public"):
            subprocess.run(["bash",str(activate),role,build,"--stage-only"],check=True)
            started, stop=Event(), Event()
            polls=[]
            def poll():
                with client(public) as status:
                    while not stop.is_set():
                        start=monotonic()
                        try:
                            res=status.get("/api/health",params={"check":time_ns()},timeout=7)
                            polls.append({"status":res.status_code,"seconds":round(monotonic()-start,4),
                                          "slot":res.headers.get("x-cwnu-slot")})
                        except httpx.HTTPError as e:
                            polls.append({"error":type(e).__name__})
                        stop.wait(.15)
            def promote():
                if not started.wait(45): raise RuntimeError("No student body to protect")
                subprocess.run(["bash",str(activate),role,build,"--activate-staged"],check=True)
            observing, release=pool.submit(poll),pool.submit(promote)
            try:
                row,_=ask(live,case["question"],audit=audits["public"],first_token=started.set)
                release.result()
            finally:
                stop.set()
                observing.result()
            check_stored(state/"traffic",row)
            matches=[line.split("\t") for line in (state/"slots/promotions.tsv").read_text().splitlines()]
            switched,_,old,new,_=next(i for i in reversed(matches) if i[1]==role and i[4]==build)
            overlapped=stamp(row["first_token_utc"])<stamp(switched)<stamp(row["last_token_utc"])
            proof["rolls"].append({"environment":role,"old_slot":old,"new_slot":new,"switched_utc":switched,
                                   "stream":row,"more_tokens_after_switch":overlapped,"public_probes":polls})
            output.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
            if not overlapped or not polls or any(v.get("status")!=200 for v in polls):
                raise ValueError("Live rollover was not demonstrated")
        for role,c in (("public",live),("development",dev)):
            row,seen=ask(c,question,room=sessions[role])
            assert seen==sessions[role]
            check_stored(state/"traffic",row)
            attached,_=ask(c,case["question"],audit=audits[role])
            check_stored(state/"traffic",attached)
            proof["within_environment"].append({"environment":role,"room_request":row["request_id"],
                                                "workbook_request":attached["request_id"]})
    output.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("Verified",len(proof["rolls"]),"in-flight rollovers and",len(proof["cross_environment_rejections"]),"isolated capabilities")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("public");p.add_argument("development");p.add_argument("state",type=Path)
    p.add_argument("build");p.add_argument("output",type=Path)
    run(**vars(p.parse_args()))

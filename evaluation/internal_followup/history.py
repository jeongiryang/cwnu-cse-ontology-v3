"""Replay the archived whole-room conversations and the room-limit scenario as students saw them."""
import argparse
from collections import defaultdict
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import signal
import sys
from time import perf_counter, sleep

import httpx
from evaluation.audit_split.capture import Arm, records, utc
from evaluation.history_replay.replay import append, ask, read
from evaluation.university.verify_room_limit import verify as limit_check

sys.path.insert(0,str(Path(__file__).resolve().parent))
if __package__:
    from .capture import FROZEN, PREVIOUS, close_arm, finished_response, release
else:
    from capture import FROZEN, PREVIOUS, close_arm, finished_response, release


def inventory(driver):
    base=driver/"reports/university-2026/context/verified"
    cases=[];sessions=defaultdict(list)
    for suite in ("development","retest","attached"):
        inputs=read(base/suite/"cases.json")
        history=records(base/suite/"responses.jsonl");grades=read(base/suite/"judgments.json")
        if len(inputs)!=len(history):raise ValueError("Incomplete archived room")
        for case,row in zip(inputs,history):
            if any(case[f]!=row[f] for f in ("key","id","question","primer","fixture","scenario","prior_keys")):
                raise ValueError("Changed historic condition in "+suite)
            if grades[case["key"]]["answer_sha256"]!=sha256(row["answer"].encode()).hexdigest():
                raise ValueError("Archived grade is for another answer")
            room=sessions[case["scenario"]]
            if case["prior_keys"]!=[c["key"] for c in room]:
                raise ValueError("Different conversation order")
            room.append(case);cases.append(case)
    if len(sessions)!=22 or len(cases)!=64:raise ValueError("Incomplete conversation archive")
    return cases,list(sessions.values()),read(driver/"evaluation/university/file-dialogues-sheets.json")


def write_match(path,obj):
    if path.exists() and read(path)!=obj:raise ValueError("Different original data "+str(path))
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


def room(arm,turns):
    old=[r for r in records(arm.log) if r["key"] in {c["key"] for c in turns}]
    if len(old)==len(turns):return
    cursor=arm.directory/".room.json"
    saved=read(cursor) if cursor.is_file() else {}
    room_id=saved.get("room") if old and saved.get("last")==old[-1]["key"] else None
    ticket=arm.attach(turns[0]["fixture"])
    for step,case in enumerate(turns):
        key=case["key"]
        if key in arm.done:continue
        rec={**case,"build":arm.build}
        if key in arm.started or (step and not room_id):
            if key not in arm.started:append(arm.issued,{"key":key,"build":arm.build,"issued_utc":utc(),"sent":False})
            reason="interrupted_first_attempt" if key in arm.started else "previous_room_unavailable"
            rec.update(done=False,answer="",error={"stage":"대화 연속성","type":reason},first_s=None,
                       done_s=None,recorded_utc=utc(),unmeasured_reason=reason)
            room_id=None
        else:
            append(arm.issued,{"key":key,"build":arm.build,"issued_utc":utc()})
            start=perf_counter()
            try:
                obs=ask(arm.client,case["question"],ticket,room_mode=True,room_id=room_id)
                room_id=obs.pop("_room",None)
                rec.update(obs)
                if not obs["done"] or not room_id:
                    raise ValueError("Conversation did not complete")
                writer=obs.get("writer") or {}
                if writer.get("source")!="model_stream" or writer.get("model")!="qwen3.8:27b-q4_K_M":
                    raise ValueError("Different Korean answer writer")
            except (httpx.HTTPError,ValueError,RuntimeError) as exc:
                rec.setdefault("answer","");rec.setdefault("first_s",None)
                rec.setdefault("done_s",round(perf_counter()-start,4))
                rec.update(done=False,recorded_utc=utc(),error={"stage":"대화 스트림","detail":str(exc)[:180]})
                room_id=None
        append(arm.log,rec);arm.done.add(key)
        temp=cursor.with_suffix(".partial")
        temp.write_text(json.dumps({"last":key,"room":room_id}),encoding="utf8");temp.replace(cursor)
    cursor.unlink(missing_ok=True)


def boundary(root,driver,arm,prefix):
    out=root/f"{prefix}-boundary-{arm.build}"
    out.mkdir(exist_ok=True);result=out/"result.json"
    if result.is_file():return
    try:
        limit_check(str(arm.client.base_url),arm.build,driver/"evaluation/university/cases.json",out)
        reference=driver/"reports/university-2026/context/boundary"
        for file in ("responses.jsonl","rejections.jsonl"):
            prior=records(reference/file);current=records(out/file)
            if [(r["id"],r["question"]) for r in prior]!=[(r["id"],r["question"]) for r in current]:
                raise ValueError("Room-limit inputs changed")
        outcome={"passed":True,"answers":len(records(out/"responses.jsonl")),"rejections":len(records(out/"rejections.jsonl"))}
    except (httpx.HTTPError,ValueError,RuntimeError) as exc:
        outcome={"passed":False,"reason":str(exc)[:260],"observed_answers":len(records(out/"responses.jsonl"))}
    write_match(result,outcome)


def run(root,assets,driver,fixed=None,url=None):
    import fcntl
    cases,sessions,sheets=inventory(driver)
    prefix="retest-historic" if fixed else "historic"
    targets=[(fixed,url)] if fixed else [(PREVIOUS,"http://127.0.0.1:19865"),(FROZEN,"http://127.0.0.1:19866")]
    holder=assets/"history-window"
    holder.mkdir(exist_ok=True)
    with ExitStack() as stack:
        # The newer 200-item capture owns this lock until its two arms are sealed.
        if not fixed:
            lock=stack.enter_context((assets/"worker.lock").open("a"))
            fcntl.flock(lock,fcntl.LOCK_EX)
            signal.pthread_sigmask(signal.SIG_BLOCK,{signal.SIGIO})
            release(holder)
        arms=[]
        for build,endpoint in targets:
            d=root/f"{prefix}-rooms-{build}";d.mkdir(exist_ok=True)
            write_match(d/"cases.json",cases);write_match(d/"sheets.json",sheets)
            client=stack.enter_context(httpx.Client(base_url=endpoint,timeout=55,trust_env=False))
            arm=Arm(d,client,build,driver)
            health=arm.health()
            if not (d/"health.json").exists():write_match(d/"health.json",health)
            arms.append(arm)
        tasks=[(i,turns) for i,turns in enumerate(sessions) if any(turns[-1]["key"] not in a.done for a in arms)]
        tasks.append((len(sessions),None))
        while tasks:
            with ExitStack() as window:
                if not fixed:
                    phase=root/"audit-split-paired/phase"
                    if phase.read_text().strip()!="capturing-first-attempts":raise RuntimeError("Primary single-student window is closed")
                    journal=root/f"audit-legacy-{FROZEN}"/"responses.jsonl"
                    held=window.enter_context(finished_response(holder,journal,phase))
                    if not held:continue
                for _ in range(min(4,len(tasks))):
                    i,turns=tasks.pop(0)
                    for arm in arms if i%2==0 else reversed(arms):
                        if turns:room(arm,turns)
                        else:boundary(root,driver,arm,prefix)
            if tasks and not fixed:sleep(2)
        for arm in arms:close_arm(arm,cases)
        print("Verified 64 archived turns in 22 rooms per build, plus room-limit and reset results.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("root","assets","driver"):parser.add_argument(key,type=Path)
    parser.add_argument("--fixed");parser.add_argument("--url");args=parser.parse_args()
    if bool(args.fixed)!=bool(args.url):parser.error("--fixed and --url are a pair")
    run(**vars(args))

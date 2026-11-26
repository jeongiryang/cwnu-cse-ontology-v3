"""Run the internal follow-up once, through the same single-student chat and upload APIs."""
import argparse
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import subprocess
import time

import httpx
from evaluation.audit_split.capture import Arm, records, utc
from evaluation.history_replay.replay import append, read

PREVIOUS = "7a07f95aba2c9fdf89a41816cced4a3e41231825"
FROZEN = "a38889cbee4aa19a17962972451c120c8fde25df"
UNIT = "cwnu-audit-split-paired.service"


def ctl(*args):
    return subprocess.check_output(["systemctl","--user",*args],text=True).strip()


def release(state):
    marker=state/"primary-held"
    if marker.is_file():
        ctl("thaw",UNIT)
        marker.unlink()


@contextmanager
def finished_response(state, journal, phase):
    # The primary client opens this journal only after the full HTTP stream and its clocks were recorded.
    # A Linux file lease catches that open without interrupting an in-flight question or its prior turn.
    import fcntl
    fd=os.open(journal,os.O_RDONLY)
    held=False
    try:
        fcntl.fcntl(fd,fcntl.F_SETOWN,os.getpid())
        try:
            fcntl.fcntl(fd,fcntl.F_SETLEASE,fcntl.F_RDLCK)
        except BlockingIOError:
            time.sleep(.15)
            yield False
            return
        event=signal.sigtimedwait({signal.SIGIO},45)
        if event and phase.read_text().strip()=="capturing-first-attempts":
            if ctl("show",UNIT,"-p","FreezerState","--value")!="running":
                raise RuntimeError("Primary study is held by another operation")
            (state/"primary-held").write_text(utc())
            held=True
            ctl("freeze",UNIT)
            if ctl("show",UNIT,"-p","FreezerState","--value")!="frozen":
                raise RuntimeError("Single-student window not available")
        fcntl.fcntl(fd,fcntl.F_SETLEASE,fcntl.F_UNLCK)
        yield held
    finally:
        os.close(fd)
        if held:release(state)


def sealed_inputs(assets, fixtures):
    manifest=read(assets/"manifest.json")
    if sha256((assets/"manifest.json").read_bytes()).hexdigest()!=(assets/"READY").read_text().strip():
        raise ValueError("Changed internal exam manifest")
    for name,expected in manifest["sha256"].items():
        if sha256((assets/name).read_bytes()).hexdigest()!=expected:raise ValueError("Changed "+name)
    cases,sheets=read(assets/"cases.json"),read(assets/"sheets.json")
    if len(cases)!=manifest["count"] or len({c["key"] for c in cases})!=len(cases):
        raise ValueError("Repeated internal condition")
    if {c["fixture"] for c in cases if c["fixture"]}!=set(sheets):
        raise ValueError("Unused or missing student workbook")
    for sheet in sheets.values():
        if sha256((fixtures/sheet["file"]).read_bytes()).hexdigest()!=sheet["sha256"]:
            raise ValueError("Changed spreadsheet "+sheet["id"])
    return cases


def make_arm(root,assets,fixtures,cases,client,build,lane):
    directory=root/f"{lane}-{build}"
    directory.mkdir(exist_ok=True)
    for name in ("cases.json","sheets.json","manifest.json"):
        raw=(assets/name).read_bytes();target=directory/name
        if target.exists():
            if target.read_bytes()!=raw:raise ValueError("Changed student input "+str(target))
        else:target.write_bytes(raw)
    arm=Arm(directory,client,build,fixtures)
    (directory/"health.json").write_text(json.dumps(arm.health(),ensure_ascii=False),encoding="utf8")
    for path in (arm.log,arm.issued):
        saved=[r["key"] for r in records(path)]
        if saved!=[c["key"] for c in cases[:len(saved)]]:raise ValueError("Invalid journal prefix")
    return arm


def close_arm(arm,cases):
    rows=records(arm.log); keys=[c["key"] for c in cases]
    if [r["key"] for r in rows]!=keys or [r["key"] for r in records(arm.issued)]!=keys:
        raise ValueError("Incomplete worksheet or conversation conditions")
    if any(row["build"]!=arm.build or any(row[k]!=case[k] for k in ("id","question","primer","fixture"))
           for row,case in zip(rows,cases)):
        raise ValueError("The timed question or file differs")
    if arm.files!=set(arm.sheets):raise ValueError("Workbook audit missing")
    arm.health()
    result={"build":arm.build,"rows":len(rows),"sheets":len(arm.files),"sha256":sha256(arm.log.read_bytes()).hexdigest()}
    seal=arm.directory/"capture-seal.json"
    if seal.exists() and read(seal)!=result:raise ValueError("First responses changed after sealing")
    temporary=seal.with_suffix(".pending");temporary.write_text(json.dumps(result),encoding="utf8");temporary.replace(seal)


def capture(root,assets,fixtures,fixed=None,url=None,*,closed_inputs=False):
    import fcntl
    cases=sealed_inputs(assets,fixtures)
    state=root/"audit-split-paired"
    if closed_inputs:
        if not fixed:
            raise ValueError("Closed-input capture requires a separate fixed release.")
        from evaluation.additional_holdout.report import sealed
        sealed(root,PREVIOUS,FROZEN,include_internal=True)
    runs=[(fixed,url)] if fixed else [(PREVIOUS,"http://127.0.0.1:19865"),(FROZEN,"http://127.0.0.1:19866")]
    with ExitStack() as stack:
        lock=stack.enter_context((assets/("retest-worker.lock" if fixed else "worker.lock")).open("a"))
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        arms=[]
        for build,endpoint in runs:
            client=stack.enter_context(httpx.Client(base_url=endpoint,trust_env=False,timeout=55))
            arms.append(make_arm(root,assets,fixtures,cases,client,build,"retest-internal" if fixed else "internal"))
        if fixed:
            if not closed_inputs and not (state/"extended-report/comparison.json").is_file():raise ValueError("Review the frozen examination first")
            for i,case in enumerate(cases):
                if i%50==0:arms[0].health()
                arms[0].measure(case)
        else:
            signal.pthread_sigmask(signal.SIG_BLOCK,{signal.SIGIO})
            release(assets)
            journal=root/f"audit-legacy-{FROZEN}"/"responses.jsonl"
            phase=state/"phase"
            position=min(len(a.done) for a in arms)
            while position<len(cases):
                if phase.read_text().strip()!="capturing-first-attempts":
                    raise RuntimeError("Need an uncontended student window before capture")
                with finished_response(assets,journal,phase) as held:
                    if not held:continue
                    start=utc()
                    for i in range(position,min(position+15,len(cases))):
                        for arm in (arms if i%2==0 else reversed(arms)):
                            arm.measure(cases[i])
                        position=i+1
                    append(assets/"serial-windows.jsonl",{"start_utc":start,"end_utc":utc(),"captured_per_build":position})
                print(utc(),position,"of",len(cases),"per build",flush=True)
                if position<len(cases):
                    # Allow the primary writer to finish the blocked append before the next lease.
                    time.sleep(2)
        for arm in arms:close_arm(arm,cases)
        print("Sealed",len(cases),"first responses for",[v.build[:8] for v in arms],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    restore=sub.add_parser("release");restore.add_argument("assets",type=Path)
    run=sub.add_parser("capture")
    for key in ("root","assets","fixtures"):run.add_argument(key,type=Path)
    run.add_argument("--fixed");run.add_argument("--url")
    run.add_argument("--closed-inputs",action="store_true")
    args=parser.parse_args()
    if args.action=="release":release(args.assets)
    else:
        if bool(args.fixed)!=bool(args.url):parser.error("--fixed and --url are a pair")
        capture(args.root,args.assets,args.fixtures,args.fixed,args.url,closed_inputs=args.closed_inputs)

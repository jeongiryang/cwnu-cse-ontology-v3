"""Replay the exact 5,943 student conditions after a source-confirmed product change."""
import argparse
from contextlib import ExitStack, nullcontext
import hashlib
import json
from pathlib import Path
import re
import sys

import httpx
from evaluation.audit_split.capture import Arm, records, utc
from evaluation.history_replay.replay import read


def carry(source, target, name):
    original=(source/name).read_bytes()
    if (target/name).exists():
        if (target/name).read_bytes()!=original:
            raise ValueError("A retest input changed: "+str(target/name))
    else:
        temporary=target/(name+".partial")
        temporary.write_bytes(original)
        temporary.replace(target/name)


def run(root, extra, fixtures, previous, frozen, fixed, url, *, closed_inputs=False, window=nullcontext):
    # The same script also works when installed next to report.py outside the frozen application.
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from report import pairs, sealed
    if not re.fullmatch(r"[0-9a-f]{40}",fixed):
        raise ValueError("The exact deployed commit is required for the separate retest")
    sealed(root,previous,frozen,include_internal=closed_inputs)
    with ExitStack() as stack:
        client=stack.enter_context(httpx.Client(base_url=url,trust_env=False,timeout=55))
        streams=[]
        for i,(label,(source,target),size) in enumerate(pairs(root,frozen,fixed,True)):
            if not closed_inputs and len(read(source/"judgments.json"))!=size:
                raise ValueError("Finish and review the frozen first attempts first")
            target.mkdir(parents=True,exist_ok=True)
            for name in ("cases.json","sheets.json"):carry(source,target,name)
            if (source/"fixtures").is_dir() and not (target/"fixtures").exists():
                (target/"fixtures").symlink_to((source/"fixtures").resolve(),target_is_directory=True)
            cases=read(target/"cases.json")
            arm=Arm(target,client,fixed,extra if i==3 else fixtures)
            health=arm.health()
            (target/"health.json").write_text(json.dumps(health,ensure_ascii=False),encoding="utf8")
            if [r["key"] for r in records(arm.log)]!=[c["key"] for c in cases[:len(arm.done)]]:
                raise ValueError("Wrong existing retest prefix "+label)
            streams.append((cases,arm))
        positions=[len(arm.done) for _,arm in streams]
        while any(i<len(cases) for i,(cases,_) in zip(positions,streams)):
            with window():
                for _ in range(8):
                    for index in (0,2,0,1,3,0,2,0,3):
                        cases,arm=streams[index];i=positions[index]
                        if i==len(cases):continue
                        if i%100==0:arm.health()
                        arm.measure(cases[i]);positions[index]+=1
            print(utc(),positions,flush=True)
        with window():
            for cases,arm in streams:
                for fx in arm.sheets:
                    if fx not in arm.files:arm.attach(fx)
                arm.health()
                if [r["key"] for r in records(arm.log)]!=[c["key"] for c in cases]:
                    raise ValueError("Incomplete post-fix retest")
        for cases,arm in streams:
            seal={"build":fixed,"rows":len(cases),"sheets":len(arm.files),
                  "sha256":hashlib.sha256(arm.log.read_bytes()).hexdigest(),"stage":"post_fix_retest"}
            receipt=arm.directory/"capture-seal.json"
            if receipt.exists():
                previous_seal=read(receipt)
                if any(previous_seal.get(k)!=v for k,v in seal.items()):
                    raise ValueError("An already sealed replay changed in "+arm.directory.name)
            else:
                pending=receipt.with_suffix(".pending")
                pending.write_text(json.dumps({**seal,"completed_utc":utc()}),encoding="utf8")
                pending.replace(receipt)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("root","extra","fixtures"):parser.add_argument(name,type=Path)
    for name in ("previous","frozen","fixed","url"):parser.add_argument(name)
    parser.add_argument("--closed-inputs",action="store_true",
                        help="Capture after verifying every original answer seal while independent grading continues.")
    run(**vars(parser.parse_args()))

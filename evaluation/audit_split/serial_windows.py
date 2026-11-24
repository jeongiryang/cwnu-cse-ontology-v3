"""Share a single inference slot with the pre-existing replay at completed response boundaries."""
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import httpx

from evaluation.audit_split.capture import Arm, matched_dirs, records
from evaluation.history_replay.replay import append, read

UNIT="cwnu-2026-full-legacy-qualification"


def ctl(*args):
    return subprocess.check_output(["systemctl","--user",*args],text=True).strip()


@contextmanager
def between_requests(log, state):
    # The earlier client opens its output journal only after reading the entire SSE and timing it.
    # Linux notifies the read-lease holder on the writer's next open. Freeze only this HTTP client.
    held=False
    fd=os.open(log,os.O_RDONLY)
    try:
        fcntl.fcntl(fd,fcntl.F_SETOWN,os.getpid())
        try:
            fcntl.fcntl(fd,fcntl.F_SETLEASE,fcntl.F_RDLCK)
        except BlockingIOError:
            time.sleep(.1)
            yield False
            return
        event=signal.sigtimedwait({signal.SIGIO},55)
        if event is not None and state.read_text().strip()=="waiting-for-earlier-serial-capture":
            ctl("freeze",UNIT)
            held=True
            if ctl("show",UNIT,"-p","FreezerState","--value")!="frozen":
                raise RuntimeError("Could not establish a single-user window")
        fcntl.fcntl(fd,fcntl.F_SETLEASE,fcntl.F_UNLCK)
        yield held
    finally:
        os.close(fd)
        if held:ctl("thaw",UNIT)


def main(driver, previous, candidate):
    root=driver.parents[1]
    state=root/"audit-split-paired"
    phase=state/"phase"
    old=next(root.glob("frozen-017*/responses.jsonl"))
    signal.pthread_sigmask(signal.SIG_BLOCK,{signal.SIGIO})
    with ExitStack() as stack:
        lock=stack.enter_context((state/"serial-windows.lock").open("a"))
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        clients=[stack.enter_context(httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=55)) for port in (19865,19866)]
        book=[]
        for dirs in matched_dirs(root,previous,candidate):
            arms=[Arm(d,c,b,driver) for d,c,b in zip(dirs,clients,(previous,candidate))]
            cases=read(dirs[0]/"cases.json")
            for a in arms:
                a.health()
                if [r["key"] for r in records(a.log)]!=[r["key"] for r in cases[:len(a.done)]]:
                    raise ValueError("Existing first responses are not the sealed prefix")
            book.append((cases,arms))
        counts=[min(len(a.done) for a in arms) for _,arms in book]
        next_old_count=0
        while phase.read_text().strip()=="waiting-for-earlier-serial-capture":
            if subprocess.run(["systemctl","--user","is-active","--quiet",UNIT]).returncode:return
            pid=int(ctl("show",UNIT,"-p","MainPID","--value"))
            try:command=Path(f"/proc/{pid}/cmdline").read_bytes()
            except FileNotFoundError:return
            if not pid or b"evaluation.history_replay.replay" not in command:return
            if ctl("show",UNIT,"-p","FreezerState","--value")!="running":raise RuntimeError("Another client already holds the earlier study")
            with old.open("rb") as fh:old_count=sum(1 for _ in fh)
            if old_count<next_old_count:
                time.sleep(12);continue
            with between_requests(old,phase) as acquired:
                if not acquired:continue
                start=datetime.now(timezone.utc).isoformat()
                (state/"started-capture").touch()
                for idx in (0,2,0,1,0,2,0)*2:
                    cases,arms=book[idx];n=counts[idx]
                    if n==len(cases):continue
                    for arm in arms if (n+idx)%2==0 else reversed(arms):
                        if n%100==0:arm.health()
                        arm.measure(cases[n])
                    counts[idx]+=1
                append(state/"serial-windows.jsonl",{"older_prefix":old_count,"start_utc":start,
                    "end_utc":datetime.now(timezone.utc).isoformat(),"per_arm":list(counts)})
                print("single-student windows",old_count,counts,flush=True)
            if all(n==len(lane[0]) for n,lane in zip(counts,book)):return
            next_old_count=old_count+24


if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2],sys.argv[3])

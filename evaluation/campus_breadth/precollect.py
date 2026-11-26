"""Capture every sealed student condition on a staged development release before grading."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import httpx

from evaluation.additional_holdout.report import pairs, sealed
from evaluation.additional_holdout.retest import run as replay
from evaluation.campus_breadth.isolated_timing import layout, profile
from evaluation.internal_followup.capture import capture
from evaluation.internal_followup.history import run as history
from ops.demo.resident_writer import MODEL, warm


def ctl(*args):
    return subprocess.check_output(["systemctl","--user",*args],text=True,timeout=25).strip()


def write(path, value):
    temp=path.with_suffix(".pending")
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    temp.replace(path)


def append(path, value):
    with path.open("a",encoding="utf8") as stream:
        stream.write(json.dumps(value,ensure_ascii=False)+"\n")
        stream.flush()
        os.fsync(stream.fileno())


class StudentWindows:
    """The public model stays available while other development readers release the GPU."""
    readers=("cwnu-audit-split-paired","cwnu-2026-independent-verified-report",
             "cwnu-2026-bounded-full-qualification","cwnu-2026-unseen-qualification")

    def __init__(self, folder, endpoint, build):
        self.folder=folder
        self.endpoint=endpoint
        self.build=build
        self.windows=0

    def restore(self):
        owner=self.folder/"paused-readers.json"
        for unit in json.loads(owner.read_bytes()) if owner.exists() else ():
            if ctl("show",unit,"-p","FreezerState","--value")=="frozen":
                ctl("thaw",unit)
        owner.unlink(missing_ok=True)

    def idle(self):
        group=ctl("show","cwnu-demo-model@writer","-p","ControlGroup","--value")
        if not group:
            raise RuntimeError("Development writer is unavailable")
        with httpx.Client(base_url=self.endpoint,timeout=15,trust_env=False) as client:
            check=client.get("/api/health").raise_for_status().json()
            if check["build"]!=self.build or check["models"]["answer"]!="qwen3.8:27b-q4_K_M":
                raise RuntimeError("Different staged chatbot or writer")
        with httpx.Client(base_url="http://127.0.0.1:18986",timeout=100,trust_env=False) as model:
            live=model.get("/api/ps").raise_for_status().json()["models"]
            if not any(m["name"]==MODEL and m.get("size_vram") for m in live):
                warm(model)
        end=time.monotonic()+100
        quiet=0
        while time.monotonic()<end:
            pids=set((Path("/sys/fs/cgroup")/group.lstrip("/")/"cgroup.procs").read_text().split())
            samples=subprocess.check_output(["nvidia-smi","pmon","-c","1","-s","u"],text=True,timeout=8)
            activity=[r[3] for line in samples.splitlines() if (r:=line.split()) and not r[0].startswith("#") and len(r)>4 and r[1] in pids]
            quiet=quiet+1 if activity and all(v=="-" or v.isdecimal() and int(v)<2 for v in activity) else 0
            if quiet>=2:
                return
        raise RuntimeError("Another development writer request is still active")

    @contextmanager
    def window(self):
        if self.windows:
            # Between fully completed student streams, let the old independent graders progress.
            time.sleep(30)
        owned=[]
        try:
            for unit in self.readers:
                if ctl("show",unit,"-p","ActiveState","--value")=="active" and ctl("show",unit,"-p","FreezerState","--value")=="running":
                    owned.append(unit)
                    write(self.folder/"paused-readers.json",owned)
                    ctl("freeze",unit)
            self.idle()
            append(self.folder/"intervals.jsonl",{"event":"open","utc":datetime.now(timezone.utc).isoformat(),"readers":owned})
            yield
        finally:
            self.restore()
            append(self.folder/"intervals.jsonl",{"event":"close","utc":datetime.now(timezone.utc).isoformat()})
            self.windows+=1


def main(root, driver, build, endpoint):
    previous="7a07f95aba2c9fdf89a41816cced4a3e41231825"
    frozen="a38889cbee4aa19a17962972451c120c8fde25df"
    study=root/"audit-split-paired"
    assets=study/"campus-breadth"
    output=assets/("closed-input-capture-"+build)
    output.mkdir(exist_ok=True)
    windows=StudentWindows(output,endpoint,build)
    windows.restore()
    seal=output/"receipt.json"
    if seal.exists():
        sealed(root,frozen,build,retest=True,include_internal=True)
        return
    sealed(root,previous,frozen,include_internal=True)
    extra=study/"additional-1000"
    followup=study/"internal-200"
    with windows.window():
        profile(output/"current.json",assets/"isolation-boundary.json")
        prior=output/"start.json"
        observed=json.loads((output/"current.json").read_bytes())
        if prior.exists() and layout(json.loads(prior.read_bytes()))!=layout(observed):
            raise RuntimeError("Hardware changed during a resumable first capture")
        if not prior.exists():write(prior,observed)
    replay(root,extra,driver,previous,frozen,build,endpoint,closed_inputs=True,window=windows.window)
    with windows.window():
        capture(root,followup,extra,build,endpoint,closed_inputs=True)
        history(root,followup,driver,build,endpoint)
        profile(output/"end.json",assets/"isolation-boundary.json")
    subprocess.run([sys.executable,str(extra/"verify_intervals.py"),str(root),build,"--require-serial"],check=True)
    sealed(root,frozen,build,retest=True,include_internal=True)
    if layout(json.loads(prior.read_bytes()))!=layout(json.loads((output/"end.json").read_bytes())):
        raise RuntimeError("Hardware changed during capture")
    manifest={}
    for _,(_,directory),size in pairs(root,frozen,build,retest=True,include_internal=True):
        with (directory/"responses.jsonl").open("rb") as stream:
            manifest[directory.name]={"rows":size,"response_sha256":file_digest(stream,"sha256").hexdigest()}
    write(seal,{"build":build,"total":sum(v["rows"] for v in manifest.values()),"lanes":manifest,
                "concurrency":1,"endpoint":endpoint,"closed_utc":datetime.now(timezone.utc).isoformat()})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("driver",type=Path)
    parser.add_argument("build")
    parser.add_argument("endpoint")
    main(**vars(parser.parse_args()))

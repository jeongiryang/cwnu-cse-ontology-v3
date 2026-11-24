"""Wait for one finished private report, verify it, and back up its QA records on this workstation."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from evaluation.additional_holdout.checkpoint import ingest
from evaluation.internal_followup.archive import REPORTS, digest


REMOTE = "projects/cwnu-cse-ontology-v3/demo/private/university-2026/audit-split-paired/"
WSL = ["wsl.exe","-d","Ubuntu-24.04","-e"]
WATCH = """from pathlib import Path
import ctypes,json,os,sys
root=Path.home()/sys.argv[1]; flag=root/'delivery.json'
lib=ctypes.CDLL(None,use_errno=True)
fd=lib.inotify_init1(os.O_CLOEXEC)
def watch(d):
    if lib.inotify_add_watch(fd,os.fsencode(d),0x80|0x100)<0:
        raise OSError(ctypes.get_errno(),str(d))
watch(root.parent)
while True:
    if root.is_dir():watch(root)
    if flag.is_file():
        print(flag.read_text(),flush=True);break
    os.read(fd,16384)
os.close(fd)
"""


def extract(package,temp,mode):
    allowed=set(REPORTS)
    if mode=="first":allowed.add("captured-questions.tar.gz")
    with tarfile.open(package,"r:gz") as archive:
        items=archive.getmembers()
        if len(items)!=len(allowed)+1 or {m.name for m in items}!=allowed|{"contents.json"}:
            raise ValueError("Unexpected report archive members")
        if any(not m.isfile() for m in items):raise ValueError("Unexpected file type")
        index=json.load(archive.extractfile("contents.json"))
        if set(index["members"])!=allowed or index["mode"]!=mode or index["cases_per_build"]!=6207:
            raise ValueError("Unexpected comparison inputs")
        for name,info in index["members"].items():
            member=archive.getmember(name)
            if member.size!=info["size"]:raise ValueError(name)
            with (temp/name).open("wb") as target, archive.extractfile(member) as source:shutil.copyfileobj(source,target)
            if digest(temp/name)!=info["sha256"]:raise ValueError("Copy digest differs "+name)
    return index


def receive(destination,ledger,variant="first"):
    if variant=="first":folder="internal-report";mode="first"
    elif re.fullmatch("[0-9a-f]{40}",variant):folder="retest-internal-report-"+variant;mode="retest"
    else:raise ValueError("Unknown report variant")
    destination.mkdir(parents=True,exist_ok=True)
    final=destination/folder
    ssh=[*WSL,"ssh","-o","BatchMode=yes","-o","ServerAliveInterval=45","-o","ServerAliveCountMax=4","DSW"]
    print("Waiting for the single completed private report.",flush=True)
    observed=subprocess.run([*ssh,"python3","-",REMOTE+folder],input=WATCH.encode(),stdout=subprocess.PIPE,check=True)
    proof=json.loads(observed.stdout)
    if final.is_dir():
        if json.loads((final/"delivery.json").read_bytes())!=proof:raise ValueError("Completed report changed")
        return
    with TemporaryDirectory(dir=destination,prefix="receive-") as tmp:
        temp=Path(tmp);pack=temp/"delivery.tgz"
        target="/mnt/"+pack.drive[0].lower()+pack.as_posix()[2:]
        subprocess.run([*WSL,"scp","-q","-o","BatchMode=yes","DSW:"+REMOTE+folder+"/delivery.tgz",target],check=True)
        if pack.stat().st_size!=proof["size"] or digest(pack)!=proof["sha256"]:raise ValueError("Incomplete transfer")
        ready=temp/"report";ready.mkdir()
        index=extract(pack,ready,mode)
        if mode=="first":ingest(ready/"captured-questions.tar.gz",ledger)
        (ready/"contents.json").write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding="utf8")
        (ready/"delivery.json").write_text(json.dumps(proof),encoding="utf8")
        ready.rename(final)
    print("Private report and QA database verified at",final,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination",type=Path);parser.add_argument("ledger",type=Path)
    parser.add_argument("--variant",default="first")
    args=parser.parse_args();receive(args.destination.resolve(),args.ledger.resolve(),args.variant)

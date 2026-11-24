"""Deliver the private comparison and its complete QA database when the one-time run closes."""
import argparse
from contextlib import closing
from hashlib import file_digest
import json
from pathlib import Path
import sqlite3
import sys
import tarfile

from evaluation.qa_ledger import current


REPORTS = ("README.md","comparison.json","판정변화.json","오답과-지연.csv","채점자-판단차이.csv","과거에-맞았던-문항.csv",
           "기존정답-이후오답.csv","컴공-이수와-인증.csv","per-item.jsonl.gz","과거정답-이력.jsonl.gz","과거문항-비교.json",
           "graph-readback.json","evaluation.sqlite3")


def digest(path):
    with path.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()


def pack(root,results,left,right,mode):
    with closing(sqlite3.connect(results/"evaluation.sqlite3")) as db,db:
        db.execute("PRAGMA foreign_keys=ON")
        for name,build in (("historic",left),("retest-historic" if mode=="retest" else "historic",right)):
            directory=root/f"{name}-boundary-{build}"
            if (directory/"responses.jsonl").is_file():current(db,directory,directory.name)
        if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("Invalid QA database")
    summary=json.loads((results/"comparison.json").read_bytes())["전체"]
    if len(summary)!=2 or any(v["n"]!=6207 for v in summary.values()):raise ValueError("Incomplete internal qualification")
    names=list(REPORTS)
    if mode=="first":
        sys.path.insert(0,str(root/"audit-split-paired/additional-1000"))
        from checkpoint import snapshot
        snapshot(root,results/"captured-questions.tar.gz",graded=True)
        with tarfile.open(results/"captured-questions.tar.gz","r:gz") as captured:
            counts=json.load(captured.extractfile("checkpoint.json"))["runs"]
        for build in (left,right):
            if sum(n for k,n in counts.items() if k.endswith(build) and not k.startswith("historic-boundary-"))!=6207:
                raise ValueError("Incomplete private backup for "+build)
        names.append("captured-questions.tar.gz")
    members={n:{"sha256":digest(results/n),"size":(results/n).stat().st_size} for n in names}
    index={"mode":mode,"builds":[left,right],"cases_per_build":6207,"members":members}
    (results/"contents.json").write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding="utf8")
    temp=results/"delivery.partial";final=results/"delivery.tgz"
    with tarfile.open(temp,"w:gz",compresslevel=3) as out:
        for name in (*names,"contents.json"):out.add(results/name,arcname=name,recursive=False)
    temp.replace(final)
    ready=results/"delivery.json";pending=ready.with_suffix(".pending")
    pending.write_text(json.dumps({"sha256":digest(final),"size":final.stat().st_size,"mode":mode}),encoding="utf8")
    pending.replace(ready)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("root","results"):parser.add_argument(k,type=Path)
    for k in ("left","right","mode"):parser.add_argument(k)
    pack(**vars(parser.parse_args()))

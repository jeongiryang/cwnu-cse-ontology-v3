"""Measure once through the student's normal browser, one active request at a time."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
from urllib.request import urlopen

from .teacher import ROOT,HERE,OUT,read,save

FROZEN="c6e25a87c4fa76e87fb46bc06c957b41de208a7c"
DIGEST="25b843619e944cd0ae6069f94ff4e5e26a16e109ccbc0a66a0f05979ed70098e"


def main():
    p=argparse.ArgumentParser()
    p.add_argument("tag");p.add_argument("bank",type=Path);p.add_argument("parse_fixtures",type=Path)
    p.add_argument("url");p.add_argument("product");p.add_argument("--node",default="node")
    a=p.parse_args()
    file=a.bank.resolve();fixtures=a.parse_fixtures.resolve();items=read(file)
    with urlopen(a.url+"/api/health",timeout=10) as f:health=json.load(f)
    commit=subprocess.check_output(["git","rev-parse",a.product],cwd=ROOT,text=True).strip()
    if health.get("build") and health["build"]!=commit:
        raise RuntimeError("Serving build differs from the requested revision")
    fixed_adapter=json.loads(subprocess.check_output(["git","show",commit+":lab/distilled/artifact/training.json"],cwd=ROOT,encoding="utf8"))["adapter_sha256"]
    if health["distilled_planner"]["adapter"]!=fixed_adapter:raise RuntimeError("Serving adapter differs from the requested product")
    if len(set(q["id"] for q in items))!=len(items):raise ValueError("Duplicate trial IDs")
    meta=dict(product=commit,bank_hash=hashlib.sha256(file.read_bytes()).hexdigest(),fixtures_hash=hashlib.sha256(fixtures.read_bytes()).hexdigest(),model_digest=DIGEST,
              student=health["distilled_planner"],ui=a.url,n=len(items),slow_rule="first >= 5s OR completion >= 10s OR at/above each within-bank p95")
    OUT.mkdir(exist_ok=True,parents=True);mp=OUT/(a.tag+"-run.json")
    if mp.exists() and read(mp)!=meta:raise ValueError("Changed experiment")
    save(mp,meta)
    env=dict(os.environ,BENCH_CASES=str(file),BENCH_FIXTURES=str(fixtures),BENCH_RESIDENT_URL="http://127.0.0.1:17988/api/ps",BENCH_RESIDENT_DIGEST=DIGEST)
    dest=OUT/(a.tag+".jsonl")
    subprocess.run([a.node,"evaluation/benchmark630/browser.mjs","control",a.url,str(dest),"single"],cwd=ROOT,env=env,check=True)
    rows=[json.loads(s) for s in dest.read_text('utf8').splitlines()]
    assert [r["id"] for r in rows if r.get("event")=="result"]==[q["id"] for q in items]
    from evaluation.qa_history import build
    build()
    print("completed and archived",a.tag,len(items))

if __name__=="__main__":main()

"""Single browser user, single GPU request at a time, with first-attempt logs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/"reports/common-retest"
BANKS={"630":(None,630),"common":("evaluation/policy_compare/holdout.json",40),
       **{tag:(f"evaluation/common_retest/{tag}.json",size) for tag,size in (("fresh",40),("independent",500),("sealed",40),("confirmation",16),("unseen",12))}}
RESIDENT="25b843619e944cd0ae6069f94ff4e5e26a16e109ccbc0a66a0f05979ed70098e"

def count(path):
    if not path.exists():return 0
    with path.open(encoding="utf8") as f:
        return sum('"event":"result"' in line and line.rstrip().endswith("}") for line in f)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--node",default="node")
    p.add_argument("--baseline-checkout",type=Path,required=True)
    p.add_argument("--baseline",default="http://127.0.0.1:19893")
    p.add_argument("--candidate",default="http://127.0.0.1:19895")
    p.add_argument("--final")
    p.add_argument("--release")
    p.add_argument("--verified")
    p.add_argument("--wait-existing-baseline",action="store_true")
    args=p.parse_args()
    if not subprocess.check_output(["git","rev-parse","HEAD"],cwd=args.baseline_checkout,text=True).startswith("cf60c18"):
        raise ValueError("Baseline checkout changed")
    product=["curriculum","web","data","lab/distilled","evaluation/rc12_app.py"]
    if not (args.final or args.release or args.verified):subprocess.run(["git","diff","--exit-code","77f3fdc","--",*product],cwd=ROOT,check=True)
    if args.wait_existing_baseline:
        existing=OUT/"baseline-630.jsonl"
        while count(existing)<630:
            if existing.exists() and time.time()-existing.stat().st_mtime>900:
                raise RuntimeError("Baseline has stopped producing browser records")
            time.sleep(10)
    if args.verified:
        subprocess.run(["git","diff","--exit-code","6316a87","--",*product],cwd=ROOT,check=True)
        jobs=[("verified",b) for b in ("common","independent","630","fresh","sealed","confirmation")]
        jobs += [("baseline","unseen"),("verified","unseen")]
    elif args.release:
        subprocess.run(["git","diff","--exit-code","4205c43","--",*product],cwd=ROOT,check=True)
        jobs=[("release",b) for b in ("common","independent","630","fresh","sealed")]
        jobs += [("baseline","confirmation"),("release","confirmation")]
    elif args.final:
        jobs=[("final",b) for b in ("common","independent","630","fresh","sealed")]
        jobs.append(("baseline","sealed"))
    else:
        jobs=[("baseline","630"),("candidate","common"),("baseline","common"),("candidate","fresh"),("baseline","fresh"),
              ("baseline","independent"),("candidate","independent"),("candidate","630")]
    for release,bank in jobs:
        source,n=BANKS[bank]
        destination=OUT/f"{release}-{bank}.jsonl"
        if count(destination)==n:continue
        checkout=args.baseline_checkout if release=="baseline" else ROOT
        endpoint={"baseline":args.baseline,"candidate":args.candidate,"final":args.final,"release":args.release,"verified":args.verified}[release]
        env=dict(os.environ,BENCH_RESIDENT_URL=os.environ.get("BENCH_RESIDENT_URL","http://127.0.0.1:17988/api/ps"),
                 BENCH_RESIDENT_DIGEST=RESIDENT)
        env.pop("BENCH_CASES",None)
        if source:env["BENCH_CASES"]=str(ROOT/source)
        print("start",release,bank,flush=True)
        subprocess.run([args.node,"evaluation/benchmark630/browser.mjs","control",endpoint,str(destination),"single"],
                       env=env,cwd=checkout,check=True)
        if count(destination)!=n:raise RuntimeError(f"Incomplete {destination.name}")
        print("done",release,bank,flush=True)

if __name__=="__main__":main()

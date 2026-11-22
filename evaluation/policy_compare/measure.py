"""Serial, single-user browser captures. Reruns retain the first submitted attempt."""
import argparse
import os
from pathlib import Path
import subprocess

from evaluation.distillation.collect import ROOT

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--baseline",required=True,help="Running 35a690f app")
    parser.add_argument("--candidate",required=True,help="Running 6c4a529 app")
    parser.add_argument("--baseline-checkout",type=Path,required=True)
    parser.add_argument("--node",default="node")
    args=parser.parse_args()
    old=args.baseline_checkout.resolve()
    expected=subprocess.check_output(["git","rev-parse","HEAD"],cwd=old,text=True).strip()
    assert expected.startswith("35a690f")
    paths=("curriculum","data","web","lab/distilled","evaluation/rc12_app.py")
    subprocess.run(["git","diff","--exit-code","6c4a529","--",*paths],cwd=ROOT,check=True)
    folder=ROOT/"reports/policy-compare"
    folder.mkdir(parents=True,exist_ok=True)
    bank=ROOT/"evaluation/policy_compare/holdout.json"
    env=os.environ.copy()
    env.update(BENCH_RESIDENT_URL=os.environ.get("BENCH_RESIDENT_URL","http://127.0.0.1:17988/api/ps"),
               BENCH_RESIDENT_DIGEST="25b843619e944cd0ae6069f94ff4e5e26a16e109ccbc0a66a0f05979ed70098e")
    def local(tag,url,checkout,subset):
        e=env.copy(); e.pop("BENCH_CASES",None)
        if subset:e["BENCH_CASES"]=str(bank)
        destination=folder/(tag+("-holdout" if subset else "-630")+".jsonl")
        subprocess.run([args.node,"evaluation/benchmark630/browser.mjs","control",url,str(destination),"single"],cwd=checkout,env=e,check=True)
    local("before",args.baseline,old,True)
    subprocess.run([args.node,"evaluation/distillation/teacher-browser.mjs"],cwd=ROOT,
                   env=dict(env,PUBLIC_ACADEMIC_CASES=str(bank),PUBLIC_ACADEMIC_RESULTS=str(folder/"teacher-holdout.jsonl")),check=True)
    local("after",args.candidate,ROOT,True)
    local("after",args.candidate,ROOT,False)
    local("before",args.baseline,old,False)

if __name__=="__main__":main()

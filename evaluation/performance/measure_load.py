"""Run the registered simultaneous browser panel and preserve its first submissions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from urllib.request import urlopen

from evaluation.student_field.measure import DIGEST
from evaluation.student_field.teacher import ROOT, save


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("url")
    parser.add_argument("product")
    parser.add_argument("node")
    parser.add_argument("--panel",type=Path,default=ROOT/"evaluation/performance/panel.json")
    args = parser.parse_args()
    out = ROOT/"reports/performance"
    out.mkdir(parents=True,exist_ok=True)
    panel = args.panel.resolve()
    bank = ROOT/"evaluation/benchmark630/cases.json"
    with urlopen(args.url+"/api/health",timeout=5) as response:
        health = json.load(response)
    if health["build"]!=args.product:
        raise ValueError("Unexpected product")
    resident = "http://127.0.0.1:17988/api/ps"
    with urlopen(resident,timeout=6) as response:
        states = json.load(response)["models"]
    if not any(m["digest"]==DIGEST and m["context_length"]==65536 for m in states):
        raise ValueError("Expected resident model is unavailable")
    spec = json.loads(panel.read_bytes())
    meta = {"product":args.product,"student":health["distilled_planner"],"model_digest":DIGEST,
            "bank_sha256":hashlib.sha256(bank.read_bytes()).hexdigest(),"panel_sha256":hashlib.sha256(panel.read_bytes()).hexdigest(),
            "inference_slots":1,"panel":spec,"url":args.url}
    meta_path = out/(args.tag+"-run.json")
    if meta_path.exists() and json.loads(meta_path.read_bytes())!=meta:
        raise ValueError("Measurement conditions changed")
    save(meta_path,meta)
    env = {**os.environ, "BENCH_PANEL":str(panel),"BENCH_RESIDENT_URL":resident,"BENCH_RESIDENT_DIGEST":DIGEST}
    raw = out/(args.tag+".jsonl")
    subprocess.run([args.node,"evaluation/benchmark630/browser.mjs","control",args.url,str(raw),"load"],
                   cwd=ROOT,env=env,check=True)
    rows = [r for r in map(json.loads,raw.read_text("utf8").splitlines()) if r.get("event")=="result"]
    expected = {f"{rep}/{load}/{item}" for rep in range(1,spec["repetitions"]+1) for load in spec["loads"] for item in spec["cases"]}
    if {r["key"] for r in rows}!=expected or len(rows)!=len(expected):
        raise ValueError("Incomplete load run")
    print("Completed",args.tag,len(rows))


if __name__=="__main__":
    main()

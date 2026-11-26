"""Keep unseen student inputs sealed while earlier answers still have an unresolved finding."""
import argparse
from hashlib import sha256
import json
from pathlib import Path


def finding(suite,row,mark):
    first,total=row.get("first_s"),row.get("done_s")
    if mark["grade"]=="P" and row.get("done") and first is not None and total is not None and total<60:
        return None
    return {"suite":suite,"key":row["key"],"id":row["id"],"grade":mark["grade"],
            "answer_sha256":mark["answer_sha256"],"done":bool(row.get("done")),
            "first_s":first,"done_s":total,"reason":mark.get("reason","")}


def unresolved(report, reviews=None):
    items={(row["suite"],row["key"]):row for row in report["items"]}
    if len(items)!=len(report["items"]):raise ValueError("Duplicate historical condition")
    reviewed=set()
    if reviews:
        if reviews.get("build")!=report["build"]:raise ValueError("Unrelated review build")
        for review in reviews["items"]:
            key=review["suite"],review["key"]
            row=items[key]
            if (key in reviewed or row["answer_sha256"]!=review["answer_sha256"]
                    or not row["done"] or row["grade"] not in ("S","F","H")
                    or row["first_s"] is None or row["done_s"] is None or row["done_s"]>=60
                    or review["conclusion"]!="source_supported" or not review["reference"].strip()
                    or not review["reason"].strip()):
                raise ValueError("Historical finding is not resolved by this source review")
            reviewed.add(key)
    return len(items)-len(reviewed)+len(report["functional"])


def review(assets, build, independent):
    directory=assets/(("comparison-" if independent else "history-comparison-")+build)
    report=directory/("independent-review.json" if independent else "historical-review.json")
    findings=json.loads(report.read_bytes())
    if findings["build"]!=build:raise ValueError("Wrong comparison build")
    notes=directory/"source-review.json"
    source=json.loads(notes.read_bytes()) if notes.is_file() else None
    return unresolved(findings,source),{"findings_sha256":sha256(report.read_bytes()).hexdigest(),"source_review":source}


def close(assets,build):
    decision={}
    for name in ("historical","independent"):
        pending,evidence=review(assets,build,name=="independent")
        if pending:raise ValueError("Unresolved "+name+" findings")
        decision[name]=evidence
    proof=(assets/("comparison-"+build)/"delivery.json").read_bytes()
    if json.loads(proof)["candidate"]!=build:raise ValueError("Different final measured build")
    decision["candidate"]=build
    decision["package_sha256"]=json.loads(proof)["sha256"]
    finish=assets/"finished"
    finish.mkdir(exist_ok=True)
    for filename,data in (("resolution.json",(json.dumps(decision,ensure_ascii=False,indent=2)+"\n").encode()),("delivery.json",proof)):
        path=finish/filename
        if path.exists() and path.read_bytes()!=data:raise ValueError("Changed final study")
        if not path.exists():
            temp=path.with_suffix(".pending")
            temp.write_bytes(data)
            temp.replace(path)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("assets",type=Path);p.add_argument("build")
    p.add_argument("--independent",action="store_true")
    p.add_argument("--close",action="store_true")
    a=p.parse_args()
    if a.close:
        close(a.assets,a.build)
    else:
        pending,_=review(a.assets,a.build,a.independent)
        raise SystemExit(3 if pending else 0)

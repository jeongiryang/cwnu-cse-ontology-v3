"""Keep unseen student inputs sealed while earlier answers still have an unresolved finding."""
import argparse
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


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("assets",type=Path);p.add_argument("build")
    a=p.parse_args()
    directory=a.assets/("history-comparison-"+a.build)
    report=json.loads((directory/"historical-review.json").read_bytes())
    if report["build"]!=a.build:raise ValueError("Wrong historical comparison")
    notes=directory/"source-review.json"
    pending=unresolved(report,json.loads(notes.read_bytes()) if notes.is_file() else None)
    raise SystemExit(3 if pending else 0)

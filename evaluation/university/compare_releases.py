"""Compare two completed, source-graded runs without mixing conditions or streaming timings."""
import argparse
import json
from pathlib import Path
from collections import Counter
from evaluation.university.report import read_jsonl, read, write


def compare(left,right):
    a=read_jsonl(left/"responses.jsonl")
    b=read_jsonl(right/"responses.jsonl")
    fields=("key","id","question","fixture","primer")
    if [[r[k] for k in fields] for r in a]!=[[r[k] for k in fields] for r in b]:
        raise ValueError("Comparison requires identical student conditions in order")
    sa=read(left/"sheets.json");sb=read(right/"sheets.json")
    if {k:(r["sha256"],r["form"]) for k,r in sa.items()}!={k:(r["sha256"],r["form"]) for k,r in sb.items()}:
        raise ValueError("Workbook inputs differ")
    grades_a=read(left/"judgments.json");grades_b=read(right/"judgments.json")
    ra=read(left/"report/summary.json");rb=read(right/"report/summary.json")
    groups={}
    for name in ra["groups"]:
        x,y=ra["groups"][name],rb["groups"][name]
        groups[name]={"before":x,"after":y,"change_full":y["full"]-x["full"],
                      "change_seconds":{clock:{p:round(y["timings_s"][clock][p]-x["timings_s"][clock][p],4)
                                     for p in ("median","p95")} for clock in ("first_s","done_s")
                                     if x["timings_s"][clock]["n"] and y["timings_s"][clock]["n"]}}
    return {"original":ra["build"],"candidate":rb["build"],"groups":groups,"workbooks":{"before":ra["workbooks"],"after":rb["workbooks"]},
            "grade_changes":dict(Counter(grades_a[r["key"]]["grade"]+"→"+grades_b[r["key"]]["grade"] for r in a)),
            "regressions":[{"id":r["id"],"question":r["question"],"previous":old["answer"],"actual":r["answer"],
                           "reason":grades_b[r["key"]]["reason"]} for old,r in zip(a,b)
                           if grades_a[r["key"]]["grade"]=="P" and grades_b[r["key"]]["grade"]!="P"]}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for arg in ("before","after","output"):parser.add_argument(arg,type=Path)
    a=parser.parse_args()
    write(a.output,compare(a.before,a.after))

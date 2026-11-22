"""Match repeated answers to a previously reviewed meaning for the same question."""
import argparse
import hashlib
import json
from pathlib import Path

from evaluation.common_retest.review import bank, rubric
from evaluation.student_field.conclusions import equivalents
from evaluation.student_field.teacher import ROOT, read, save

OUT = ROOT/"reports/performance"


def rows(path):
    return [r for r in map(json.loads,path.read_text("utf8").splitlines()) if r.get("event")=="result"]


def run(tag, pending_file=None):
    source = ROOT/"reports/student-field"
    registered = read(OUT/(tag+"-run.json"))["panel"]
    actual = rows(OUT/(tag+".jsonl"))
    expected = {f"{rep}/{load}/{item}" for rep in range(1,registered["repetitions"]+1) for load in registered["loads"] for item in registered["cases"]}
    if len(actual)!=len(expected) or {r["key"] for r in actual}!=expected:
        raise ValueError("Review starts only after the full panel closes")
    qs = bank("630")
    known = {}
    for path in source.glob("*-630-judgments.json"):
        grades = read(path)
        raw = path.with_name(path.name.replace("-judgments.json",".jsonl"))
        for row in rows(raw):
            item = row["id"]
            if item in registered["cases"] and row["outcome"]=="done" and row.get("wire_matches_ui") and item in grades:
                known[item,equivalents(row["text"])] = grades[item]
    manual_file = OUT/"semantic.json"
    manual = read(manual_file) if manual_file.exists() else {}
    result, pending = {}, []
    for r in actual:
        item = r["id"]
        if r.get("question")!=qs[item]["question"] or r["outcome"]!="done" or not r.get("wire_matches_ui"):
            result[r["key"]] = {"grade":"E","reason":"화면·종료 이벤트 또는 원래 질문을 검증하지 못함.","stage":"스트리밍 완료"}
            continue
        signature = hashlib.sha256(r["text"].encode()).hexdigest()
        grade = manual.get(item,{}).get(signature) or known.get((item,equivalents(r["text"])))
        if grade:
            result[r["key"]] = grade
        else:
            pending.append({"key":r["key"],"id":item,"hash":signature,"question":r["question"],"gold":rubric(qs[item],"630"),"text":r["text"]})
    if pending_file:
        save(pending_file,pending)
    elif pending:
        raise ValueError(f"{len(pending)} answers require semantic review")
    else:
        save(OUT/(tag+"-judgments.json"),result)
    print(tag,len(result),"reviewed,",len(pending),"pending")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("tag")
    p.add_argument("--pending",type=Path)
    a=p.parse_args()
    run(a.tag,a.pending)

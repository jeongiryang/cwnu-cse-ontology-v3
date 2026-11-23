"""Evaluate the semantic grader on previously adjudicated right and wrong answers."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .review import references,read_jsonl


def prepare(directory):
    refs=references()
    chosen={}
    for key,ref in refs.items():
        for phase in ("before","intermediate"):
            observation=ref.get(phase) or {}
            if observation.get("grade") in ("S","F"):
                chosen[key]=observation
                break
    n=len(chosen)
    for key in sorted(set(refs)-set(chosen))[:n]:
        chosen[key]=refs[key]["after"]
    directory.mkdir(parents=True,exist_ok=True)
    scores={}
    with (directory/"responses.jsonl").open("w",encoding="utf8") as output:
        for key in sorted(chosen):
            ref=refs[key];hit=chosen[key]
            scores[key]={"grade":hit["grade"],"reason":hit["reason"]}
            row={k:ref[k] for k in ("key","id","question","primer","fixture")}
            row.update(answer=hit["current"],done=True,source_pages=hit["pages"],
                       interview_refs=["조교 인터뷰"] if "[조교 인터뷰]" in hit["current"] else [])
            output.write(json.dumps(row,ensure_ascii=False)+"\n")
    (directory/"gold.json").write_text(json.dumps(scores,ensure_ascii=False,indent=2),encoding="utf8")
    print(len(scores),dict(Counter(r["grade"] for r in scores.values())))


def describe(directory, decisions):
    gold=json.loads((directory/"gold.json").read_bytes());rows=read_jsonl(decisions)
    if set(gold)!={x["key"] for x in rows}:raise ValueError("Control coverage")
    labels=Counter((gold[r["key"]]["grade"],r["grade"]) for r in rows)
    print("binary match",sum((a=="P")==(b=="P") and n or 0 for (a,b),n in labels.items()),"/",len(gold))
    print("reference/reader",dict(labels))
    for r in rows:
        if (gold[r["key"]]["grade"]=="P")!=(r["grade"]=="P"):
            print(r["id"],gold[r["key"]]["grade"],r["grade"],r["reason"])


if __name__=="__main__":
    arg=argparse.ArgumentParser()
    arg.add_argument("directory",type=Path);arg.add_argument("--decisions",type=Path)
    args=arg.parse_args()
    if args.decisions:describe(args.directory,args.decisions)
    else:prepare(args.directory)

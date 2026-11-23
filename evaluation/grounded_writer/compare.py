"""Compare two sealed LLM evaluations with the same historical inputs and source key."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
from statistics import median

from .metrics import distribution, verify_inputs
from .review import digest, read_jsonl, references


def compare(first, last, output):
    a = read_jsonl(first / "responses.jsonl")
    b = read_jsonl(last / "responses.jsonl")
    verify_inputs(a,b)
    left = json.loads((first / "judgments.json").read_bytes())
    right = json.loads((last / "judgments.json").read_bytes())
    ref = references()
    counts = Counter()
    changes = []
    buckets = defaultdict(list)
    for earlier, later in zip(a,b):
        k = later["key"]
        hit, end = left[k], right[k]
        for attempt, review in ((earlier,hit),(later,end)):
            if digest(attempt["answer"]) != review["answer_sha256"]:
                raise ValueError("Judgment does not match the paired response")
        pair = hit["grade"] + "→" + end["grade"]
        counts[pair] += 1
        for bucket in ("전체", ref[k]["previous_group"], "기존 공개 경로 " + "/".join(ref[k]["after"]["routes"]),
                       "최종 작성 모델 " + ((later.get("writer") or {}).get("model") or "전송 실패")):
            buckets[bucket].append((earlier,later,hit,end))
        writer = later.get("writer") or {}
        if writer.get("guard"):
            buckets["4B 검증 종류 " + writer["lookup_kind"]].append((earlier,later,hit,end))
        if writer.get("lookup_retry"):
            buckets["4B 확인 후 27B 전환"].append((earlier,later,hit,end))
        if later["fixture"]:
            buckets["성적표 첨부"].append((earlier,later,hit,end))
        if later["primer"]:
            buckets["이전 발화 있음"].append((earlier,later,hit,end))
        if hit["grade"] != end["grade"]:
            changes.append({"key":k,"id":later["id"],"question":later["question"],"fixture":later["fixture"],
                            "primer":later["primer"],"reference":ref[k]["after"]["current"],"first":earlier["answer"],
                            "first_judgment":hit,"optimized":later["answer"],"optimized_judgment":end})
    summary = {}
    for name, pairs in buckets.items():
        before, after, old_grades, grades = zip(*pairs)
        group = {"n":len(pairs),"first_full":sum(v["grade"]=="P" for v in old_grades),
                 "optimized_full":sum(v["grade"]=="P" for v in grades),
                 "new_full":sum(g["grade"]!="P" and h["grade"]=="P" for g,h in zip(old_grades,grades)),
                 "lost_full":sum(g["grade"]=="P" and h["grade"]!="P" for g,h in zip(old_grades,grades))}
        for key in ("first_s","done_s"):
            delta=[r[key]-s[key] for s,r,_,_ in pairs if s.get(key) is not None and r.get(key) is not None]
            group[key]={"first":distribution(before,key),"optimized":distribution(after,key),
                        "median_paired_delta_s":round(median(delta),5) if delta else None}
        summary[name]=group
    output.mkdir(parents=True,exist_ok=True)
    result={"transitions":dict(counts),"groups":summary}
    (output/"transitions.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    content=json.dumps(changes,ensure_ascii=False,separators=(",",":")).encode("utf8")
    (output/"changed-answers.json.gz").write_bytes(gzip.compress(content,mtime=0))
    print(dict(counts),summary["전체"])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("first","optimized","out"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    compare(args.first,args.optimized,args.out)

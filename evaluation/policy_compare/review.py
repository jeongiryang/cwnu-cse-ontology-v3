"""Only adjudicate after every scheduled browser submission has a terminal record."""
import argparse
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import sys

from evaluation.distillation.assess import GRADES, OUT as PREVIOUS, ROOT, bank_for, fingerprint, initial, read, records, verified_form
from evaluation.distillation.report import display_gold

OUT=ROOT/"reports/policy-compare"
FRESH={q["id"]:q for q in read(Path(__file__).with_name("holdout.json"))}
BANK={**bank_for("630"),**FRESH}
RUNS=("before-holdout","teacher-holdout","after-holdout","after-630","before-630")
DECISIONS=OUT/"semantic-review.json"

def dump(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf8",newline="\n")

def expected(name):
    if name.endswith("630"):return bank_for("630")
    if name.startswith("teacher"):return {k:q for k,q in FRESH.items() if not q.get("fixture")}
    return FRESH

@lru_cache(maxsize=1)
def complete():
    runs={}
    for name in RUNS:
        rows=records(OUT/(name+".jsonl"))
        if set(rows)!=set(expected(name)):
            raise SystemExit(f"Collection is incomplete: {name} has {len(rows)} of {len(expected(name))}.")
        runs[name]=rows
    return runs

@lru_cache(maxsize=1)
def precedent():
    old=read(PREVIOUS/"release-judgments.json")
    store={}
    for logical,actual in (("student-630","release-630"),("base-630","base-630")):
        for k,r in records(PREVIOUS/(actual+".jsonl")).items():
            if r["outcome"]=="done":
                j=old[logical][k]
                store[(k,fingerprint(r["text"]))]={field:j[field] for field in ("grade","reason")} | {"method":"이전 측정에서 문항과 실제 답변이 일치"}
    return store

def judgments():
    runs=complete()
    manual=read(DECISIONS) if DECISIONS.exists() else {}
    result={}
    for name,rs in runs.items():
        old=initial("release-630",rs) if name.endswith("630") else {}
        marks={}
        for k,r in rs.items():
            sig=fingerprint(r["text"]); q=BANK[k]
            if r["outcome"]!="done":
                j={"grade":"E","reason":"최초 제출에서 화면에 완료된 본문이 전달되지 않았다.","method":"브라우저·서비스 기록"}
            else:
                j=manual.get(k,{}).get(sig) or precedent().get((k,sig)) or old.get(k)
                if not j and q.get("expected_values"):
                    j=verified_form(q,r)
            marks[k]=j
        result[name]=marks
    return result

def pending():
    rs=complete(); seen={}
    for name,marks in judgments().items():
        for k,j in marks.items():
            if j:continue
            raw=rs[name][k]["text"]
            seen[k+"@"+fingerprint(raw)]=raw
    return dict(sorted(seen.items()))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["list","mark","counts"])
    p.add_argument("--prefix",default="");p.add_argument("--count",type=int,default=12);p.add_argument("--offset",type=int,default=0)
    args=p.parse_args()
    items=pending()
    if args.command=="counts":
        from collections import Counter
        for k,v in judgments().items():print(k,dict(Counter(m["grade"] if m else "?" for m in v.values())))
        return
    if args.command=="mark":
        marks=read(DECISIONS) if DECISIONS.exists() else {}
        for short,decision in json.load(sys.stdin).items():
            matches=[key for key in items if key.startswith(short)]
            assert len(matches)==1,short
            k,sig=matches[0].split("@");grade,why=decision.split("|",1)
            assert grade in GRADES and why.strip()
            marks.setdefault(k,{})[sig]={"grade":grade,"reason":why,"method":"응답 구성을 가린 원자료 의미 판독"}
        dump(DECISIONS,marks)
        return
    items={key:text for key,text in items.items() if key.startswith(args.prefix)}
    for key in list(items)[args.offset:args.offset+args.count]:
        k,sig=key.split("@"); q=BANK[k]
        print(k+"@"+sig[:10],q["question"],"|",display_gold(q),"\n"," ".join(items[key].split()))
    print(f"unreviewed {len(items)}")

if __name__=="__main__":main()

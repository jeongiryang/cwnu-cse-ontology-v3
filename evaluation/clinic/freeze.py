"""Check against older banks and archived teacher/student prompts before measuring."""
from collections import defaultdict
import gzip
import hashlib
import json
import random

from .bank import HERE, generate
from evaluation.solo.bank import ROOT, OUT, source, write
from evaluation.solo.overlap import grams, normalize


def advising(file="advising.txt",prefix="CL-A"):
    courses=defaultdict(list)
    for r in source():courses[r["course_code"]].append(r)
    policies={r["id"]:r for r in json.loads((ROOT/"data/interview-policies.json").read_bytes())}
    result=[]
    for line in (HERE/file).read_text("utf8").splitlines():
        group,tokens,q,gold,*fixture=line.split("|");refs=[];pages=set();sources=[]
        for token in tokens.split(","):
            if token=="service":sources.append("사용자 제공 자료의 범위");continue
            if token[0]=="t":sources+=policies[token[1:]]["references"];continue
            if token[0]=="p":
                page=int(token[1:]);pages.add(page);refs.append(f"pdf19:curriculum:2026:page:{page:02}")
            else:
                assert token in courses,token
                for row in courses[token]:
                    refs.append(row["id"]);pages.add(row["excerpt_page"])
        case=dict(id=f"{prefix}-{len(result)+1:02}",group=group,operation=group,question=q,gold=gold,
                  pages=sorted(pages),source_ids=refs,source=", ".join(sources),answer={})
        if fixture:case["fixture"]=fixture[0]
        result.append(case)
    return result


def overlap(cases):
    old={}
    for path in sorted((ROOT/"evaluation").rglob("*.json")):
        if path.stem.startswith("clinic-"):continue
        data=json.loads(path.read_text("utf-8-sig"))
        if isinstance(data,list):
            for r in data:
                if isinstance(r,dict) and r.get("question"):old.setdefault(normalize(r["question"]),r["question"])
    for path in (ROOT/"reports/qa-history/runs").rglob("*.gz"):
        if path.name.startswith("clinic-"):continue
        with gzip.open(path,"rt",encoding="utf8") as fp:
            for line in fp:
                s=json.loads(line).get("input")
                if isinstance(s,str) and s.strip():old.setdefault(normalize(s),s)
    idx=defaultdict(list);lengths=[]
    for i,k in enumerate(old):
        g=grams(k);lengths.append(len(g))
        for t in g:idx[t].append(i)
    catalog=list(old.values());pairs=[]
    for r in cases:
        key=normalize(r["question"]);assert key not in old,(r["id"],old.get(key))
        g=grams(key);hit=defaultdict(int)
        for t in g:
            for i in idx[t]:hit[i]+=1
        best,i=max(((n/(len(g)+lengths[i]-n),i) for i,n in hit.items()),default=(0,0))
        pairs.append(dict(id=r["id"],jaccard=round(best,4),nearest=catalog[i]))
    return dict(earlier_distinct=len(old),new_distinct=len(cases),normalized_duplicates=0,nearest=sorted(pairs,key=lambda x:-x["jaccard"]))


def main():
    items=generate();extra=advising()
    assert len(items)==450 and len(extra)==50,(len(items),len(extra))
    assert len({normalize(q["question"]) for q in items+extra})==500
    rng=random.Random(826032);dev=[];blind=[]
    for i in range(18):
        rows=items[25*i:25*(i+1)];rng.shuffle(rows)
        dev+=rows[:21];blind+=rows[21:]
    rng.shuffle(extra);dev+=extra[:22];blind+=extra[22:]
    rng.shuffle(dev);rng.shuffle(blind)
    audit=overlap(dev+blind)
    folder=ROOT/"reports/clinic";folder.mkdir(exist_ok=True)
    for name,cases in (("clinic-dev400",dev),("clinic-blind100",blind)):
        write(name,cases)
        audit[name]=hashlib.sha256((OUT/(name+".json")).read_bytes()).hexdigest()
    (folder/"frozen.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    print(len(dev),len(blind),audit["earlier_distinct"],audit["nearest"][:3])

def confirmation():
    extra=advising("transfer.txt","CL-T")
    current={normalize(q["question"]) for bank in ("clinic-dev400","clinic-blind100")
             for q in json.loads((OUT/(bank+".json")).read_bytes())}
    assert len(extra)==12 and len({normalize(q["question"]) for q in extra})==12
    assert all(normalize(q["question"]) not in current for q in extra)
    overlap(extra)
    write("clinic-confirm12",extra)


if __name__=="__main__":
    main()
    confirmation()

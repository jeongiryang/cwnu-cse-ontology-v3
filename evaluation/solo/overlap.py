"""Screen first-seen prompts against prior checked-in question sets; preserve nearest pairs."""
from collections import defaultdict
import json
import re
import unicodedata

from .bank import ROOT, OUT


def normalize(text):
    return re.sub(r"[^가-힣a-z0-9]", "", unicodedata.normalize("NFKC", text).lower())


def grams(text):
    return {text[i:i+3] for i in range(len(text)-2)}


def main():
    candidates = json.loads((OUT/"solo-independent500.json").read_bytes())
    previous={}
    for path in sorted((ROOT/"evaluation").rglob("*.json")):
        if path.name in {"solo-independent500.json","solo-transfer.json","solo-confirm16.json","solo-repeat6.json","solo-boundary8.json"}:
            continue
        data=json.loads(path.read_text("utf-8-sig"))
        if not isinstance(data,list):
            continue
        for row in data:
            if isinstance(row,dict) and isinstance(row.get("question"),str):
                key=normalize(row["question"])
                previous.setdefault(key,(str(path.relative_to(ROOT)).replace("\\","/"),row.get("id"),row["question"]))
    prior=list(previous)
    lengths=[]
    index=defaultdict(list)
    for j,key in enumerate(prior):
        s=grams(key);lengths.append(len(s))
        for g in s:
            index[g].append(j)
    pairs=[]
    for row in candidates:
        key=normalize(row["question"]);query=grams(key);matches=defaultdict(int)
        for g in query:
            for j in index[g]:
                matches[j]+=1
        score,j=max(((n/(len(query)+lengths[j]-n),j) for j,n in matches.items()),default=(0,0))
        path,ident,text=previous[prior[j]]
        pairs.append(dict(id=row["id"],nearest=ident,source=path,question=row["question"],previous=text,
                          normalized_equal=key in previous,trigram_jaccard=round(score,4)))
    pairs.sort(key=lambda x:-x["trigram_jaccard"])
    report=dict(previous_unique=len(previous),current_unique=len({normalize(r["question"]) for r in candidates}),
                normalized_duplicates=sum(p["normalized_equal"] for p in pairs),nearest_pairs=pairs)
    dest=ROOT/"reports/solo/question-overlap.json";dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    print(report["previous_unique"],report["current_unique"],report["normalized_duplicates"],[(p["id"],p["trigram_jaccard"]) for p in pairs[:5]])


if __name__=="__main__":
    main()

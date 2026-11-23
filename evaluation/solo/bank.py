"""Freeze source-backed student scenarios. No product handler is imported."""
from collections import defaultdict
import gzip
import json
from pathlib import Path
import random
import re
import unicodedata

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
OUT=ROOT/"evaluation/student_field"


def write(name,rows):
    (OUT/(name+".json")).write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")


def source():
    with gzip.open(ROOT/"data/curriculum.json.gz","rt",encoding="utf8") as f:
        data=json.load(f)
    return [n["properties"] for n in data["nodes"] if n["properties"].get("kind")=="CourseOffering"]


def manual(path,prefix):
    bycode=defaultdict(list)
    for row in source():
        bycode[row["course_code"]].append(row)
    data=[]
    for line in path.read_text("utf8").splitlines():
        if not line.strip():continue
        group,refs,question,gold,*fixture=line.split("|")
        pages=set();ids=[]
        for token in refs.split(","):
            if token=="service":continue
            if token.startswith("p"):
                page=int(token[1:]);pages.add(page);ids.append(f"pdf19:curriculum:2026:page:{page:02}")
            else:
                if token not in bycode:raise ValueError(token)
                for r in bycode[token]:
                    pages.add(r["excerpt_page"]);ids.append(r["id"])
        item=dict(id=f"{prefix}-{len(data)+1:03}",question=question,gold=gold,group=group,operation=group,
                  source_ids=ids,pages=sorted(pages),answer={},source="원문과 가상 성적표" if fixture else "교육과정 원문 또는 인터뷰")
        if refs=="service":item["source"]="서비스의 타인 학적 조회 범위와 현재 사용자 파일 분리"
        if fixture:
            if fixture[0].startswith("@"):item["primer"]=fixture[0][1:]
            else:item["fixture"]=fixture[0]
        data.append(item)
    return data


if __name__=="__main__":
    dev=manual(HERE/"diagnostic.txt","SO-D")
    assert len(dev)==32
    write("solo-diagnostic",dev)
    from evaluation.solo.coverage import scenarios
    fixtures=json.loads((ROOT/"evaluation/benchmark630/sheets/cases.json").read_bytes())
    authored=manual(HERE/"independent.txt","SO-I")
    rng=random.Random(2026112302)
    field=scenarios(rng,source(),fixtures)
    assert len(authored)==56 and len(field)==444
    all_cases=authored+field
    rng.shuffle(all_cases)
    def normalized(s):return re.sub(r"[^가-힣a-z0-9]","",unicodedata.normalize("NFKC",s).lower())
    fresh={normalized(q["question"]) for q in all_cases}
    assert len(fresh)==500
    old=set()
    for file in (ROOT/"evaluation").rglob("*.json"):
        if file.name=="solo-independent500.json":continue
        data=json.loads(file.read_bytes().decode("utf-8-sig"))
        if isinstance(data,list):old.update(normalized(x["question"]) for x in data if isinstance(x,dict) and x.get("question"))
    if old & fresh:raise ValueError("A proposed question already exists in an evaluation bank")
    write("solo-independent500",all_cases)

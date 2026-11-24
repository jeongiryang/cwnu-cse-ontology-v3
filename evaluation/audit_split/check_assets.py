"""Offline checks of the exam files and references. This process has no chatbot or model endpoint."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
from openpyxl import load_workbook
from .source_bank import OUT, ROOT, norm
from .student_files import courses_from_source


def verify(history=None):
    read=lambda name:json.loads((OUT/name).read_bytes())
    specs=read("sheet-specs.json");sheets=read("sheets.json");cases=read("cases.json")
    with gzip.open(ROOT/"data/university-2026.jsonl.gz","rt",encoding="utf8") as f:
        pages={p["page"]:p for l in f if (p:=json.loads(l))}
    catalog={r[0]:r for r in courses_from_source(pages)}
    required={code for code,row in catalog.items() if row[3]=="전공필수"}
    balances={r[4] for r in catalog.values() if r[3]=="균형교양"}
    assert len(required)==9 and len(balances)==4
    hashes=set();types=Counter()
    for fx,s in sheets.items():
        f=ROOT/s["file"];digest=hashlib.sha256(f.read_bytes()).hexdigest()
        assert digest==s["sha256"] and digest not in hashes
        hashes.add(digest)
        book=load_workbook(f,read_only=True,data_only=True)
        rows=[[v if v is not None else "" for v in r] for r in book.active.values];book.close()
        assert rows==specs[fx]["rows"]
        accepted=[]
        if s["form"]["mode"]=="list":
            for code,name in rows[1:]:
                r=catalog[code];assert norm(name)==norm(r[1])
                accepted.append((code,r[2],r[3]))
        else:
            valid=[r for r in rows[1:] if r[5]=="이수" and r[3] not in ("F","NP")]
            codes=Counter(r[0] for r in valid)
            for code,name,credit,grade,cat,state in valid:
                if codes[code]>1:continue
                if code in catalog:
                    course=catalog[code];assert norm(course[1])==norm(name) and (course[2],course[3])==(credit,cat)
                else:assert cat=="졸업잔여" and code.startswith("XC")
                accepted.append((code,credit,cat))
        sums=Counter()
        for code,credit,cat in accepted:sums[cat]+=credit
        gen=sum(v for k,v in sums.items() if "교양" in k)
        total=sum(sums.values())-max(gen-42,0)
        assert s["rules"]["total"]=={"earned":total,"required":130},fx
        seen={c for c,_,_ in accepted}
        balanced_seen={catalog[c][4] for c in seen if c in catalog and catalog[c][3]=="균형교양"}
        complete=s["form"]["complete"]=="true"
        meets=(total>=130 and min(gen,42)>=34 and sums["균형교양"]>=12
               and sums["기초교양"]>=(7 if s["form"]["english_exempt"]=="true" else 9)
               and sums["졸업잔여"]>=18 and sums["전공선택"]>=57 and required<=seen and balances<=balanced_seen)
        expected="충족" if meets else "미충족" if complete else "확인 필요"
        assert s["coursework_status"]==expected and s["certification_status"]=="확인 필요",fx
        types[(s["form"]["mode"],expected)]+=1
    audit={"questions":len(cases),"unique_xlsx":len(hashes),"independent_numeric_and_rule_checks":len(sheets),
           "synthetic_conditions":{"/".join(k):v for k,v in types.items()},
           "sheets_manifest_sha256":hashlib.sha256((OUT/"sheets.json").read_bytes()).hexdigest()}
    if history:
        with sqlite3.connect(history.resolve().as_uri()+"?mode=ro",uri=True) as db:
            old={norm(q) for q, in db.execute("select distinct question from attempts") if q}
            audit["archived_attempts_compared"]=db.execute("select count(*) from attempts").fetchone()[0]
        assert not [q for q in cases if norm(q["question"]) in old]
        prior="\n".join(old)
        assert not [c for c in cases if c["category"] in ("학과 편성표","대화 맥락") and any(norm(code) in prior for code in c["source_key"][1:])]
        audit["overlap_with_qa_database"]=0
    return audit


if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--history",type=Path);a=p.parse_args()
    print(json.dumps(verify(a.history),ensure_ascii=False,indent=2))

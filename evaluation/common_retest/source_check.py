"""Read PDF table cells directly to independently check the main factual answer keys."""
import gzip
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

import pdfplumber

from .measure import ROOT,OUT

def normal(value):
    return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC",str(value or "")).lower())

def main():
    pdf=ROOT/"sources/curriculum-2026.pdf"
    bundle=json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))
    nodes={n["properties"]["id"]:n["properties"] for n in bundle["nodes"]}
    with pdfplumber.open(pdf) as doc:tables={i:p.extract_tables() for i,p in enumerate(doc.pages,1)}
    counts=Counter(); differences=[]
    for bank in ("fresh","independent","sealed","confirmation","unseen"):
        qs=json.loads((Path(__file__).parent/(bank+".json")).read_text("utf8"))
        for q in qs:
            for ident in q["source_ids"]:
                r=nodes[ident]; p=r["excerpt_page"]
                if r.get("kind")=="Alignment":
                    section,row,column=map(int,re.search(r":table:(\d+):row:(\d+):cell:(\d+)$",r["source_unit_ids"][0]).groups())
                    t=tables[p][section-1]
                    cells=[("연계 세기",t[row][column],{"high":"◉","low":"〇","none":""}[q["strength"]]),
                           ("행 제목",normal(t[row][0]),normal(r["subject"])),("열 제목",normal(t[0][column]),normal(r["target"]))]
                elif r.get("kind")=="CourseOffering":
                    table=tables[p][r["table_index"]-1]; i=r["table_row"]; line=table[i]
                    is_major=p in (17,18)
                    lookup=({"course_code":3,"course_name":4,"english_name":5,"credits":6,"theory_hours":7,"practical_hours":8,
                             "category":2,"competency":9,"major_ability_main":10,"minor_required":4} if is_major else
                            {"course_code":2,"course_name":3,"english_name":4,"credits":5,"theory_hours":6,"practical_hours":7,
                             "category":0,"area":1,"competency":9,"related_department":10})
                    fields=set(q.get("expected_values",{}))|set(q.get("check_fields",[]))|{"course_code"}
                    if q.get("numeric",{}).get("kind")=="sum":fields.add("credits")
                    if q.get("pair_field"):fields.add(q["pair_field"])
                    cells=[]
                    for f in sorted(fields):
                        c=lookup[f];literal=line[c]
                        if f in ("category","area") and not literal:
                            literal=next((table[j][c] for j in range(i-1,1,-1) if table[j][c]),"")
                        if f=="minor_required":got,wanted=("※" in (literal or "")),r[f]
                        else:got,wanted=normal(literal),normal(str(r[f]))
                        cells.append((f,got,wanted))
                else:continue
                for field,actual,wanted in cells:
                    counts[bank]+=1
                    if actual!=wanted:differences.append(dict(id=q["id"],field=field,page=p,pdf=actual,key=wanted))
    artifact=dict(pdf_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),checks=counts,differences=differences)
    (OUT/"source-check.json").write_text(json.dumps(artifact,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    print(counts,"differences",len(differences))
    if differences:print(differences[:8])

if __name__=="__main__":main()

"""Compare case operands to original PDF table cells, independently of the chat system."""
import argparse
from collections import Counter
import gzip
import hashlib
from pathlib import Path
import re
import unicodedata
import json
import pdfplumber
from .teacher import ROOT,HERE,OUT,read,save


def form(s):
    return re.sub(r"[^가-힣a-z0-9]+","",unicodedata.normalize("NFKC",str(s if s is not None else "")).lower())


def main(bank):
    source=ROOT/"sources/curriculum-2026.pdf"
    nodes={n["id"]:n["properties"] for n in json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))["nodes"]}
    with pdfplumber.open(source) as pdf:tables={i:p.extract_tables() for i,p in enumerate(pdf.pages,1)}
    checked=Counter();disagreements=[]
    for q in read(HERE/(bank+".json")):
        for ref in q["source_ids"]:
            r=nodes[ref];page=r['excerpt_page'];data=[]
            if re.fullmatch(r"pdf19:curriculum:2026:page:\d{2}",ref):
                if page not in tables:raise ValueError(f"Missing PDF page {page}")
                checked["page_reference"]+=1
                continue
            if r['kind']=='CourseOffering':
                major=page in (17,18)
                lookup=({"course_code":3,"credits":6,"theory_hours":7,"practical_hours":8,"competency":9,"category":2,"offering_terms":1}
                        if major else {"course_code":2,"credits":5,"theory_hours":6,"practical_hours":7,"offering_terms":8,"category":0,"area":1,"competency":9,"related_department":10})
                lookup['english_name']=5 if major else 4
                lookup['course_name']=4 if major else 3
                if major:lookup['major_ability_main']=10
                t=tables[page][r["table_index"]-1];idx=r["table_row"]
                defaults={"course_code"}
                if bank.startswith(("solo-","clinic-")):
                    defaults.update(("course_name","credits"))
                for key in sorted(defaults|set(q.get("check_fields",[]))):
                    if key not in lookup:continue
                    column=lookup[key];cell=t[idx][column]
                    if not cell and key in ('category','area','offering_terms'):
                        cell=next((t[k][column] for k in range(idx-1,1,-1) if t[k][column]),"")
                    a=form(cell);b=form(r[key]) if key!="offering_terms" else form("".join(r[key]))
                    if key=="offering_terms" and a in ('전학기','12학기','1학기2학기'):a='12'
                    data.append((key,a,b))
            elif r['kind']=='Alignment':
                tableidx,row,col=map(int,re.search(r":table:(\d+):row:(\d+):cell:(\d+)$",r["source_unit_ids"][0]).groups())
                t=tables[page][tableidx-1]
                data=[('strength',t[row][col] or '',{'none':'','low':'〇','high':'◉'}[r['strength']]),
                      ('subject',form(t[row][0]),form(r['subject'])),('target',form(t[0][col]),form(r['target']))]
            elif r['kind']=='CurriculumTrack':
                t=tables[16][1];idx=int(re.search(r':row:(\d+)',r['id'])[1])
                for k,col in [('degree_track',1),('general_total_credits',6),('major_required_credits',8),('major_total_credits',11),('graduation_remaining_credits',12),('graduation_total_credits',13)]:
                    value=next((t[j][col] for j in range(idx,2,-1) if t[j][col] is not None),"")
                    data.append((k,form(value),form(r[k])))
            for k,a,b in data:
                checked[k]+=1
                if a!=b:disagreements.append(dict(case=q['id'],page=page,field=k,source=a,operand=b))
    report=dict(pdf=hashlib.sha256(source.read_bytes()).hexdigest(),bank=bank,checks=checked,total=sum(checked.values()),differences=disagreements)
    save(OUT/(bank+'-source.json'),report);print(report['total'],len(disagreements),disagreements[:4])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('bank');main(p.parse_args().bank)

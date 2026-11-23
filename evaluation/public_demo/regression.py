"""Replay the latest 500 student scenarios sequentially against the lab's deployed app."""
import json
import sys
from pathlib import Path
from time import perf_counter

import httpx
from evaluation.clinic.review import check
from evaluation.student_field.conclusions import equivalents

root = Path(__file__).resolve().parents[2]
bank = root / "evaluation/student_field"
sheets_dir = root / "evaluation/benchmark630/sheets"
def read(p):return json.loads(p.read_text(encoding="utf-8"))
sheets={v["id"]:v for v in read(sheets_dir/"cases.json")}
with httpx.Client(base_url=sys.argv[1],timeout=120,trust_env=False) as client, Path(sys.argv[2]).open("x",encoding="utf-8") as out:
    build=client.get("/api/health").json()["build"]
    for name,tag in [("clinic-dev400","clinic-v2-dev"),("clinic-blind100","clinic-v2-blind")]:
        prior={}
        for line in (root/"reports/student-field"/(tag+".jsonl")).read_text(encoding="utf-8").splitlines():
            row=json.loads(line)
            if row.get("event")=="result":prior[row["id"]]=row["text"]
        for q in read(bank/(name+".json")):
            body={"question":q["question"]};audit=None;fixture=q.get("fixture")
            if fixture:
                sh=sheets[fixture]; path=sheets_dir/sh["file"]
                with path.open("rb") as f:
                    response=client.post("/api/audit",data=sh["form"],files={"workbook":(path.name,f)})
                response.raise_for_status()
                receipt=response.json()
                body["audit_id"]=receipt["audit_id"]
                rules={r["key"]:r for r in receipt["rules"]}
                correct=(receipt["status"]==sh["expected"] and
                         all(rules.get(k,{}).get(f)==v for k,fields in sh["rules"].items() for f,v in fields.items()))
                audit={"file":fixture+".xlsx","actual":receipt["status"],"expected":sh["expected"],"matches":correct}
            t=perf_counter();answer="";first=None;event="";done=False;pages=[]
            with client.stream("POST","/api/chat",json=body) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if line.startswith("event: "):event=line[7:]
                    if not line.startswith("data: "):continue
                    obj=json.loads(line[6:])
                    if event=="delta" and obj["text"]:
                        if first is None:first=perf_counter()-t
                        answer+=obj["text"]
                    if event=="sources":pages=obj["pages"]
                    if event=="done":done=True
            total=perf_counter()-t
            grade="needs_review"
            if done and (not audit or audit["matches"]):
                if equivalents(answer)==equivalents(prior[q["id"]]):
                    grade="matches_graded_answer"
                else:
                    decision=check(q,{"text":answer})
                    if decision and decision["grade"]=="P":grade="source_oracle"
            out.write(json.dumps(dict(id=q["id"],question=q["question"],reference=q.get("gold"),build=build,
                        fixture=fixture,workbook_result=audit,answer=answer,source_pages=pages,matched=grade,done=done,
                        first_s=round(first,4) if first is not None else None,done_s=round(total,4)),ensure_ascii=False)+"\n")
            out.flush()

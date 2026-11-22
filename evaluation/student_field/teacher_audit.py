"""Exercise the teacher's advertised upload, review, apply-student-state, query workflow."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time
import uuid

import httpx
from .teacher import ROOT, OUT, BASE, read, save


def current():
    return datetime.now(timezone.utc).isoformat()


def audit(folder, query, label="table"):
    inputs=read(folder/"input.json")
    with httpx.Client(timeout=httpx.Timeout(165,connect=12)) as client:
        health=client.get(BASE+"/api/health").json()
        identity={k:health["runtime_identity"].get(k) for k in ("service_mode","answer_writer","model","graph","mode")}
        supports=client.get(BASE+"/").text
        kind=re.search(r'<input\b[^>]*id="upload-file"[^>]*accept="([^"]+)"',supports)
        save(OUT/"teacher-upload-capabilities.json",dict(utc=current(),accepted=kind[1].split(",") if kind else [],
                  extracts="/api/extract" in supports,normalizes="/api/normalize-upload" in supports,
                  student_state="student_state" in supports,identity=identity))
        summary=[]
        log=OUT/f"teacher-personal-{label}.jsonl"
        done={r["id"] for r in (json.loads(x) for x in log.read_text('utf8').splitlines())} if log.exists() else set()
        for idx,f in enumerate(inputs):
            key=f["id"];pdf=folder/(key+".pdf");content=base64.b64encode(pdf.read_bytes()).decode()
            extracted=folder/(key+".extracted.json")
            if not extracted.exists():
                response=client.post(BASE+"/api/extract",json=dict(filename=pdf.name,content_base64=content))
                response.raise_for_status();save(extracted,response.json())
            raw=read(extracted);lookup={r[0].upper():r for r in f["rows"]}
            review=[];good_codes=set();field_hits=dict(course_name=0,earned_credits=0,grade=0,classification=0)
            used=set()
            for candidate in raw["candidates"]:
                x=candidate["raw_values"];code=(x.get("course_code") or "").upper()
                row=lookup.get(code)
                if not row or code in used:continue
                used.add(code);good_codes.add(code)
                _,name,cr,grade,cat=row
                for namefield,want in [("course_name",name),("earned_credits",cr),("grade",grade),("classification",cat)]:
                    if str(x.get(namefield))==str(want):field_hits[namefield]+=1
                state="IN_PROGRESS" if grade=="수강중" else ("FAILED" if grade in ("F","W") else "COMPLETED")
                review.append(dict(candidate_id=candidate["candidate_id"],course_code=code,course_name=name,earned_credits=str(cr),
                                  semester="2026-1",classification=cat,completion_status=state,confirmed=True))
            payload=dict(student_fields=dict(student_id=f"202699{idx+1:02d}",department="컴퓨터공학과",admission_year="2026",
                                             credit_policy_year="2026",catalog_year="2026",program_type="SINGLE",confirmed=True),records=review)
            normalized=folder/(key+".normalized.json")
            if not normalized.exists():
                res=client.post(BASE+"/api/normalize-upload",json=dict(filename=pdf.name,content_base64=content,source_id=raw["source_id"],review=payload))
                res.raise_for_status();save(normalized,res.json())
            normal=read(normalized)
            row=dict(id=key,pdf_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),original_rows=len(lookup),
                extracted_candidates=raw["candidate_count"],matched_codes=len(good_codes),raw_field_exact=field_hits,
                absent_codes=sorted(set(lookup)-good_codes),normalized_usable=normal.get("usable_record_count"),
                normalized_unresolved=normal.get("unresolved_record_count"),confirmed_from_fixture=len(review))
            summary.append(row);save(OUT/f"teacher-extraction-{label}.json",summary)
            if not query:continue
            for j,(prompt,gold) in enumerate(zip(f["questions"],f["expected"])):
                ident=key+f"-{j+1}"
                if ident in done:continue
                rid=str(uuid.uuid4());now=time.perf_counter()
                res=client.post(BASE+"/api/query",json=dict(request_id=rid,expected_snapshot_id=health["snapshot_id"],
                    utterance=prompt,context={},student_state=normal["student_state"],use_local_llm=True))
                try:data=res.json()
                except ValueError:data={}
                edges=data.get("request_metrics") or {}
                result=dict(id=ident,utc=current(),case=key,question=prompt,gold=gold,title=f["title"],
                    http_status=res.status_code,request_id=rid,status=data.get("answer_status"),answer=data.get("answer_text") or "",
                    elapsed_ms=1000*(time.perf_counter()-now),queued_seconds=edges.get("queued_seconds"),
                    server_elapsed_seconds=edges.get("elapsed_seconds"),metrics=edges,identity=identity)
                with log.open("a",encoding="utf8",newline="\n") as o:o.write(json.dumps(result,ensure_ascii=False)+"\n")
                if res.status_code in (429,502,503):time.sleep(10)
                time.sleep(.4)
    print("teacher attachment profiles",len(summary))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("folder",type=Path);p.add_argument("--query",action="store_true")
    p.add_argument("--label",default="table")
    a=p.parse_args();audit(a.folder,a.query,a.label)

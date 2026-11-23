"""Compare each complete replay against labelled responses for the same prompt and context."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re
from evaluation.history_replay.inventory import ROOT, REPORTS, load_banks, read, write
from evaluation.student_field.conclusions import equivalents

@lru_cache(maxsize=180)
def labels(path):
    return read(path) if path.exists() else {}
@lru_cache(maxsize=1)
def teacher_labels():
    return {r["id"]:r for r in read(REPORTS/"student-field/teacher-review.json")}
def grade_for(a):
    src=a["source"];name=Path(src).stem; parent=(ROOT/src).parent; ident=a["id"];key=a.get("attempt_key") or ident
    if a.get("outcome") in ("error","incomplete"):return "E"
    if parent==REPORTS/"public-demo":
        if name=="first-questions" and ident in ("D04","D05"):return "S"
        if name=="public-browser" and ident=="H06":return "S"
        if name in ("first-questions","final-questions","production-questions","production-500","production-browser",
                    "public-browser","reference-checks","production-references","deploy-check","restart-check",
                    "production-sheets","final-sheets"):return "P"
        return None
    if a["system"]=="팀원":
        reviewed=teacher_labels().get(ident,{})
        if reviewed.get("accept") and reviewed.get("answer_sha256")==a.get("raw_answer_sha256"):return "P"
        reviewed=labels(REPORTS/"distillation/teacher-review.json").get(ident,{})
        if reviewed.get("accept") and reviewed.get("answer_sha256")==a.get("raw_answer_sha256"):return "P"
    direct=labels(parent/(name+"-judgments.json"))
    v=direct.get(key,direct.get(ident,{})) if isinstance(direct,dict) else {}
    if isinstance(v,dict) and v.get("grade"):return v["grade"]
    if parent==REPORTS/"student-field":
        semantic=labels(parent/"semantic.json").get(ident,{}).get(a.get("raw_answer_sha256"),{})
        if semantic.get("grade"):return semantic["grade"]
    if parent.name in ("common-retest","policy-compare","structured27","distillation"):
        for fn in ("verified-judgments.json","release-judgments.json","final-judgments.json","first-judgments.json","judgments.json"):
            rec=labels(parent/fn).get(name,{})
            v=rec.get(key,rec.get(ident,{})) if isinstance(rec,dict) else {}
            if isinstance(v,dict) and v.get("grade"):return v["grade"]
    if parent.name in ("benchmark630","three-way"):
        config=name.split("-")[0]
        if "panel" in name:
            vals=labels(parent/"repeat-judgments.json")
            v=next((r for r in vals if r["configuration"]==config and r["key"]==key),{})
        else:
            v=labels(parent/"judgments.json").get(ident,{})
            if parent.name!="three-way":v=v.get(config,{})
        return v.get("grade")
    if parent==REPORTS and name.endswith("-first"):
        config=name.split("-")[0]
        v=labels(REPORTS/"meaning-review.json").get(config,{}).get(ident,[])
        if v:return v[0]
    # The 11월 legacy reference stores its expert verdict as prose, not an exact grade.
    if name=="rc12-historical-professor" and str(a.get("outcome","")).startswith("내용 통과 · 상태 통과"):return "P"
    return None

def comparable(text):
    return equivalents(text or "").rstrip(" .!?")
def cites(text):
    pages=set(re.findall(r"\[발췌\s*([^\]]+?)쪽\]",text or ""))
    if "[조교 인터뷰]" in (text or ""):pages.add("조교 인터뷰")
    return pages
def pack(a,g):
    return {k:a.get(k) for k in ("id","source","line","answer","system","utc")}|{"grade":g}
def analyse(d, response_file, sheet_file, manual=None, reference_runs=()):
    items=read(d/"cases.json");by_key={c["key"]:c for c in items};bank=load_banks()
    old=defaultdict(list)
    with gzip.open(d/"attempts.jsonl.gz","rt",encoding="utf-8") as f:
        for l in f:
            a=json.loads(l)
            old[a["key"]].append(pack(a,grade_for(a)))
    from evaluation.student_field.fixture_errata import apply as check_sheet_key
    from evaluation.history_replay.replay import compare_sheet
    expected_sheets=read(d/"sheets.json")
    sheets={}
    for l in sheet_file.read_bytes().splitlines():
        book=json.loads(l)
        differences=compare_sheet(expected_sheets[book["id"]],book["actual"])
        if "differences" in book and differences!=book["differences"]:raise ValueError("Captured workbook difference changed")
        sheets[book["id"]]=check_sheet_key({"audit":{"fixture":book["id"],"differences":differences}})["audit"]
    result=[];todo=[]
    corrections=read(manual) if manual and manual.exists() else {}
    reviewed=defaultdict(list)
    for path in reference_runs:
        for item in read(path):
            if item["grade"] in ("P","S","F"):
                reviewed[item["key"]].append(item)
    for line in response_file.read_bytes().splitlines():
        r=json.loads(line);case=by_key[r["key"]];hist=old[r["key"]]
        previous_correct=[x for x in hist if x["grade"]=="P" and x["system"]!="팀원" and x.get("answer")]
        previous_miss=[x for x in hist if x["grade"] in ("S","F","E") and x["system"]!="팀원"]
        canonical=comparable(r["answer"])
        forms=[x for x in hist if x["grade"] and x["answer"] and comparable(x["answer"])==canonical
               and (not cites(x["answer"]) or cites(x["answer"]).issubset(cites(r["answer"])))]
        pass_forms=[x for x in forms if x["grade"]=="P"]
        issues=[x for x in forms if x["grade"] in ("S","F")]
        grade=None;why=None;method=None
        if not r["done"] or r.get("error") or not r["answer"].strip():
            grade,why,method="E","본문 스트리밍이 정상 완료되지 않았다.","전송"
        elif r["fixture"] and sheets[r["fixture"]]["differences"]:
            grade,why,method="F","첨부 판정과 원본 기준이 다르다.","엑셀 판정"
        elif (v:=corrections.get(r["key"])) and v["answer_sha256"]==hashlib.sha256(r["answer"].encode()).hexdigest():
            grade,why,method=v["grade"],v["reason"],v["stage"]
        elif verified:=next((v for v in reviewed[r["key"]] if comparable(v["current"])==canonical and cites(v["current"])==cites(r["answer"])),None):
            grade=verified["grade"];why=verified["reason"];method="이번 평가에서 검증한 답변 일치" if grade=="P" else verified["stage"]
        elif pass_forms and not issues:
            grade="P";why="같은 질문·첨부·이전 대화에서 채점된 정답과 핵심 본문이 일치한다.";method="검증된 답변 일치"
        if not grade and not issues:
            from evaluation.clinic.review import check as clinic_check
            from evaluation.solo.review import check as solo_check
            from evaluation.student_field.conclusions import reply
            from evaluation.student_field.structured_review import review
            q=next((bank[ident][case["question"]] for ident in case["ids"] if case["question"] in bank.get(ident,{})),None)
            if q and q.get("operation") and isinstance(q.get("answer",{}),dict):
                current={"text":r["answer"],"terminal":{"trace":{"routes":r["routes"],"fields":r["fields"],"evidence":[{"id":i} for i in r["evidence_ids"]]}},
                         "outcome":"done","wire_matches_ui":True}
                oracle=q.get("oracle") or {}
                mark=clinic_check(q,current) if "type" in oracle else solo_check(q,current)
                mark=mark or reply(q,current) or review(q,current)
                if mark and mark.get("grade")=="P":grade,why,method="P",mark["reason"],"원자료 채점 기준"
        best=next((x for x in reversed(previous_correct) if x.get("answer")),None)
        summary=dict(key=case["key"],id=case["id"],ids=case["ids"],question=case["question"],fixture=r["fixture"],primer=r["primer"],
                     reference=case["rubrics"],current=r["answer"],grade=grade or "?",reason=why,stage=method,
                     previous_pass=bool(previous_correct),previous_nonpass=bool(previous_miss),ours_before=any(x["system"]!="팀원" for x in hist),
                     prior_correct=best,first_s=r.get("first_s"),done_s=r.get("done_s"),pages=r.get("source_pages",[]),routes=r.get("routes",[]))
        result.append(summary)
        if not grade:
            todo.append({**summary,"matching_prior_grades":list({x["grade"] for x in forms}),"fields":r["fields"],
                         "earlier":(best or next((x for x in hist if x.get("answer")),{})).get("answer","")})
    write(d/"graded.json",result);write(d/"to-review.json",todo)
    print("assessed",len(result),"grades",dict(Counter(x["grade"] for x in result)),"review",len(todo),
          "with previously correct answers",sum(x["previous_pass"] for x in result))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for arg in ("directory","responses","sheets"):p.add_argument(arg,type=Path)
    p.add_argument("--manual",type=Path)
    p.add_argument("--reference-run",type=Path,action="append",default=[])
    a=p.parse_args();analyse(a.directory,a.responses,a.sheets,a.manual,a.reference_run)

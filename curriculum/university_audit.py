"""Compute handbook credit checks from the student's sheet and the selected department's graph rows."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import re

from .query_trace import run
from .transcript import PASS,FAIL,REVIEW,audit_decisions,coursework_verdict,read_rows,earned
from .university_graph import DEPARTMENTS,course_title,norm
from .university_query import track_values, TRACK_FIELDS


def audit(knowledge,raw,department,*,year,track,admission,mode,complete,english_exempt=False,international=False):
    university=knowledge.university
    parent,_=university.session_profiles.get(department,(department,None))
    if parent not in {s["title"] for s in university.scopes if s["kind"] in DEPARTMENTS}:
        raise ValueError("편람에 수록된 학과를 선택해 주세요.")
    if mode not in ("transcript","list"):raise ValueError("엑셀 종류를 선택해 주세요.")
    source=read_rows(raw); recognized=[];excluded=[];issues=[];rules=[]
    profile=f"{year} · {department} · {track} · {admission}"
    result={"profile":profile,"department":department,"source_document":"university-2026","record_complete":complete,
            "status":REVIEW,"rules":rules,"recognized":recognized,"excluded":excluded,"issues":issues,"pages":[]}
    ids=university.by_dept[department]
    track_ids=[k for k in ids if university.units[k]["kind"]=="학점구조" and norm(track)==norm(university.units[k]["track"])]
    if year!=2026 or admission!="일반" or len(track_ids)!=1:
        shared=any(dep==department for dep,_ in university.session_profiles.values())
        reason="주간·야간 중 적용할 과정을 선택해 주세요." if shared and len(track_ids)>1 else "해당 입학 연도·학적·이수유형에 적용할 개인별 기준 확인 필요"
        issues.append({"reason":reason})
        result["pages"]=sorted({university.units[k]["page"] for k in ids if university.units[k]["kind"]=="학점구조"})
        return audit_decisions(result, year, REVIEW)
    with knowledge.session() as session:
        structure=run(session,"MATCH (r:UniversityEvidence {id:$id}) RETURN properties(r) AS r",id=track_ids[0]).single(strict=True)["r"]
        catalog=[r["u"] for r in run(session,"""MATCH (u:UniversityEvidence {kind:'교과목'})
            WHERE u.department=$dept OR u.chapter='교양 교육과정' RETURN properties(u) AS u""",dept=parent)]
        if department!=parent:
            catalog=[r for r in catalog if r["department"]!=parent or university.session_labels.get(r["id"])==department]
    bycode=defaultdict(list);byname=defaultdict(list)
    for r in catalog:
        university.bind_course_columns(r)
        bycode[r["code"]].append(r);byname[course_title(r["name"])].append(r)
    provisional=defaultdict(list)
    for row in source:
        code=str(row.get("code") or "").strip().upper();name=str(row.get("name") or "").strip()
        reference={"row":row["row"],"course":name,"code":code}
        passed=earned(row,mode)
        if passed is False:
            excluded.append({**reference,"outcome":row.get("grade") or row.get("state"),"reason":"이수 제외"});continue
        if passed is None:
            issues.append({**reference,"reason":"이수 상태 확인 필요"});continue
        matches=bycode[code] if code else byname[course_title(name)]
        if name:matches=[r for r in matches if course_title(r["name"])==course_title(name)]
        unique={(r["code"],norm(r["name"]),r.get("credits"),norm(r.get("category",""))):r for r in matches if r.get("credits") is not None}
        official=norm(row.get("category") or "")
        residual=official in ("졸업잔여","졸업잔여학점","졸업잔여인정")
        external=not unique and not bycode.get(code) and not byname.get(course_title(name)) and bool(code) and bool(name) and row.get("official_allocation") and residual
        if len(unique)!=1 and not external:
            issues.append({**reference,"reason":"이 학과의 원래 과목과 공식 인정구분 확인 필요"});continue
        selected=next(iter(unique.values())) if unique else {}
        value=row.get("credits")
        if value in (None,"") and mode=="list":value=selected.get("credits")
        try:
            credit=Decimal(str(value))
            if not credit.is_finite() or not 0<=credit<=30:raise InvalidOperation()
        except (InvalidOperation,ValueError):
            issues.append({**reference,"reason":"취득학점 확인 필요"});continue
        if selected and credit!=Decimal(str(selected["credits"])):
            issues.append({**reference,"reason":"편성학점과 실제 인정학점 차이 확인 필요"});continue
        if selected:
            code=selected["code"];name=selected["name"]
        category=official if row.get("official_allocation") and official else norm(selected.get("category",""))
        provisional[code].append({"row":row["row"],"name":name,"code":code,"credits":float(credit),"category":category,
                                  "official_allocation":bool(row.get("official_allocation")),"page":selected.get("page")})
    for code,group in provisional.items():
        if len(group)>1:issues.append({"code":code,"course":group[0]["name"],"reason":"동일 과목의 최종 인정 행 확인 필요"})
        else:recognized.extend(group)
    sums=Counter()
    for r in recognized:sums[r["category"]]+=r["credits"]
    general=sum(v for k,v in sums.items() if "교양" in k)
    caps=[r for r in knowledge.rules if r["kind"]=="CreditRecognitionCap"]
    if len(caps)!=1:raise ValueError("교양 인정 상한 행 확인 필요")
    cap=caps[0]["arts_credits"] if structure["college"]=="예술대학" else caps[0]["credits"]
    values={"total":sum(sums.values())-max(general-cap,0),"general":min(general,cap),"major":sum(v for k,v in sums.items() if k.startswith("전공") or k=="심화전공"),
            "remaining":sum(v for k,v in sums.items() if k in ("졸업잔여","졸업잔여학점","졸업잔여인정")),
            "major_required":sums["전공필수"],"foundation":sums["기초교양"],"balanced":sums["균형교양"]}
    labels={"total":"졸업 인정 총학점","general":"교양 합계","major":"전공 합계","remaining":"졸업 잔여학점",
            "major_required":"전공필수 학점","foundation":"기초교양","balanced":"균형교양"}
    minima={TRACK_FIELDS[label]:v for label,v in track_values(structure).items() if label in TRACK_FIELDS}
    for key,value in values.items():
        if key not in minima:continue
        required=minima[key];gap=max(required-value,0)
        confirmed=complete and not issues and (key!="remaining" or mode=="transcript" and all(r["official_allocation"] for r in recognized))
        status=PASS if value>=required else FAIL if confirmed else REVIEW
        rules.append({"key":key,"label":labels[key],"earned":value,"required":required,"missing":gap,"status":status,"pages":[structure["page"]]})
    needed={r["code"]:r for r in catalog if r.get("department")==parent and norm(r.get("category",""))=="전공필수"}
    missing=[r["name"] for k,r in needed.items() if k not in {a["code"] for a in recognized}]
    if needed:
        rules.append({"key":"required_courses","label":"전공필수 과목","missing_items":sorted(missing),
                      "status":(FAIL if complete and not issues else REVIEW) if missing else PASS,
                      "pages":sorted({r["page"] for r in needed.values()})})
    # The handbook separately requires degree credits, thesis/approved substitute and certification.
    # Ordinary course rows do not prove those administrative outcomes.
    rules.append({"key":"graduation_certification","label":"졸업논문·대체요건 및 졸업인증","status":REVIEW,
                  "details":"학과별 논문·대체요건과 졸업인증의 공식 심사 결과 확인 필요","pages":[565]})
    if english_exempt or international or track!="단일전공":
        issues.append({"reason":"해당 학생의 면제·학적·타 전공 공식 인정 결과 확인 필요"})
    result["status"]=FAIL if any(r["status"]==FAIL for r in rules) else REVIEW
    result["pages"]=sorted({p for r in rules for p in r["pages"]}|{33})
    return audit_decisions(result, year, coursework_verdict([r for r in rules if r["key"]!="graduation_certification"], result))

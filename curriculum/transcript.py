"""Evaluate earned courses against the selected curriculum and retain the evidence."""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook

from .degree_courses import eligible_names
from .retrieval import norm

PASS, FAIL, REVIEW = "충족", "미충족", "확인 필요"


def audit_decisions(result, year, coursework_status):
    """Course records establish earned credits and subjects. Certification has its own evidence."""
    result["coursework_status"] = coursework_status
    result["graduation_certification"] = {
        "status": REVIEW,
        "evidence": "제출한 이수내역에는 졸업인증의 공식 처리 결과가 없습니다.",
        "document": "university-2026",
        "pages": [565, 569] if year == 2026 else [],
    }
    return result


def decision_facts(result):
    # Tickets from the preceding release can live until their ordinary expiry.
    status = result.get("coursework_status")
    if status is None and result.get("source_document") == "university-2026":
        rules = [r for r in result["rules"] if r["key"] != "graduation_certification"]
        status = coursework_verdict(rules, result)
    certification = result.get("graduation_certification") or {"status": REVIEW}
    facts = {"학점·과목 이수요건": status or result["status"], "졸업인증": certification["status"],
             "인증자료": "제출한 엑셀에는 과목의 성적·이수내역만 있음"}
    if facts["학점·과목 이수요건"] == REVIEW and not result.get("rules"):
        reasons=list(dict.fromkeys(i["reason"] for i in result.get("issues",()) if i.get("reason")))
        if reasons:
            facts["이수요건 확인이 필요한 이유"]=reasons
            if result.get("profile"):facts["적용할 교육과정과 학적"]=result["profile"]
    return facts


def coursework_verdict(rules, result):
    if any(r["status"] == FAIL for r in rules):
        return FAIL
    if not rules or result["issues"] or not result.get("record_complete", True):
        return REVIEW
    return PASS if all(r["status"] == PASS for r in rules) else REVIEW


ALIASES = {
    "code": ["학수번호","학수코드","과목코드","교과목코드","교과목번호","과목번호"],
    "name": ["교과목명","과목명","이수과목","교과목","이수과목명"],
    "credits": ["취득학점","인정학점","학점수","학점"],
    "grade": ["성적등급","평가등급","성적","등급","학점등급"],
    "state": ["이수결과","이수상태","인정여부","이수여부"],
    "category": ["공식인정구분","이수구분","교과구분","영역"],
}
PASSED = {"p","pass","s","이수","인정","취득","y","yes","합격"}
DISCARDED = {"f","np","n","u","fail","w","미이수","철회","탈락","취소","취득취소","불합격","미인정","재수강삭제","수강중","수강예정"}


def header_label(value):
    if not isinstance(value, str):
        return ""
    # A bilingual export may put the English translation in brackets or on a second line.
    label = re.sub(r"(?i)(?:\s*[（(][a-z][a-z ./_-]*[)）]|\s*\n\s*[a-z][a-z ./_-]*)\s*$", "", value.strip())
    return norm(label)


def header_map(row):
    positions = {}
    for index, value in enumerate(row):
        label = header_label(value)
        if label:
            positions.setdefault(label, index)
    result = {}
    for field, aliases in ALIASES.items():
        for label in aliases:
            if label in positions:
                result[field] = positions[label]
                break
    return result


def read_rows(raw):
    if len(raw)>12*1024**2: raise ValueError("12MB 이하의 xlsx를 올려주세요.")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if sum(e.file_size for e in archive.infolist())>64*1024**2:
                raise ValueError("시트 데이터가 너무 큽니다.")
        book=load_workbook(BytesIO(raw),data_only=True,read_only=True,keep_links=False)
    except (BadZipFile,KeyError,OSError) as exc:
        raise ValueError("읽을 수 있는 xlsx 파일이 필요합니다.") from exc
    rows=[]; found=False
    try:
        for sheet in book.worksheets:
            columns={}
            official_column=False
            for line,values in enumerate(sheet.iter_rows(values_only=True),1):
                if line>2500 or len(values)>180: raise ValueError("시트 범위가 너무 큽니다.")
                if not columns and line > 35:
                    break
                candidate = header_map(values)
                if ("name" in candidate or "code" in candidate) and (
                    not columns or len(candidate) > 1 or sum(v not in (None, "") for v in values) == 1
                ):
                    columns = candidate
                    found = True
                    official_column = "category" in columns and header_label(values[columns["category"]]) == "공식인정구분"
                    continue
                if not columns:
                    continue
                fields={k:values[i] if i<len(values) else None for k,i in columns.items()}
                if not any(fields.values()):continue
                labels = {norm(fields.get("code")), norm(fields.get("name"))}
                if labels & {"합계", "소계", "총계", "학기소계", "학기합계", "학년소계", "학년합계", "전체합계"}:
                    continue
                if not fields.get("name") and not fields.get("code"): continue
                rows.append({"row":f"{sheet.title}!{line}","official_allocation":official_column and bool(fields.get("category")),**fields})
        if not found or not rows: raise ValueError("학수번호 또는 과목명이 있는 이수내역 표를 확인해 주세요.")
        return rows
    finally:book.close()


def result_number(d):
    return int(d) if d==d.to_integral_value() else float(d)


def earned(row, mode):
    values=[str(row.get(k) or "").strip().casefold() for k in ("state","grade")]
    if any(v in DISCARDED for v in values):return False
    for v in values:
        if not v:continue
        if v in PASSED or re.fullmatch(r"[abcd](?:[+0-])?",v):continue
        return None
    if any(values) or mode=="list": return True
    return None


def audit(knowledge, raw, *, year, track, admission, mode, complete, english_exempt=False, international=False):
    rows=read_rows(raw)
    if mode not in ("list","transcript"):raise ValueError("엑셀 종류를 선택해 주세요.")
    editions={r["source_document_id"] for r in knowledge.rules
              if r["kind"]=="Curriculum" and r["curriculum_year"]==year}
    plan=next((r for r in knowledge.rules if r["kind"]=="CurriculumTrack" and
               r["degree_track"]==track and r["source_document_id"] in editions),None)
    if plan is None or admission!="일반":
        relevant=sorted({p["excerpt_page"] for p in knowledge.rules if p["kind"]=="TransitionProvision" and p["curriculum_year_from"]<=year<=p["curriculum_year_to"]})
        return audit_decisions({"status":REVIEW,"profile":f"{year} · {track} · {admission}","rules":[],
                "issues":[{"reason":"이 프로필의 전체 개인 요건을 확인할 교육과정·학적 정보가 더 필요합니다."}],
                "recognized":[],"excluded":[],"pages":sorted(set([1,16]+relevant)),
                "_issue_facts":{"":{"확인항목":["해당 학적의 개인 요건","적용 교육과정"]}}}, year, REVIEW)
    by_code,by_name=defaultdict(list),defaultdict(list)
    for c in knowledge.courses:
        by_code[c["course_code"]].append(c);by_name[norm(c["course_name"])].append(c)
    pending=[];excluded=[];possible=defaultdict(list);issue_facts={}
    for row in rows:
        rowref=row["row"];code=str(row.get("code") or "").strip().upper();name=str(row.get("name") or "").strip()
        def issue(why, fields):
            pending.append({"row":rowref,"code":code,"course":name or code,"reason":why})
            issue_facts[rowref]=fields
        state=earned(row,mode)
        if state is False:
            recorded=next((str(row[k]).strip() for k in ("state","grade") if str(row.get(k) or "").strip().casefold() in DISCARDED),"")
            excluded.append({"row":rowref,"code":code,"course":name or code,"outcome":recorded,"reason":"미이수 또는 학점 인정 제외"});continue
        if state is None:
            issue("이수·취득 확정 여부를 확인해 주세요.",{"확인항목":["이수 확정 상태","성적"]})
            continue
        matches=by_code.get(code,[]) if code else by_name.get(norm(name),[])
        if code and name:
            matches=[c for c in matches if norm(c["course_name"])==norm(name)]
        external=(not matches and mode=="transcript" and norm(row.get("category")) in {"졸업잔여","졸업잔여학점","졸업잔여인정"}
                  and code and code not in by_code and norm(name) not in by_name)
        if len(matches)!=1 and not external:
            reason="과목코드·과목명으로 한 원문 행을 식별할 수 없습니다."
            fields={"확인항목":["과목코드","원래 과목명"]}
            if len(matches)>1:
                fields["코드의후보과목"]=[c["course_name"] for c in matches]
                choices=", ".join(c["course_name"] for c in matches)
                reason+=f" 같은 코드에 여러 과목({choices})이 있으므로 성적표 원래 과목명을 확인해 주세요."
            elif mode=="transcript" and code and code not in by_code and norm(name) not in by_name:
                reason+=" 외부 이수과목이면 학교의 공식 인정구분과 졸업 잔여학점 인정 여부를 확인해 주세요."
                fields["외부이수시확인항목"]=["학교의 공식 인정구분","졸업 잔여학점 배정"]
            issue(reason,fields);continue
        c=None if external else matches[0]
        value=row.get("credits")
        if value in (None,"") and mode=="list" and c: value=c["credits"]
        try:
            credit=Decimal(str(value))
            if not credit.is_finite() or credit<0 or credit>30:raise InvalidOperation
        except (InvalidOperation,ValueError):
            issue("취득·인정 학점을 확인해 주세요.",{"확인항목":["취득·인정 학점"]});continue
        if c and credit!=c["credits"]:
            issue("성적표 학점과 교육과정 편성학점이 달라 인정값 확인이 필요합니다.",
                  {"확인항목":["최종 인정학점"],"성적표학점":result_number(credit),"편성학점":c["credits"]});continue
        entry={"row":rowref,"code":c["course_code"] if c else code,"name":c["course_name"] if c else name,
               "credits":result_number(credit),"category":c["category"] if c else "졸업잔여","area":c.get("area","") if c else "",
               "page":c["excerpt_page"] if c else None}
        possible[c["id"] if c else "external:"+code].append(entry)
    recognized=[]
    for alternatives in possible.values():
        if len(alternatives)>1:
            repeated=", ".join(a["row"] for a in alternatives)
            pending.append({"row":repeated,"code":alternatives[0]["code"],"course":alternatives[0]["name"],
                            "reason":"동일 과목의 복수 이수 기록에서 최종 인정 행을 확인해 주세요."})
            issue_facts[repeated]={"같은과목의기록수":len(alternatives),"중복행위치":[a["row"] for a in alternatives],
                                   "두행동시산입":False,"확인항목":["최종 인정 행"]}
        else:recognized.append(alternatives[0])
    allocation=(mode=="transcript" and complete and not pending and
                all(r["official_allocation"] for r in rows if earned(r,mode) is not False))
    context=dict(year=year,track=track,admission=admission,mode=mode,complete=complete,
                 english_exempt=english_exempt,international=international,complete_allocation=allocation)
    result=evaluate_ledger(knowledge,plan,recognized,pending,excluded,context)
    result["_issue_facts"]=issue_facts
    if mode=="transcript":
        result["_submitted_grades"]={r["row"]:str(r["grade"]).strip().upper() for r in rows if r.get("grade")}
    return result


def rule_values(rule, ledger):
    row={k:v for k,v in rule.items() if k!="details"}
    if "판정근거" in row:return row
    key=rule["key"]
    facts=ledger.get("_rule_facts",{}).get(key)
    if facts is None and rule.get("details"):
        # Tickets issued by an earlier release have only the displayed workbook fields.
        details=rule["details"]
        if key=="general":
            amounts=re.findall(r"(\d+(?:\.\d+)?)학점",details)
            if len(amounts)==2:facts=dict(원래이수교양학점=float(amounts[0]),졸업인정상한=float(amounts[1]))
        elif key=="remaining":
            facts={"인정대상":"성적표의 공식 졸업잔여 배정 학점","공식배정확인필요":"확인해야" in details}
        elif key=="other_program":facts={"필요자료":"다른 전공·과정의 교육과정"}
    if facts:row["판정근거"]=facts
    return row


def older_issue_values(reason):
    if "복수 이수" in reason:return {"두행동시산입":False,"확인항목":["중복 기록 중 최종 인정 행"]}
    if "여러 과목" in reason:
        titles=re.search(r"여러 과목\((.+)\)이 있으므로",reason)
        return {"확인항목":["원래 과목명"],"코드의후보과목":titles[1].split(", ") if titles else []}
    if "외부 이수" in reason:return {"확인항목":["원래 과목명","외부과목 공식 인정구분","졸업 잔여학점 배정"]}
    if "편성학점" in reason:return {"확인항목":["최종 인정학점","성적표와 편성학점 대조"]}
    if "취득·인정" in reason:return {"확인항목":["취득·인정 학점"]}
    if "이수·취득" in reason:return {"확인항목":["이수 확정 상태","성적"]}
    if "프로필" in reason:return {"확인항목":["해당 학적의 개인 요건","적용 교육과정"]}
    return {"확인항목":["과목코드","원래 과목명"]}


def ledger_values(value, ledger):
    if isinstance(value,list):return [ledger_values(row,ledger) for row in value]
    if not isinstance(value,dict):return value
    if "key" in value and "status" in value:
        return rule_values(value,ledger)
    clean={k:ledger_values(v,ledger) for k,v in value.items() if k not in ("row","reason","details")}
    if value.get("row"):clean["성적표행"]=value["row"]
    if value.get("reason"):
        if value.get("outcome"):clean["판정사유"]="미이수·인정 제외 상태"
        else:
            facts=ledger.get("_issue_facts",{}).get(value.get("row",""))
            clean["미확정근거"]=facts if facts is not None else older_issue_values(value["reason"])
    return clean


def foundation_choices(knowledge, area, rules, *, department, international, enrolled=()):
    courses=[c["course_name"] for c in knowledge.courses
             if c.get("category")=="기초교양" and norm(c.get("area",""))==norm(area)]
    names=list(dict.fromkeys([*courses,*(r["name"] for r in enrolled)]))
    university=getattr(knowledge,"university",None)
    # The 19-page transcript service accepts only computer-engineering records.
    field="공학" if department=="컴퓨터공학과" else ""
    if university:
        college=next((university.units[k].get("college") for k in university.by_dept.get(department,())
                      if university.units[k].get("college")),"")
        field=university.college_fields.get(college,(field,None))[0]
    methods=[r["method"] for r in rules if r.get("method") and norm(r["area"])==norm(area)]
    available,conditional=eligible_names(names,methods,field)
    if international:available.extend(n for n,group in conditional.items() if group=="외국인 유학생")
    return available


def evaluate_ledger(knowledge, plan, recognized, pending, excluded, context):
    """Apply the same source-backed rules to an observed or proposed set of accepted rows."""
    year,track,admission=context["year"],context["track"],context["admission"]
    mode,complete=context["mode"],context["complete"]
    english_exempt,international=context["english_exempt"],context["international"]
    credits=Counter();area_counts=Counter()
    for entry in recognized:
        credits[entry["category"]]+=Decimal(str(entry["credits"]))
        area_counts[norm(entry["area"])]+=1
    unresolved=bool(pending) or not complete
    rules=[]
    def minimum(key,label,have,need,pages,details=""):
        status=PASS if have>=need else REVIEW if unresolved else FAIL
        rules.append({"key":key,"label":label,"status":status,"earned":float(have),"required":float(need),
                      "missing":max(0,float(need-have)),"pages":pages,"details":details})
    def checklist(key,label,missing,pages):
        rules.append({"key":key,"label":label,"status":(REVIEW if unresolved else FAIL) if missing else PASS,
                      "missing_items":missing,"pages":pages})
    catalogued={e["code"] for e in recognized if e["page"]}
    required=[c for c in knowledge.courses if c["category"]=="전공필수"]
    checklist("required_courses","전공필수 과목", [c["course_name"] for c in required if c["course_code"] not in catalogued],[17,18])
    foundation=[p for p in knowledge.rules if p["kind"]=="Requirement" and p.get("category")=="기초교양"]
    missing=[]
    for area in dict.fromkeys(p["area"] for p in foundation):
        enrolled=[e for e in recognized if norm(e["area"])==norm(area)]
        if area=="글로벌의사소통" and english_exempt:continue
        allowed=foundation_choices(knowledge,area,foundation,department=plan["department"],international=international,enrolled=enrolled)
        if not any(e["name"] in allowed for e in enrolled):missing.append(area)
    checklist("foundation_areas","기초교양 필수 영역",missing,[1,2])
    balanced=next(p for p in knowledge.rules if p["kind"]=="RequirementCreditGroup" and p["credit_role"]=="required" and "균형교양" in p["categories"])
    checklist("balanced_areas","균형교양 영역별 1과목", [a for a in balanced["areas"] if not area_counts[norm(a)]],[1])
    english_credits=next(p["credits"] for p in foundation if p["area"]=="글로벌의사소통")
    minimum("foundation","기초교양 이수학점",credits["기초교양"],plan["foundation_credits"]-(english_credits if english_exempt else 0),[1,16])
    minimum("balanced","균형교양 이수학점",credits["균형교양"],plan["balanced_credits"],[1,16])
    cap=next(p["credits"] for p in knowledge.rules if p["kind"]=="CreditRecognitionCap")
    general=sum(credits[category] for category in ("기초교양","균형교양","확대교양"))
    admitted=min(general,cap)
    rule_facts={"general":{"원래이수교양학점":result_number(Decimal(general)),"졸업인정상한":cap},
                "remaining":{"인정대상":"성적표의 공식 졸업잔여 배정 학점"}}
    minimum("general","교양 인정학점",admitted,plan["general_total_credits"],[1,16],f"이수 {general}학점, 졸업 인정 상한 {cap}학점")
    minimum("major_required","전공필수 학점",credits["전공필수"],plan["major_required_credits"],[16])
    electives=plan["major_elective_credits"]+(plan.get("major_advanced_credits") or 0)
    minimum("major_elective","전공선택·심화전공 학점",credits["전공선택"],electives,[16])
    major=credits["전공필수"]+credits["전공선택"]
    minimum("major","전공 합계",major,plan["major_total_credits"],[16])
    # The PDF states a residual quota but does not specify every assignment rule.
    # Only an explicit residual-credit designation on an earned transcript can confirm it.
    remaining=credits["졸업잔여"]
    minimum("remaining","졸업 잔여학점",remaining,plan["graduation_remaining_credits"],[16],"성적표에서 졸업잔여로 인정된 학점")
    total=admitted+major+remaining
    complete_allocation=context["complete_allocation"]
    if not complete_allocation and remaining<plan["graduation_remaining_credits"] and (mode=="list" or general>plan["general_total_credits"] or major>plan["major_total_credits"]):
        rules[-1]["status"]=REVIEW
        rules[-1]["details"]="졸업 잔여학점으로 배정되는 학점을 성적표에서 확인해야 합니다."
        rule_facts["remaining"]["공식배정확인필요"]=True
    minimum("total","졸업 인정 총학점",total,plan["graduation_total_credits"],[1,16])
    if track!="단일전공":
        rule_facts["other_program"]={"필요자료":"다른 전공·과정의 교육과정"}
        rules.append({"key":"other_program","label":"다른 전공·과정 자체 요건","status":REVIEW,"pages":[16],"details":"해당 전공의 교육과정이 추가로 필요합니다."})
    states=[r["status"] for r in rules]
    overall=FAIL if FAIL in states else REVIEW if REVIEW in states or unresolved else PASS
    return audit_decisions({"status":overall,"profile":f"{year} · {track} · {admission}","rules":rules,"issues":pending,
            "recognized":recognized,"excluded":excluded,"pages":sorted({p for r in rules for p in r["pages"]}),
            "record_complete":complete,"scope":"제공된 PDF의 이수요건","english_exemption":english_exempt,
            "_ledger_context":context,"_rule_facts":rule_facts}, year, overall)

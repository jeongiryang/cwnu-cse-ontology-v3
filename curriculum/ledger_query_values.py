"""Project questions about a submitted file onto its confirmed rows and degree rules."""
import re

from .distilled import canonical
from .transcript import rule_values


GRADE=re.compile(r"(?<![A-Za-z0-9])([ABCDF][+0-]?|NP|PASS|P)(?=\s*(?:로|등급|성적|받은))", re.I)
CREDIT_FILTER=re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*학점\s*(?:으로\s*(?:편성|개설)된|짜리|인)\s*(?:교과목|과목|수업)")
FILE_SCOPE=re.compile(r"파일|성적표|내역|[제내]표|이수(?:과목)?목록|제목록|제출|올린|두줄|다른행|배정란|이자료|다른성적")
CONFIRMED_SUM=re.compile(r"다른성적.{0,12}총합|(?:확실한|확정된|확인된)다른.{0,25}(?:합|계산)|다른행만.{0,12}합계")
FILE_EARNED=re.compile(r"(?:파일|성적표|이수내역|제출목록|제출자료)(?:에서|로|상)(?:현재|지금|전체|모두)?"
                       r"(?:확인(?:되는|된|할수있는)|인정(?:되는|된|받은)|취득한)(?:전체|총|인정|취득)?학점")
RAW_GENERAL=re.compile(r"(?:실제|원래|실이수|상한(?:을)?(?:적용(?:하기)?)?전).{0,8}교양"
                       r"|교양.{0,8}(?:실제(?:이수|취득|합계)|상한(?:을)?(?:적용(?:하기)?)?전)"
                       r"|(?:이수한교양|취득한교양|교양(?:이수|취득)학점).{0,16}(?:졸업|인정)")
ROW_NUMBERS={word:i for i,word in enumerate(("한","두","세","네","다섯","여섯","일곱","여덟","아홉","열"),1)}
ROW_SUM=re.compile(r"(?P<n>\d+|"+'|'.join(ROW_NUMBERS)+r")(?:줄|행)(?:의|에서)?(?:확인|인정|취득)?(?:한|된)?학점(?:의)?(?:합계|합산|총합|합)")
EARNED_AT=re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*학점\s*(?:으로|을|를)\s*(?:이수|인정|취득)(?:했|한|된|받은)\s*(?:교과목|과목|수업)")


def grade_subtotal(grade, rows, submitted_grades):
    """A legacy ticket without grades cannot substantiate a grade-specific subtotal."""
    if any(not submitted_grades.get(row.get("row")) for row in rows):
        return {"요청 등급":grade, "확인할 자료":"성적등급이 표시된 이수내역"}, []
    values={"P","PASS"} if grade in ("P","PASS") else {grade}
    group=[row for row in rows if submitted_grades[row["row"]] in values]
    return {"등급":grade, "인정 과목":[row["name"] for row in group],
            "등급 소계":sum(row["credits"] for row in group)}, group


def submission_measures(knowledge,question,ledger):
    q=canonical(question)
    rules={r["key"]:r for r in (ledger or {}).get("rules",[])}
    data={}
    source=[]
    pages=set()
    if not rules or not FILE_SCOPE.search(q):
        return data,[],[]
    rows=ledger.get("recognized",[])
    def include_rule(key):
        rule=rules.get(key,{})
        pages.update(rule.get("pages",[]))
        return rule
    if "general" in rules and RAW_GENERAL.search(q):
        general=include_rule("general")
        original=rule_values(general,ledger).get("판정근거",{}).get("원래이수교양학점")
        if original is not None:
            amounts={"상한 적용 전 실제 교양 이수학점":original}
            if general.get("earned") is not None and re.search("졸업|인정|상한",q):
                amounts["졸업에 인정되는 교양학점"]=general["earned"]
            data["성적표의 실제 교양 이수와 졸업 인정"]=amounts
    file_sum=FILE_EARNED.search(q)
    row_sum=ROW_SUM.search(q)
    all_rows=False
    if row_sum and not ledger.get("issues"):
        count=row_sum["n"]
        count=int(count) if count.isdigit() else ROW_NUMBERS[count]
        all_rows=count==len(rows)+len(ledger.get("excluded",[]))
    if "total" in rules and (file_sum or all_rows or CONFIRMED_SUM.search(q)):
        total=include_rule("total")
        data["파일 전체 졸업 인정 총학점"]={k:total[k] for k in ("earned","required","missing") if k in total}
        if file_sum:
            excluded={r["course"]:{"파일의 이수 상태":r["outcome"],"인정학점":0}
                      for r in ledger.get("excluded",[]) if r.get("course") and r.get("outcome") and canonical(r["course"]) in q}
            if excluded:data["함께 물은 제외 과목의 처리"]=excluded
            if not ledger.get("record_complete",True) and re.search("전체이수|졸업|확정|충족",q):
                from .transcript import decision_facts
                data["제출 범위와 전체 이수 판정"]={"자료 범위":"부분 이수내역",**decision_facts(ledger)}
        if ledger.get("issues") and "earned" in total and re.search("다른(?:행|과목)",q):
            data["미확정 행을 제외한 인정학점 합계"]=total["earned"]
    if award:=EARNED_AT.search(question):
        credits=float(award[1])
        group=[row for row in rows if row["credits"]==credits]
        data["파일에서 해당 학점으로 이수 인정된 과목"]={"인정학점":credits,"인정 과목":[r["name"] for r in group]}
        pages.update(r["page"] for r in group if r.get("page"))
    if re.search("전공(?:의)?(?:소계|합계|인정분)",q) and re.search("교양(?:의)?(?:소계|합계|인정분)",q):
        totals={}
        for key in ("major","general"):
            rule=include_rule(key)
            if "earned" in rule:totals[rule["label"]]=rule["earned"]
        if totals:
            data["파일 전체의 이수구분별 인정학점"]=totals
    if grade_match:=GRADE.search(question):
        if re.search("합계|학점만의합|소계|합산|학점합",q):
            grade=grade_match[1].upper()
            value,group=grade_subtotal(grade, rows, ledger.get("_submitted_grades",{}))
            data["성적등급별 인정학점"]=value
            pages.update(r["page"] for r in group if r.get("page"))
            excluded={r["course"]:0 for r in ledger.get("excluded",[]) if r.get("course") and canonical(r["course"]) in q}
            if excluded:data["질문한 제외 행의 인정학점"]=excluded
    if target:=CREDIT_FILTER.search(question):
        credits=float(target[1])
        codes={(r["code"],r["name"]) for r in rows}
        courses=[c for c in knowledge.courses if c["credits"]==credits and (c["course_code"],c["course_name"]) in codes]
        data["파일에서 해당 편성학점으로 인정된 과목"]={"편성학점":credits,"과목명":[c["course_name"] for c in courses]}
        source.extend(courses)
    if "균형교양" in q and re.search("영역수|몇개영역|안보이는.{0,5}영역|빠진영역",q) and "balanced_areas" in rules:
        area_rule=include_rule("balanced_areas")
        missing=area_rule["missing_items"]
        eligible=[r for r in rows if r["category"]=="균형교양" and r.get("area")]
        areas=list(dict.fromkeys(r["area"] for r in eligible))
        summary={"확인된 영역":areas,"서로 다른 영역 수":len(areas),"파일에서 확인되지 않은 영역":missing}
        if re.search("요건|판정|충족|영향|충분",q) and area_rule.get("status"):
            summary["영역별 이수요건 판정"]=area_rule["status"]
            credits=include_rule("balanced")
            if credits:
                summary["균형교양 학점 요건"]={k:credits[k] for k in ("earned","required","status") if k in credits}
            summary["제출한 이수내역의 범위"]="전체" if ledger.get("record_complete",True) else "부분"
        named=[r for r in eligible if r.get("name") and canonical(r["name"]) in q]
        if named:
            summary["질문에 나온 이수 과목의 영역"]={r["name"]:r["area"] for r in named}
            matched={(r["code"],r["name"]) for r in named if r.get("code")}
            source.extend(c for c in knowledge.courses if (c["course_code"],c["course_name"]) in matched)
        data["파일에서 확인되는 균형교양 영역"]=summary
        pages.update(r["page"] for r in eligible if r.get("page"))
    return data,source,sorted(pages)

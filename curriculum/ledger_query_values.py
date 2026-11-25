"""Project questions about a submitted file onto its confirmed rows and degree rules."""
import re

from .distilled import canonical


GRADE=re.compile(r"(?<![A-Za-z0-9])([ABCDF][+0-]?|NP|PASS|P)(?=\s*(?:로|등급|성적|받은))", re.I)
CREDIT_FILTER=re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*학점\s*(?:으로\s*(?:편성|개설)된|짜리|인)\s*(?:교과목|과목|수업)")
FILE_SCOPE=re.compile(r"파일|성적표|내역|[제내]표|이수(?:과목)?목록|제목록|제출|올린|두줄|다른행|배정란|이자료|다른성적")
CONFIRMED_SUM=re.compile(r"다른성적.{0,12}총합|(?:확실한|확정된|확인된)다른.{0,25}(?:합|계산)|다른행만.{0,12}합계")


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
    if "total" in rules and CONFIRMED_SUM.search(q):
        total=include_rule("total")
        data["파일 전체 졸업 인정 총학점"]={k:total[k] for k in ("earned","required","missing") if k in total}
        if ledger.get("issues") and "earned" in total and re.search("다른(?:행|과목)",q):
            data["미확정 행을 제외한 인정학점 합계"]=total["earned"]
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
        missing=include_rule("balanced_areas")["missing_items"]
        eligible=[r for r in rows if r["category"]=="균형교양" and r.get("area")]
        areas=list(dict.fromkeys(r["area"] for r in eligible))
        summary={"확인된 영역":areas,"서로 다른 영역 수":len(areas),"파일에서 확인되지 않은 영역":missing}
        named=[r for r in eligible if r.get("name") and canonical(r["name"]) in q]
        if named:
            summary["질문에 나온 이수 과목의 영역"]={r["name"]:r["area"] for r in named}
            matched={(r["code"],r["name"]) for r in named if r.get("code")}
            source.extend(c for c in knowledge.courses if (c["course_code"],c["course_name"]) in matched)
        data["파일에서 확인되는 균형교양 영역"]=summary
        pages.update(r["page"] for r in eligible if r.get("page"))
    return data,source,sorted(pages)

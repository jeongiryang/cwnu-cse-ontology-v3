"""Resolve student aliases without changing the headings or cohort scope of the PDF."""
import re

from .distilled import Answer, canonical, course_rows


def department_courses(knowledge,question):
    q=canonical(question)
    term=r"(?:학과|학부)(?:가|에서|의)?(?:지정|권장)(?:하는|한|된)?(?:교과목|과목|수업)?"
    topic=getattr(knowledge,'query_topics',{}).get('department-courses',{})
    if not (any(alias in q for alias in topic.get('aliases',[])) or re.search(term,q)):return None
    if re.search("대체|선수|재수강|세부능력|인정학점상한",q):return None
    links=topic.get('links',{})
    recs=[knowledge.rule_by_id[k] for k in links.get('CURRENT_RECOMMENDATION',[])]
    clauses=[knowledge.rule_by_id[k] for k in links.get('HISTORICAL_RELEASE',[])]
    if not recs or not clauses:return None
    years=[int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)",q)]
    years += [2000+int(y) for y in re.findall(r"(?<!\d)(\d{2})학번",q)]
    document=recs[0]["source_document_id"]
    current_year=next(r["curriculum_year"] for r in knowledge.rules
                      if r["kind"]=="Curriculum" and r["source_document_id"]==document)
    asks_old=any(y<current_year for y in years) or bool(re.search("경과|소급|해제|예전학번",q))
    if asks_old:
        matches=[r for r in clauses if not years or any(r['curriculum_year_from']<=y<=r['curriculum_year_to'] for y in years)]
        if current_year not in years:
            return Answer({"조회학년도":years,"지정의무해제해당":bool(matches)}, matches or clauses,
                          ["curriculum_year_from","curriculum_year_to","text"], route="department_courses")
    named=course_rows(knowledge,question)
    allowed={r['course_code'] for r in recs}
    included=[r for r in recs if any(c['course_code']==r['course_code'] for c in named)]
    missing=[r for r in named if r['course_code'] not in allowed]
    if missing and not included:
        return Answer({"권장목록미포함":[r["course_name"] for r in missing]}, missing+recs,
                      ["course_code","credits","category","modality"],route="department_courses")
    rows=included or recs
    fields=["course_name","course_code","modality"]
    criteria=[("영역","area_literal"),("학점|몇점","credits"),("학년|학기|시기|언제","suggested_year_term"),
              ("시수|수업시간","hours")]
    fields.extend(field for pattern,field in criteria if re.search(pattern,q))
    if "hours" in fields and any(r["id"] not in knowledge.recommendation_hours for r in rows):return None
    facts={"권장과목수":len(rows),"동일목록별칭":["학과지정교과목","학과권장교과목"],
           "개별필수지정":{r["course_name"]:r["required"] for r in rows}}
    if missing:facts["권장목록미포함"]=[r["course_name"] for r in missing]
    if "area_literal" in fields:
        facts["서로다른영역수"]=len({r["area_literal"] for r in rows})
    if "suggested_year_term" in fields:
        facts["권장이수시기"]={r["course_name"]:dict(zip(("학년","학기"),map(int,r["suggested_year_term"].split("-")))) for r in rows}
    return Answer(facts, rows+(clauses if asks_old else []), fields, route="department_courses")

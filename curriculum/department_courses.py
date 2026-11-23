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
    asks_old=any(y<2026 for y in years) or bool(re.search("경과|소급|해제|예전학번",q))
    if asks_old:
        matches=[r for r in clauses if not years or any(r['curriculum_year_from']<=y<=r['curriculum_year_to'] for y in years)]
        limits=' / '.join(f"{r['curriculum_year_from']}~{r['curriculum_year_to']}학년도 적용 교육과정" for r in clauses)
        body=(f"{limits}에서는 학과지정 교과목의 이수 의무가 해제됐습니다." if matches else
              f"발췌본에서 이수 해제를 명시한 범위는 {limits}입니다. 질문한 학번의 적용 교육과정을 확인해야 합니다.")
        if 2026 not in years:return Answer(dict(조회학년도=years,지정의무해제해당=bool(matches)),matches or clauses,['curriculum_year_from','curriculum_year_to','text'],route='department_courses')
    else:body=""
    named=course_rows(knowledge,question)
    allowed={r['course_code'] for r in recs}
    included=[r for r in recs if any(c['course_code']==r['course_code'] for c in named)]
    missing=[r for r in named if r['course_code'] not in allowed]
    if missing:
        desc=" ".join(f"{r['course_name']}({r['course_code']})은 {r['credits']}학점 {r['category']}이며 학과 권장 목록에 없습니다." for r in missing)
        if not included:return Answer(dict(권장목록미포함=[r['course_name'] for r in missing]),missing+recs,['course_code','credits','category','modality'],route='department_courses')
        body+=" "+desc
    rows=included or recs
    cols=['course_name','course_code','modality']
    details=[]
    for r in rows:
        parts=[]
        if "영역" in q:
            parts.append(r["area_literal"]);cols.append("area_literal")
        if re.search("학점|몇점",q):parts.append(f"{r['credits']}학점");cols.append('credits')
        if re.search("학년|학기|시기|언제",q):
            year,term=r['suggested_year_term'].split('-')
            parts.append(f"{year}학년 {term}학기 권장");cols.append('suggested_year_term')
        if re.search("시수|수업시간",q):
            hours=knowledge.recommendation_hours.get(r["id"])
            if hours is None:return None
            parts.append(f"{hours}시수");cols.append('hours')
        details.append(f"{r['course_name']}({r['course_code']})"+(" "+", ".join(parts) if parts else ""))
    if "영역" in q and len(rows)>1 and re.search("같|다른|중복|몇",q):
        count=len({r["area_literal"] for r in rows})
        body+=f" 제시한 권장 과목이 채우는 영역은 {count}개입니다."
    if re.search("몇개|몇과목|몇가지",q):body+=f" 학과 권장 과목은 {len(rows)}개입니다."
    if re.search("다른가|같은|동일|차이",q) and "지정" in q and "권장" in q:body+=" 두 표현은 같은 과목 목록을 가리킵니다."
    body+=" 2026 학과 권장 교과목은 "+", ".join(details)+"입니다."
    if re.search("필수|의무|전부이수|졸업|반드시|꼭(?:들|이수)|이수해야",q):
        body+=(" 학과에서 권장하며 졸업을 위한 개별 필수 과목은 아닙니다." if len(rows)==1 else " 권장 사항이므로 세 과목을 모두 들어야 하는 개별 졸업 요건은 아닙니다.")
    return Answer(dict(권장과목수=len(rows),동일목록별칭=['학과지정교과목','학과권장교과목'],각권장과목이졸업필수=False),rows+(clauses if asks_old else []),list(dict.fromkeys(cols)),route='department_courses')

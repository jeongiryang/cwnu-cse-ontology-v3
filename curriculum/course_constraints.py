"""Resolve combinations of explicitly named course facts before independent columns are shown."""
import re
from .distilled import Answer, canonical


def grounded(text, rows, *fields):
    return Answer(text, rows, list(fields), route="student_planning")


def marked_question(rows, question):
    # Stable markers keep the object of a cancellation, without reading numbers inside course names as limits.
    text=canonical(question)
    tokens={canonical(r[key]):f"후보{chr(97+i)}" for i,r in enumerate(rows) for key in ("course_name","course_code")}
    pattern="|".join(map(re.escape,sorted(tokens,key=len,reverse=True)))
    return re.sub(pattern,lambda m:tokens[m[0]],text)


def select(rows, tests):
    picked=[r["course_name"] for r in rows if all(test(r) for _,_,test in tests)]
    condition=", ".join(label for _,label,_ in tests)
    if not picked:return grounded(f"{condition} 조건을 모두 충족하는 후보가 없습니다.",rows,*(f for f,_,_ in tests))
    return grounded(", ".join(picked)+f"입니다. 적용한 조건은 {condition}입니다.",rows,*(f for f,_,_ in tests))


def course_constraints(rows, question, dimensions=None):
    if not 1<=len(rows)<=8 or len({r["course_code"] for r in rows})!=len(rows):return None
    q=marked_question(rows,question)
    # Independent lookup pairs retain the order in which the student supplied the identifiers.
    if len(rows)>1 and all(r["course_code"].lower() in canonical(question) for r in rows):
        if re.search("과목명|어느강의|무슨과목|어떤수업",q) and not re.search("영문|학점|시수|학기|학년|영역|구분|역량|실습|번호가맞",q):
            return grounded(" / ".join(f"{r['course_code']} — {r['course_name']}" for r in rows)+".",rows,"course_code","course_name")
    if "주전공능력" in q and len(rows)>1 and all(r.get("major_ability_main") for r in rows) and not re.search("로드맵|부전공능력|차이|높은|조건",q):
        return grounded(" / ".join(f"{r['course_name']} — 주 전공능력 {r['major_ability_main']}" for r in rows)+".",rows,"major_ability_main")
    if "학점" in q and "교양" not in q and len(rows)>=2 and re.search("취소|철회|빼",q) and re.search("남|나머지|유지|최종",q) and not re.search("대신|바꿔|교체|더넣|새로넣|차이|줄어|감소",q):
        omitted=set(re.findall(r"후보([a-h])(?:과목|수업)?(?:만|은|는|을|를)?(?:취소|철회|빼|제외)",q))
        if omitted:
            kept=[r for i,r in enumerate(rows) if chr(97+i) not in omitted]
            return grounded(f"취소 후 합계는 {sum(r['credits'] for r in kept)}학점입니다.",rows,"credits","excluded_courses")
    workload=all(r.get("theory_hours") is not None and r.get("practical_hours") is not None for r in rows)
    if workload and re.search("시수|수업시간|실기|실습시간|이론",q):
        hours=sum(r["theory_hours"]+r["practical_hours"] for r in rows)
        credits=sum(r["credits"] for r in rows)
        if len(rows)==1 and "학점" in q and re.search("시수|수업시간|이론과실기",q) and re.search("학점을빼|얼마나더긴|취득학점.{0,4}보다얼마|숫자보다얼마",q):
            diff=hours-credits
            return grounded(f"차이는 {abs(diff)}시수입니다. {credits}학점이며 주당 수업은 {hours}시수입니다.",rows,"credits","theory_hours","practical_hours")
        if len(rows)>=2 and re.search("학점",q) and re.search("합계|합쳐|합친|합치|총량",q) and re.search("주당수업|주당몇|일주일에몇|주당시수",q):
            return grounded(f"합계는 {credits}학점, 주당 수업은 {hours}시수입니다.",rows,"credits","theory_hours","practical_hours")
        budget=re.search(r"(\d{1,3})(?:시수|시간)(?:까지|인데|에서|이내|으로|이고)",q)
        if budget and re.search("실기|실습시간",q) and re.search("남|여유|더잡",q):
            used=sum(r["practical_hours"] for r in rows)
            left=int(budget[1])-used
            body=f"남은 실기 시간은 {left}시수입니다." if left>=0 else f"실기 한도를 {-left}시수 초과합니다. 남은 시간은 0시수입니다."
            return grounded(body+f" 제시한 과목의 실기 합계는 주당 {used}시수입니다.",rows,"practical_hours")
    if len(rows)<2:return None
    if "영역" in q and all(r.get("area") for r in rows) and re.search("영역.{0,14}(?:한번만세|한칸씩체크)|영역이름.{0,6}중복없이|같은영역을합치|중복없이.{0,6}영역",q) and not re.search("대신|빼고|바꾸",q):
        areas=list(dict.fromkeys(r["area"] for r in rows))
        return grounded(f"{', '.join(areas)}, 총 {len(areas)}개 영역입니다.",rows,"area")
    tests=[]
    term=re.findall(r"(?<!\d)([12])학기",q)
    cap=re.search(r"(\d{1,2})학점(?:이하|까지담|이상한|을넘지)|(?:상한|최대)(\d{1,2})학점",q)
    if cap and len(set(term))==1:
        ceiling=int(cap[1] or cap[2]);semester=term[0]
        tests.extend([("credits",f"{ceiling}학점 이하",lambda r:r["credits"]<=ceiling),
                      ("offering_terms",semester+"학기 편성",lambda r:semester in r["offering_terms"])])
    minimum=re.search(r"이론(?:도|은|이)?(?:주)?(?:(\d+)(?:시간|시수)이상|최소(\d+)(?:시간|시수))",q)
    if workload and minimum and re.search("실기(?:가아예없|는못|0|없는|가없)",q):
        n=int(minimum[1] or minimum[2])
        tests.extend([("theory_hours",f"이론 {n}시수 이상",lambda r:r["theory_hours"]>=n),("practical_hours","실기 0시수",lambda r:r["practical_hours"]==0)])
    if ("영역" in q and "역량" in q) or re.search("두칸|모두일치|둘다맞|둘다채",q):
        for field,label in (("area","영역"),("competency","핵심역량")):
            values=dimensions[field] if dimensions else {r.get(field) for r in rows}
            found={v for v in values if v and canonical(v) in q}
            if len(found)==1:
                target=found.pop()
                tests.append((field,target+" "+label,lambda r,k=field,t=target:r.get(k)==t))
    if len(tests)>=2:return select(rows,tests)
    either=re.search("양학기|양쪽모두|1학기든2학기든|봄.{0,16}가을로옮|가을.{0,16}봄으로옮|두학기모두|봄과가을모두",q)
    if either and not re.search("같이들을|공통학기|교집합|같이담",q):
        return select(rows,[("offering_terms","1·2학기 모두 편성",lambda r:{"1","2"}<=set(r["offering_terms"]))])
    return None

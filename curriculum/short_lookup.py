"""Project a narrowly identified academic question onto its graph row and columns."""
import re

from .distilled import canonical, course_rows
from .distilled_rules import LABEL, matches, track_fields
from .retrieval import norm
from .table_lookup import table_answer


YEAR_RANGE = re.compile(r"(?<!\d)((?:19|20)?\d{2})(?:학년도|년)?\s*[~∼～–—-]\s*((?:19|20)?\d{2})(?!\d)")


def curriculum_year(value):
    year = int(value)
    return year+2000 if year<100 else year


def historical_cells(rules, question, q, interval):
    lo, hi = interval
    rows = [r for r in matches(rules, "TransitionClause")
            if r["curriculum_year_from"] <= lo and hi <= r["curriculum_year_to"]]
    if "졸업" in q and "이후" in q:
        date = re.search(r"(?<!\d)(\d{2}|\d{4})\s*년\s*(\d{1,2})\s*월\s*이후", question)
        if date:
            year, month = map(int, date.groups())
            prefix = f"{year + 2000 if year < 100 else year}년 {month}월 이후 졸업"
            row = next((r for r in rows if prefix in r["text"]), None)
            if row:
                return table_answer({}, [row], ["effective_interval", "graduation_date"])
        return None
    if re.search("msc|전문교양", q) and re.search("해제|면제", q) and not re.search("기이수|이미|인정", q):
        row = next((r for r in rows if "MSC(" in r["text"] and "이수 해제" in r["text"]), None)
        if row:
            return table_answer({}, [row], ["effective_interval", "obligation"])
    cols = [label for label in ("교양", "전공필수", "전공선택") if label in q]
    if not cols or re.search("설계|상한|면제|차이|비교|의무|영역|중복", q):
        return None
    for row in rows:
        if "교양 및 전공 이수 학점" not in row["text"]:
            continue
        for start, end, general, required, elective, minimum in re.findall(
                r"(\d{4})\s*~\s*(\d{4})\s+(\d+)\s+(\d+)\s+(\d+)(?:\((\d+)\))?", row["text"]):
            if int(start) <= lo and hi <= int(end):
                values = dict(zip(("교양", "전공필수", "전공선택"), (general, required, elective)))

                if re.search("괄호|최소전공인정", q):
                    if not minimum:
                        return None

                return table_answer(dict(적용시작연도=int(start),적용종료연도=int(end),이수학점={k:values[k] for k in cols},최소전공인정=minimum or None), [row], cols)
    return None


def general_row(rules, q):
    areas = [r for r in matches(rules, "Requirement") if r.get("area")]
    if re.search("균형교양|균형.*영역", q) and "영역" in q:
        if "편입" in q:
            rows = [r for r in matches(rules, "RequirementException") if "편입생은" in r["text"]]
            if rows and not re.search("신입|비교|전공|대학영어", q):
                return table_answer({}, rows, ["transfer_exception"])
        group = next((r for r in matches(rules, "RequirementCreditGroup") if r.get("credit_role")=="required" and r.get("categories")==["균형교양"]), None)
        if group and not re.search("편입|야간|계약|재직|면제|중복|대체|추천|몇학점씩|차이", q):
            names = group["areas"]
            empty = next((area for area in names if re.search(re.escape(norm(area))+r"(?:영역)?(?:이|은|에서)?0(?:개|과목)", q)
                          or ("자연영역0" in q and area.startswith("자연"))), None)

            if empty:
                return table_answer(dict(미이수영역=empty), [group], ["areas", "credits"])
            if re.search("각각|각영역|영역별|영역마다", q) and re.search("과목", q) and not re.search("학점씩|중복|둘|두과목|부족|남은|몇개더|다른", q):
                return table_answer({}, [group], ["areas", "credits"])
    needs_other_columns = re.search("학수번호|코드|시수|학기|학점|영문|선수|대체",q)
    if re.search("인공지능입문|ai입문", q) and re.search("이공계|인문사회계", q) and not needs_other_columns:
        audience = "이공계열" if "이공계" in q else "인문·사회"
        if "이공계" in q and "인문사회" in q:
            return None
        for row in areas:
            choices = re.findall(r"\(([^)]+)\)\s*([가-힣]+)", row["method"])
            for group, title in choices:
                if audience in group:
                    return table_answer(dict(계열=group,지정과목=title), [row], ["area", "method"])
    if "계열통합글쓰기" in q and re.search("누구|대상|외국인반", q):
        row = next((r for r in areas if "계열통합글쓰기(외국인)" in r["method"] and "유학생" in r["method"]), None)
        if row:
            return table_answer({}, [row], ["method"])
    cap = next(iter(matches(rules,"CreditRecognitionCap")), None)
    if cap and re.search("교양|예대",q) and re.search("일반|컴공|컴퓨터공학과",q) and not re.search("면제|영역|전공선택|교양잔여|편입|야간",q):
        if "최소" in q and "상한" in q and not re.search("예대|예술|부족|잔여|최소전공",q):
            tracks = matches(rules,"CurriculumTrack")
            limits = {r["general_total_credits"] for r in tracks}
            if len(limits)==1:
                return table_answer({},tracks[:1]+[cap],["general_total_credits","credits"])
        if re.search("예술대|예대",q) and re.search("인정|상한",q):
            return table_answer({},[cap],["credits","arts_credits"])
        amount = re.search(r"교양(?:을|이|은)?(?:정확히|딱)?(\d{1,3})(?!\d)",q)
        if amount:
            earned = int(amount[1])
            if re.search("몇학점이졸업에인정|다들어가|졸업에몇학점.*인정",q):
                return table_answer(dict(인정학점=min(earned,cap['credits'])), [cap], ["credits","recognized"])
            if re.search("몇점더채|몇학점더채",q):
                tracks = matches(rules,"CurriculumTrack")
                limits = {r["general_total_credits"] for r in tracks}
                if len(limits)==1:
                    limit = limits.pop()
                    return table_answer(dict(부족학점=max(limit-earned,0)),tracks[:1],["general_total_credits","shortfall"])
    if "면제" in q and re.search("학점|대체교양", q):
        # Credit after a waiver and eligibility for the waiver use different source rows.
        eligibility = re.search(r"점수|몇점|컷|커트|공인|시험|토익|토플|텝스|토스|오픽|플렉스|지텔프|toeic|toefl|teps|opic|flex|gtelp|\d{3}점", q)
        other_scope = re.search("편입|야간|재직|성인학습|계약|사범|간호|외국인|예술|상한|인증|전공학점|전공필수|학수번호|잔여|중복|졸업판정|성적표|내파일|제파일|면제(?:안|못|아니)", q)
        if not eligibility and not other_scope:
            for condition in matches(rules, "ExemptionCondition"):
                clause = norm(condition["text"])
                subjects = [r for r in areas if norm(r["area"]) in clause and
                            (norm(r["area"]) in q or any(t in q for t in re.findall(r"[가-힣]{3,}", r["method"])))]
                if len(subjects) != 1:
                    continue
                facts = {}
                rows = [condition, *subjects]
                if "교양" in q:
                    rows.extend(matches(rules, "RequirementException"))
                    amounts = set()
                    for amount in re.finditer(r"(전체|총)?교양(취득학점|이수학점|총학점|이수표|이수내역)?(?:학점)?(?:에서|에|이|은|을)?(\d{1,2})(?!\d)(?:학점|점)?", q):
                        # An additional course's credits do not establish a student's total.
                        if amount[1] or amount[2] or re.match("이면|으로충분|에서끝|만으로|밖에|을채웠|을이수했", q[amount.end():]):
                            amounts.add(int(amount[3]))
                    minimum = re.search(r"교양(?:과목)?최소이수학점(\d+)학점", clause)
                    if len(amounts)==1 and minimum:
                        value, limit = amounts.pop(), int(minimum[1])
                        facts["공통 교양 최소학점 적용 시"] = {"기준": limit, "제시한 학점": value, "부족학점": max(0, limit - value)}
                return table_answer(facts, rows, ["area", "method", "credits", "text"])
    selected = [r for r in areas if norm(r["area"]) in q and r.get("credits") is not None]
    choose = (len(selected)==1 and "택" in selected[0]["method"]
              and re.search("하나|한과목|둘(?:을)?다|모두|전부|택일|택1", q)
              and re.search("듣|들어|이수|선택|택", q))
    if len(selected)==1 and (choose or re.search("학점|몇점|필수", q)) and not re.search("면제|대체|비교|부족|중복|합계|합쳐|학기|졸업", q):
        return table_answer({}, selected, ["area","method","credits"])
    return None


def track_cell(rules, q):
    tracks = matches(rules, "CurriculumTrack")
    selected = [r for r in tracks if r["degree_track"] in q or (r["degree_track"]=="단일전공" and "단일" in q)]
    if len(selected)!=1 or re.search("영역|개별|면제|대체|경과|편성|상한|선수|재수강|잔여|졸업가능|졸업판정", q):
        return None
    track = selected[0]
    keys = track_fields(q)
    if re.search("심화만|심화(?:전공)?(?:가|는)?몇", q):
        keys = ["major_advanced_credits"]
    elif re.search("최소전공선택|심화빼고.*전공선택", q):
        keys = ["major_elective_credits"]
    elif not keys and re.search(r"전공계|전공(?:은|이|을)?\d+학점", q):
        keys = ["major_total_credits"]
    if not keys or any(not isinstance(track.get(key),int) for key in keys):
        return None
    if set(keys)=={"foundation_credits","balanced_credits"} or len(keys)==1:
        if re.search("들었|부족|모자|나머지|이미|취득|부풀|차이|채웠|몇더|추가|졸업가능|인정된다고",q):
            return None
        if keys==["graduation_total_credits"] and "충족" in q:
            amounts = re.findall(r"(?<!\d)(\d{1,3})(?:학점|점)",q)
            if len(amounts)==1:
                earned, limit = int(amounts[0]), track[keys[0]]

                return table_answer(dict(기준학점=limit,취득=earned,부족학점=max(0,limit-earned)),selected,keys+["shortfall"])
        if len(keys)==1 and re.search(r"\d+(?:학점|점)",q):
            # A stated amount can be a student's earned credit, not the number they ask for.
            if not re.search("맞|기준|반드시|이상.*(?:해야|하는가)|졸업학점은",q):
                return None

        return table_answer({}, selected, keys)
    return None


def short_lookup(knowledge, question):
    q = canonical(question)
    rules = knowledge.rules
    intervals = YEAR_RANGE.findall(question)
    if intervals:
        if len(intervals)!=1:
            return None
        lo, hi = map(curriculum_year,intervals[0])
        return historical_cells(rules,question,q,(lo,hi)) if lo<=hi else None
    if re.search(r"20(?:0\d|1\d|2[0-5])|(?:\d\d)학번",q) and not re.search("26학번|2026",q):
        return None
    if "전공필수" in q and re.search(r"0(?:인|점|학점)|학점(?:이|은)?0",q) and re.search("과목명|이름|목록",q) and not re.search("제외|빼고|말고|대체",q):
        rows = [r for r in knowledge.courses if r["category"]=="전공필수" and r["credits"]==0]
        if rows:
            return table_answer({},rows,["category","credits","course_name"])
    if re.search("목표.*표|연계표|연계성",q) and ("◉" in question or re.search("동그라미|빈칸|기호",q)):
        rows = [r for r in matches(rules,"SourceStatement") if "연계성 높음" in r["text"] and "공란" in r["text"]]
        if rows and not re.search(r"교육목표\d|공학인증|팀워크",q):
            return table_answer({}, rows[:1], ["legend"])
    if "캡스톤디자인" in q and re.search("과목코드|학수번호",q) and not re.search("대체|선수|다른|비교|학점|학기",q):
        rows = course_rows(knowledge,re.sub(r"(?<!산학)캡스톤\s*디자인","산학캡스톤디자인",question))
        if rows:
            return table_answer({},rows,["course_name","course_code"])
    return general_row(rules,q) or track_cell(rules,q)

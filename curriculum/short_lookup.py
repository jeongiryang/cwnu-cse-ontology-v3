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
                return table_answer(f"{lo}~{hi} 교육과정의 경과조항은 ‘{row['text']}’입니다.", [row], ["effective_interval", "graduation_date"])
        return None
    if re.search("msc|전문교양", q) and re.search("해제|면제", q) and not re.search("기이수|이미|인정", q):
        row = next((r for r in rows if "MSC(" in r["text"] and "이수 해제" in r["text"]), None)
        if row:
            return table_answer(f"{lo}~{hi} 교육과정의 이수 규정은 ‘{row['text']}’입니다.", [row], ["effective_interval", "obligation"])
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
                parts = [f"{col} {values[col]}학점" for col in cols]
                if re.search("괄호|최소전공인정", q):
                    if not minimum:
                        return None
                    parts.append(f"괄호의 {minimum}학점은 최소전공인정학점")
                return table_answer(f"{lo}~{hi} 교육과정은 "+", ".join(parts)+"입니다.", [row], cols)
    return None


def general_row(rules, q):
    areas = [r for r in matches(rules, "Requirement") if r.get("area")]
    if re.search("균형교양|균형.*영역", q) and "영역" in q:
        if "편입" in q:
            rows = [r for r in matches(rules, "RequirementException") if "편입생은" in r["text"]]
            if rows and not re.search("신입|비교|전공|대학영어", q):
                return table_answer("편입생은 교양 이수 의무가 없어 균형교양의 영역별 이수 조건도 적용되지 않습니다.", rows, ["transfer_exception"])
        group = next((r for r in matches(rules, "RequirementCreditGroup") if r.get("credit_role")=="required" and r.get("categories")==["균형교양"]), None)
        if group and not re.search("편입|야간|계약|재직|면제|중복|대체|추천|몇학점씩|차이", q):
            names = group["areas"]
            empty = next((area for area in names if re.search(re.escape(norm(area))+r"(?:영역)?(?:이|은|에서)?0(?:개|과목)", q)
                          or ("자연영역0" in q and area.startswith("자연"))), None)
            rule = (f"균형교양 영역은 {', '.join(names)}입니다. {group['method']}해야 하며, "
                    f"합계 {group['credits']}학점 이상이 필요합니다.")
            if empty:
                return table_answer(f"{empty} 영역을 아직 이수하지 않아 영역 요건은 미충족입니다. "+rule, [group], ["areas", "credits"])
            if re.search("각각|각영역|영역별|영역마다", q) and re.search("과목", q) and not re.search("학점씩|중복|둘|두과목|부족|남은|몇개더|다른", q):
                return table_answer(rule, [group], ["areas", "credits"])
    needs_other_columns = re.search("학수번호|코드|시수|학기|학점|영문|선수|대체",q)
    if re.search("인공지능입문|ai입문", q) and re.search("이공계|인문사회계", q) and not needs_other_columns:
        audience = "이공계열" if "이공계" in q else "인문·사회"
        if "이공계" in q and "인문사회" in q:
            return None
        for row in areas:
            choices = re.findall(r"\(([^)]+)\)\s*([가-힣]+)", row["method"])
            for group, title in choices:
                if audience in group:
                    return table_answer(f"{group}에 지정된 입문 과목은 {title}입니다.", [row], ["area", "method"])
    if "계열통합글쓰기" in q and re.search("누구|대상|외국인반", q):
        row = next((r for r in areas if "계열통합글쓰기(외국인)" in r["method"] and "유학생" in r["method"]), None)
        if row:
            return table_answer("계열통합글쓰기(외국인)는 유학생 대상 강좌입니다.", [row], ["method"])
    cap = next(iter(matches(rules,"CreditRecognitionCap")), None)
    if cap and re.search("교양|예대",q) and re.search("일반|컴공|컴퓨터공학과",q) and not re.search("면제|영역|전공선택|교양잔여|편입|야간",q):
        if "최소" in q and "상한" in q and not re.search("예대|예술|부족|잔여|최소전공",q):
            tracks = matches(rules,"CurriculumTrack")
            limits = {r["general_total_credits"] for r in tracks}
            if len(limits)==1:
                return table_answer(f"컴퓨터공학과의 교양 최소 이수학점은 {limits.pop()}학점, 인정 상한은 {cap['credits']}학점입니다.",tracks[:1]+[cap],["general_total_credits","credits"])
        if re.search("예술대|예대",q) and re.search("인정|상한",q):
            body=f"컴퓨터공학과의 교양 인정 상한은 {cap['credits']}학점이고 예술대학의 상한은 {cap['arts_credits']}학점입니다."
            if "차이" in q:
                body+=f" 두 상한의 차이는 {abs(cap['arts_credits']-cap['credits'])}학점입니다."
            return table_answer(body,[cap],["credits","arts_credits"])
        amount = re.search(r"교양(?:을|이|은)?(?:정확히|딱)?(\d{1,3})(?!\d)",q)
        if amount:
            earned = int(amount[1])
            if re.search("몇학점이졸업에인정|다들어가|졸업에몇학점.*인정",q):
                return table_answer(f"교양 {earned}학점 중 졸업에 {min(earned,cap['credits'])}학점이 인정됩니다. 일반 교양 인정 상한은 {cap['credits']}학점입니다.", [cap], ["credits","recognized"])
            if re.search("몇점더채|몇학점더채",q):
                tracks = matches(rules,"CurriculumTrack")
                limits = {r["general_total_credits"] for r in tracks}
                if len(limits)==1:
                    limit = limits.pop()
                    return table_answer(f"교양 최소 {limit}학점에서 {earned}학점을 빼면 {max(limit-earned,0)}학점 더 필요합니다.",tracks[:1],["general_total_credits","shortfall"])
    selected = [r for r in areas if norm(r["area"]) in q and r.get("credits") is not None]
    if len(selected)==1 and re.search("학점|몇점|필수", q) and not re.search("면제|대체|비교|부족|중복|합계|합쳐|학기|졸업", q):
        r = selected[0]
        return table_answer(f"{r['area']} 영역은 {r['method']}이며 필수학점은 {r['credits']}학점입니다.", selected, ["area","method","credits"])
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
                result = f"{limit-earned}학점 부족합니다" if earned < limit else "총학점 요건을 충족합니다"
                return table_answer(f"졸업 총학점 기준은 {limit}학점이며 {earned}학점이면 {result}.",selected,keys+["shortfall"])
        if len(keys)==1 and re.search(r"\d+(?:학점|점)",q):
            # A stated amount can be a student's earned credit, not the number they ask for.
            if not re.search("맞|기준|반드시|이상.*(?:해야|하는가)|졸업학점은",q):
                return None
        cells = ", ".join(f"{LABEL[k]} {track[k]}학점" for k in keys)
        return table_answer(f"{track['degree_track']}의 이수 기준은 {cells}입니다.", selected, keys)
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
            return table_answer("0학점 전공필수 과목은 "+", ".join(r["course_name"] for r in rows)+"입니다.",rows,["category","credits","course_name"])
    if re.search("목표.*표|연계표|연계성",q) and ("◉" in question or re.search("동그라미|빈칸|기호",q)):
        rows = [r for r in matches(rules,"SourceStatement") if "연계성 높음" in r["text"] and "공란" in r["text"]]
        if rows and not re.search(r"교육목표\d|공학인증|팀워크",q):
            return table_answer(rows[0]["text"]+".", rows[:1], ["legend"])
    if "캡스톤디자인" in q and re.search("과목코드|학수번호",q) and not re.search("대체|선수|다른|비교|학점|학기",q):
        rows = course_rows(knowledge,re.sub(r"(?<!산학)캡스톤\s*디자인","산학캡스톤디자인",question))
        if rows:
            return table_answer(", ".join(f"{r['course_name']} {r['course_code']}" for r in rows)+"입니다.",rows,["course_name","course_code"])
    return general_row(rules,q) or track_cell(rules,q)

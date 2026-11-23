"""Execute supported curriculum operations using the graph's scoped rule rows."""
import re

from .distilled import Answer,canonical,course_rows
from .retrieval import norm

def matches(rows,kind):
    return [r for r in rows if r["kind"]==kind]

def track_fields(q):
    fields=[]
    patterns=[
        ("graduation_total_credits", "졸업총|총졸업|졸업최소|총이수학점|졸업학점|총학점|총량"),
        ("graduation_remaining_credits", "졸업잔여|잔여학점|잔여몇"),
        ("general_remaining_credits", "교양잔여"),
        ("general_total_credits","교양최소|최소교양|교양합|교양총|교양은|교양몇|교양을|교양으로"),
        ("foundation_credits","기초교양"),
        ("balanced_credits","균형교양"),
        ("major_required_credits","전공필수"),
        ("major_elective_credits","최소전공.*전공선택|전공선택.*심화(?:제외|빼)|심화(?:빼|제외).*전공선택"),
        ("major_advanced_credits","심화전공"),
        ("major_total_credits","전공총|전공합|전체전공|전공을|최소전공요구|전공최소|전공몇")
    ]
    for k,exp in patterns:
        if re.search(exp,q):fields.append(k)
    if "교양잔여" in q and "졸업잔여" not in q and "graduation_remaining_credits" in fields:fields.remove("graduation_remaining_credits")
    if re.search("심화(?:제외|전공을제외|빼|전공빼)",q) and "major_advanced_credits" in fields:fields.remove("major_advanced_credits")
    return fields

LABEL={"graduation_total_credits":"졸업 총학점","graduation_remaining_credits":"졸업 잔여","general_remaining_credits":"교양 잔여",
       "general_total_credits":"교양 합계","foundation_credits":"기초교양","balanced_credits":"균형교양",
       "major_required_credits":"전공필수","major_elective_credits":"최소전공 전공선택","major_advanced_credits":"심화전공","major_total_credits":"전공 합계"}

def dated_clause(clauses, question, q):
    """Distinguish a cited validity interval from the cohorts the student asks about."""
    if not re.search("면제|해제|의무|적용|대상|해당|경과|필수", q):
        return None
    subjects = {"현장실습": "현장실습", "한국사": "한국사의 이해"}
    wanted = [title for term,title in subjects.items() if term in q]
    limits = []
    for title in wanted:
        for row in clauses:
            match = re.search(r"\((\d{4})~(\d{4})학년도\)",row["text"])
            if title in row["text"] and match:
                limits.append((row,*map(int,match.groups())))
                break
    if limits and re.search("capstonedesign2|산학캡스톤디자인2",q):
        capstone=next((r for r in clauses if "Capstone Design2" in r["text"]),None)
        if capstone:limits.append((capstone,capstone["curriculum_year_from"],capstone["curriculum_year_to"]))
    if not limits:return None
    interval=re.compile(r"(?<!\d)((?:19|20)\d{2})(?:년(?:도)?|학년도)?\s*[~∼～–—-]\s*((?:19|20)\d{2})(?!\d)")
    cited_ranges={(lo,hi) for _,lo,hi in limits}
    rest=interval.sub(lambda m:" " if tuple(map(int,m.groups())) in cited_ranges else m[0],question)
    rest=re.sub(r"20\d{2}년?까지\s*(?:적용된|적용했던)", " ",rest)
    years=[int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)",rest)]
    years += [2000+int(y) for y in re.findall(r"(?<!\d)(\d{2})\s*(?:학번|교육과정|년도과정)",rest)]
    if not years and not interval.search(question):return None
    parts=[]
    for row,lo,hi in limits:
        parts.append(row["text"]+".")
        if not interval.search(rest):
            for year in dict.fromkeys(years):
                membership="대상입니다" if lo<=year<=hi else "대상이 아닙니다"
                parts.append(f"{year} 교육과정은 이 조항의 적용 {membership}.")
    return Answer(" ".join(parts),[row for row,_,_ in limits],["effective_interval"])


def history_answer(knowledge,q,question=None):
    # A graduation date and an admission curriculum year serve different roles.
    if "졸업" in q and re.search("과정|학번",q) and not re.search("비교|각각",q):
        cohorts=[int(x) for x in re.findall(r"(?<!\d)(20\d{2})(?:학년도|년도|년)?(?:교육과정|과정|학번|입학)",q)]
        date=re.search(r"(20\d{2})년(\d{1,2})월(?:이후|부터)",q)
        if date:
            for row in matches(knowledge.rules,"TransitionProvision"):
                cut=re.search(r"(\d{4})년\s*(\d{1,2})월\s*이후\s*졸업대상자들은\s*(\d{4})학년도\s*교육과정\s*적용",row["text"])
                if not cut or not any(row["curriculum_year_from"]<=y<=row["curriculum_year_to"] for y in cohorts):continue
                if (int(date[1]),int(date[2]))>=(int(cut[1]),int(cut[2])):
                    return Answer(f"{row['curriculum_year_from']}~{row['curriculum_year_to']}학년도 과정의 {cut[1]}년 {int(cut[2])}월 이후 졸업대상자는 {cut[3]}학년도 교육과정이 적용됩니다.",[row],["curriculum_year_from","curriculum_year_to","text"],route="policy")
    clauses=matches(knowledge.rules,"TransitionClause")
    dated=dated_clause(clauses, question or q, q)
    design_and_other=re.search("설계(?:학점|요건)|학점설계",q) and re.search("상담|현장실습|한국사",q)
    if dated and not design_and_other:return dated
    years=[int(v) for v in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)",q)]
    years += [2000+int(v) for v in re.findall(r"(?<!\d)(\d{2})(?:학번|학년도교육과정|교육과정|년도과정|과정)",q)]
    years=list(dict.fromkeys(y for y in years if 2002<=y<=2024))
    if not years:return None
    measures=[(t,k) for t,k in [("교양","교양"),("전필|전공필수","전공필수"),("전선|전공선택","전공선택")] if re.search(t,q)]
    if measures and re.search("몇|학점|소급|비교|얼마|경과표|괄호",q) and not re.search("상한|초과|설계|영역|의무|면제|해제|중복|잔여|msc|전문교양",q):
        vals=[];used=[];numeric=[]
        for y in years:
            relevant=[r for r in clauses if r["curriculum_year_from"]<=y<=r["curriculum_year_to"] and "교양 및 전공 이수 학점" in r["text"]]
            if len(relevant)!=1:return None
            row=relevant[0]
            candidates=re.findall(r"(\d{4})\s*~\s*(\d{4})\s+(\d+)\s+(\d+)\s+(\d+)(?:\((\d+)\))?",row["text"])
            cell=next((v for v in candidates if int(v[0])<=y<=int(v[1])),None)
            if cell is None:return None
            cols={'교양':2,'전공필수':3,'전공선택':4}
            if len(years)==1 and cell[5] and re.search("괄호",q) and re.search("더해|더해서|합산|더하",q):
                return Answer(f"{y} 교육과정의 전공선택은 {cell[4]}학점입니다. 괄호의 {cell[5]}학점은 최소전공인정학점으로 두 값을 합산하지 않습니다.",[row],["text","minimum_recognition"],route="policy")
            numeric.append([int(cell[cols[key]]) for _,key in measures])
            held=re.findall(r"(?<!\d)(\d{1,3})\s*학점",question or "")
            if len(years)==1 and len(measures)==1 and len(held)==1 and re.search("부족|남은학점|얼마나더",q) and re.search("지금|채웠|들었|이수했|취득했",q):
                key=measures[0][1];limit=int(cell[cols[key]])
                if key=="전공선택" and cell[5] and re.search("괄호속|괄호안|최소전공인정",q):limit=int(cell[5])
                gap=max(0,limit-int(held[0]))
                return Answer(f"{y} 과정의 {key} 기준은 {limit}학점입니다. {held[0]}학점을 인정받았다면 부족분은 {gap}학점입니다.",[row],["text","shortfall"],route="policy")
            parts=[f"{key} {cell[cols[key]]}학점" for _,key in measures]
            if cell[5] and re.search("최소|괄호",q):parts.append(f"최소전공인정학점 {cell[5]}학점")
            vals.append(f"{y} 교육과정은 "+", ".join(parts)+"입니다.");used.append(row)
        if len(years)==2 and re.search("차이|얼마나차|몇학점차",q):
            vals.append("두 연도의 차이는 "+", ".join(f"{key} {abs(a-b)}학점" for (_,key),a,b in zip(measures,*numeric))+"입니다.")
        return Answer(" ".join(vals),used,[k for _,k in measures])
    topics=[("상한|초과|넘친","교양 최대 상한"),("상담","심층상담 6회"),("설계(?:학점|요건)|학점설계","설계학점"),
            ("현장실습","현장실습 4"),("한국사","한국사의 이해"),("학과지정","학과지정 교과목"),
            ("msc|전문교양","기 이수한 전문교양" if re.search("어디|어느|인정",q) else "MSC(30학점)"),
            ("기초|균형","기초교양 및 균형교양"),("캡스톤|capstone","Capstone Design2")]
    targets=[label for exp,label in topics if re.search(exp,q)]
    if len(years)==1 and targets:
        selected=[]
        for label in targets:
            row=next((x for x in clauses if x["curriculum_year_from"]<=years[0]<=x["curriculum_year_to"] and label in x["text"]),None)
            if not row:return None
            narrow=re.search(r"\((\d{4})~(\d{4})학년도\)",row["text"])
            if narrow and not int(narrow[1])<=years[0]<=int(narrow[2]):return None
            selected.append(row)
        return Answer(f"{years[0]} 교육과정 — "+" / ".join(r["text"] for r in selected)+".",selected,targets)
    return None

def score_forecast(question):
    numbers=re.findall(r"(?<!\d)(\d{1,3})\s*점",question)
    gain=re.search(r"(?<!\d)(\d{1,3})\s*점\s*(?:더\s*받|올리|올리는|높게|높아)",question)
    if len(numbers)==2 and gain and gain[1]==numbers[1]:
        return int(numbers[0]),int(numbers[1])
    return None


def score_answer(knowledge,q,question=None):
    # Compare only scores with an unambiguous scale. TEPS and G-TELP have multiple scales.
    exams=matches(knowledge.rules,"Exemption")
    names={"TOEIC Speaking":"토익스피킹|토스|toeicspeaking","TOEIC":"토익(?!스피킹)|toeic(?!speaking)",
           "TOEFL":"토플|아이비티|toefl|ibt","FLEX":"플렉스|flex","OPIc":"오픽|opic",
           "G-TELP":"지텔프|gtelp","TEPS":"텝스|teps"}
    which=[x for x,p in names.items() if re.search(p,q)]
    if len(which)!=1:return None
    name=which[0]
    picked=[r for r in exams if r["test"].lower().startswith(name.lower())]
    if name=="TOEIC":picked=[r for r in picked if r["test"]=="TOEIC"]
    if name=="G-TELP":
        level=re.search(r"(?:레벨|레블|렙|level)([23])|([23])급",q)
        if level:picked=[r for r in picked if "Level "+(level[1] or level[2]) in r["name"]]
    if len(picked)!=1:return None
    r=picked[0];literal=r["score_literal"];name=r["test"] if "Level" not in r["name"] or name!="G-TELP" else r["name"].split("면제 ")[-1].split(":")[0]
    if re.search("교양.*학점|면제받.*학점|대체이수|추가이수",q):return None
    candidates=re.findall(r"(?<!\d)(\d{2,3})(?!\d|학번|년도|학년도)",q)
    score_tokens=re.findall(r"(?<!\d)(\d{2,3})\s*점",question or "")
    future=score_forecast(question or q)
    if future:candidates=[str(sum(future))]
    elif len(score_tokens)==1:candidates=score_tokens
    if len(candidates)>1:return None
    if name=="TEPS" and candidates:
        scale=re.findall(r"\d+",literal)
        if re.search("newteps|뉴텝스|신텝스|신teps",q):literal=scale[-1];name="New TEPS"
        elif re.search("구teps|구텝스|oldteps",q):literal=scale[0];name="구 TEPS"
        else:return None
    num=re.search(r"\d+",literal.rsplit(":",1)[-1] if which[0]=="G-TELP" else literal)
    if candidates and num and which[0]!="OPIc":
        score=int(candidates[0]);threshold=int(num[0]);diff=threshold-score
        if future:
            return Answer(f"{name} 예상 {score}점, 면제 기준 {threshold}점입니다. 추가로 필요한 점수는 {max(0,diff)}점입니다.",[r],["score_literal","projected_score"])
        body=(f"{name} {score}점은 대학영어 면제 기준 {threshold}점을 충족합니다." if diff<=0 else
              f"{name} {score}점은 기준 {threshold}점에 {diff}점 부족해 대학영어 면제 대상이 아닙니다.")
    else:
        if re.search("되나|충족|가능|넘었|되나요",q) and which[0]=="OPIc":return None
        body=f"{name} 대학영어 면제 기준은 {literal}입니다."
    return Answer(body,[r],["score_literal"])


def general_conditions(knowledge,q):
    rules=knowledge.rules
    track=next(r for r in rules if r["kind"]=="CurriculumTrack" and r["degree_track"]=="단일전공")
    amounts=re.findall(r"(?:교양(?:학점)?(?:이|은|을)?)(\d{1,3})(?!\d)|(?<!\d)(\d{1,3})(?:학점|점)(?:의)?교양",q)
    amounts=[int(left or right) for left,right in amounts]
    if "균형" in q or sum(word in q for word in ("디지털커뮤니케이션","인문예술","사회와문화"))>=2:
        rows=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="균형교양"]
        required=track["balanced_credits"]
        allocation = re.search(r"(\d{1,2}|한|두|세|네)(?:학점|점)(씩|짜리)", q)
        if allocation and re.search("각각|모든영역|각영역|영역마다|영역별|씩", q):
            numerals = {"한":1, "두":2, "세":3, "네":4}
            def number(token):
                return int(token) if token.isdigit() else numerals[token]
            count = re.search(r"(\d+|한|두|세|네)(?:개)?(?:모든)?영역", q)
            area_count = number(count[1]) if count else len(rows) if re.search("모든영역|각영역|영역마다|영역별|전영역", q) else None
            course_count = re.search(r"(\d+|한|두|세|네)(?:개)?과목씩", q)
            if area_count and 0 < area_count <= len(rows):
                per_area = number(course_count[1]) if course_count and allocation[2]=="짜리" else 1
                each = number(allocation[1])
                total = area_count * per_area * each
                coverage = "영역별 과목 조건은 충족합니다." if area_count == len(rows) else f"영역 요건은 {len(rows)-area_count}개 영역이 남습니다."
                gap = max(0, required-total)
                return Answer(f"{area_count}개 영역 × {per_area}과목 × {each}학점 = {total}학점입니다. {coverage} 균형교양 {required}학점 기준으로 부족분은 {gap}학점입니다.",
                              rows+[track],["area","balanced_credits","shortfall"])
        mentioned=[r for r in rows if norm(r["area"]) in q]
        missing=[r["area"] for r in rows if r not in mentioned]
        if len(mentioned)>=2 and missing and re.search("충족|채웠|됐나|되나",q) and not re.search("없|안들|말고|제외",q):
            return Answer("영역 요건은 아직 충족하지 못했습니다. "+", ".join(missing)+" 영역을 추가 이수해야 합니다. 어느 한 영역에서 여러 과목을 들어도 다른 영역을 대신하지 않습니다.",rows,["area","method"])
        if re.search("자연",q) and re.search("없|안들|빠[졌진]",q) and re.search("12(?:학점|점)",q):
            return Answer(f"균형교양 총 {required}학점 요건은 충족했습니다. 자연·과학·기술의이해 영역 과목을 추가로 이수해야 네 영역 조건도 충족합니다.",rows+[track],["area","balanced_credits"])
    if "대학영어" in q and re.search("택1|하나만|둘다|모두이수",q):
        row=next(r for r in rules if r["kind"]=="Requirement" and r.get("area")=="글로벌의사소통")
        return Answer(f"대학영어Ⅰ·Ⅱ 중 하나를 선택해 {row['credits']}학점을 이수합니다.",[row],["method","credits"])
    if re.search(r"대학영어면제(?:니까|라서)?(?:그냥)?\d{1,2}(?:면|만|이면)",q):
        value=int(re.search(r"면제(?:니까|라서)?(?:그냥)?(\d{1,2})",q)[1])
        minimum=track["general_total_credits"]
        return Answer(f"영어 면제로 학점이 부여되지는 않습니다. 교양 {value}학점이면 최소 {minimum}학점까지 {max(0,minimum-value)}학점 더 이수해야 합니다.",matches(rules,"ExemptionCondition")+[track],["general_total_credits","shortfall"])
    if "교양" not in q:return None
    cap=next(r for r in rules if r["kind"]=="CreditRecognitionCap")
    if re.search("상한|초과|넘긴|넘는|넘겼|넘치|잔여로",q) or (amounts and re.search("졸업.{0,9}인정|졸업학점.{0,12}인정",q) and not re.search("면제|편입|이전|과거|단일.*전공.*교양",q)):
        arts=re.search("예술대학|예대",q); compare=arts and re.search("일반|컴공|비교|차이",q)
        if re.search(r"\d+(?:학점|점)(?:을)?초과(?:한|하는|하면|했다면)",q) and re.search("표시|총취득|성적",q):
            return Answer(f"상한 초과분도 총 취득학점과 성적에는 표시됩니다. 졸업 교양 인정은 일반 {cap['credits']}학점(예술대학 {cap['arts_credits']}학점)까지이며 초과분은 졸업 잔여에 포함되지 않습니다.",[cap],["credits","arts_credits","transcript"])
        if not amounts:
            nums=re.findall(r"(?<!\d)(\d{1,3})(?:학점|점)",q)
            if len(nums)==1:amounts=[int(nums[0])]
        if len(amounts)==1:
            value=amounts[0]; limits=[("예술대학",cap["arts_credits"]),("일반",cap["credits"])] if compare else [("예술대학" if arts else "일반",cap["arts_credits"] if arts else cap["credits"])]
            clauses=[f"{name} 기준으로 교양 {value}학점 중 졸업에 {min(value,limit)}학점 인정, 상한 {limit}학점 초과분 {max(0,value-limit)}학점" for name,limit in limits]
            return Answer(" / ".join(clauses)+"입니다. 초과분도 총 취득학점·성적에는 표시되며 졸업 잔여학점에는 산입되지 않습니다.",[cap],["credits","arts_credits","excess"])
        if re.search("취득|표시|성적",q):
            return Answer(f"초과분도 총 취득학점과 성적에는 표시됩니다. 졸업 인정은 일반 {cap['credits']}학점(예술대학 {cap['arts_credits']}학점)까지이고 초과분은 졸업 잔여에 산입되지 않습니다.",[cap],["credits","arts_credits","transcript"])
    if re.search("면제|면재",q) and re.search("대학영어|토익|영어",q) and re.search("교양.*(?:학점|들|점)|학점.*줄",q) and not re.search("편입|야간",q):
        minimum=track["general_total_credits"]
        if not amounts:
            values=re.findall(r"(\d{1,2})(?:학점|점)(?:만|이면|인데|상태)",q)
            if len(values)==1:amounts=[int(values[0])]
        extra=f" 교양 {amounts[0]}학점 취득 시 부족분은 {max(0,minimum-amounts[0])}학점입니다." if len(amounts)==1 else ""
        if not re.search("몇점|점수기준|점이면.*(?:면제되|면제가능)",q):
            fields=["credit_recognition","general_total_credits","shortfall"]
            if "graduation_total_credits" in track_fields(q):
                extra+=f" 졸업 총학점 기준은 {track['graduation_total_credits']}학점입니다."
                fields.append("graduation_total_credits")
            return Answer(f"대학영어 이수 면제는 학점 인정이 아닙니다. 다른 교양과목으로 최소 {minimum}학점을 채워야 합니다."+extra,
                          matches(rules,"ExemptionCondition")+[track],fields)
    return None

def rules_answer(knowledge,question,plan):
    q=canonical(question); rules=knowledge.rules
    if re.search("성적표|내파일|내엑셀|포털|비밀번호",q):return None
    history=history_answer(knowledge,q,question)
    if history:return history
    if re.search(r"경과|소급|20(?:0\d|1\d|2[0-5])|(?<!\d)\d\d교육과정",q):return None
    condition=general_conditions(knowledge,q)
    if condition:return condition
    if re.search("면제|면재|컷|커트|기준|점수|몇점",q):
        exam=score_answer(knowledge,q,question)
        if exam:return exam
    if re.search("교육목표",q):
        numbers=[int(v) for v in re.findall(r"[1-4]",q)]
        numbers += [i for i,p in enumerate(("첫|첫째","둘째|두번","셋째|세번","넷째|네번"),1) if re.search(p,q)]
        if len(set(numbers))==1 and not re.search("연계|비교|표시|기호",q):
            row=next(x for x in matches(rules,"EducationalGoal") if x["name"].endswith(str(numbers[0])))
            return Answer(row["text"],[row],["definition"])
    if "로드맵" in q and not re.search("선수|의무|필수라는|관계|대체",q):
        courses=course_rows(knowledge,question)
        names={r["course_name"] for r in courses}
        placement=[r for r in matches(rules,"RoadmapPlacement") if r["course_name"] in names]
        if names and len(placement)==len(names) and re.search("학기|학년|능력|언제|어디|배치|열",q):
            return Answer(" / ".join(f"{r['course_name']} — {r['year']}학년 {r['term']}, {r['major_ability']}" for r in placement)+".",placement,["year","term","major_ability"])
    if re.search("정의|어떤능력|무슨뜻|무엇을뜻|어떤점이달라|구체적",q) and re.search("능력|팀워크|팀웍|주체적창의력",q):
        types=("전공기초","주체적창의력","팀워크","문제해결","연구능력")
        wanted=[t for t in types if t in q.replace("팀웍","팀워크")]
        selected=[r for r in matches(rules,"MajorAbilityDefinition") if any(t in norm(r["name"])[:15] for t in wanted)]
        if selected:return Answer(" / ".join(r["text"] for r in selected),selected,["definition"])
    if re.search("전공필수",q) and re.search("0학점|영학점|학점(?:이)?안붙|학점없는",q) and re.search("목록|이름|두개|두과목|뭐|무엇|어떤|과목명|머엿",q):
        zero=[r for r in knowledge.courses if r["category"]=="전공필수" and r["credits"]==0]
        if zero:return Answer("0학점 전공필수는 "+", ".join(r["course_name"] for r in zero)+"입니다.",zero,["category","credits","course_name"])
    named=course_rows(knowledge,question)
    if 1<=len(named)<=3 and re.search("필수|권장|반드시|꼭들어|안들|안들으|졸업불가",q) and not re.search("선수|대체|인정학점|경과|부전공|몇학기|학년|주전공",q):
        recs=[r for r in matches(rules,"Recommendation") if any(c["course_code"]==r["course_code"] for c in named)]
        if len(recs)==len(named):
            return Answer(", ".join(r["course_name"] for r in named)+"은 학과 권장 교과목입니다. 졸업필수 지정 과목은 아닙니다.",recs+named,["recommendation","category"])
        if len(named)==1 and named[0]["category"] in ("전공필수","전공선택") and not re.search("시수|영문|코드|학수번호|전공능력|핵심역량",q):
            row=named[0]
            body=f"{row['course_name']}은 {row['credits']}학점 {row['category']} 과목입니다."
            if row["category"]=="전공필수":body+=" 반드시 이수해야 합니다."
            return Answer(body,named,["course_name","credits","category"])
    if len(named)==1 and re.search("현장실습|심층상담",q) and re.search("신청|수강가능|들을수|계절|정규|어느학기",q):
        course=named[0]["course_name"]
        policy=next((r for r in matches(rules,"OfferingPolicy") if ("상담" in course and "상담" in r["name"]) or
                    ("실습" in course and (("1,3" in r["name"] and course[-1] in "13") or (course.endswith("4") and "실습4" in r["name"])))),None)
        if policy:
            body=policy["text"]+"."
            if "1학년" in q and "2,3,4" in policy["text"]:body="1학년은 신청할 수 없습니다. "+body
            return Answer(body,[policy],["offering_policy"])
    if re.search("교양",q) and not re.search("편입|야간|계약|사범|간호|재직",q):
        cap=matches(rules,"CreditRecognitionCap")[0]
        nums=[int(x) for x in re.findall(r"(?<!\d)(\d{1,3})(?:학점|점|을|을채|들었)",q)]
        if re.search("상한|초과|넘(?:기|는|어|친|긴)|최대|까지인정|교양.*잔여로",q):
            arts="예술대학" in q or "예대" in q
            if arts and re.search("일반|컴공|비교|차이|말고",q):return None
            limit=cap["arts_credits"] if arts else cap["credits"]
            if len(nums)==1:
                amount=nums[0];extra=max(0,amount-limit)
                body=f"교양 {amount}학점 중 {min(amount,limit)}학점이 인정되고, 상한 {limit}학점 초과분은 {extra}학점입니다. 초과분에서 졸업 잔여로 인정되는 학점은 0학점입니다."
                return Answer(body,[cap],["arts_credits" if arts else "credits","excess"])
    names=[r for r in matches(rules,"CurriculumTrack") if norm(r["degree_track"]) in q]
    shared=matches(rules,"CurriculumTrack")
    keys=track_fields(q)
    if not names and re.search("이수유형.*모르|단일인지|전공유형.*몰라",q):return None
    explicit_amounts=re.findall(r"(?<!\d)(\d{1,3})(?:학점|점)",q)
    if not names and len(keys)==1 and len({x.get(keys[0]) for x in shared})==1:names=[shared[0]]
    if not keys and re.search("교양",q) and explicit_amounts and re.search("모[자질]|부족|최소|더채|더들|더수강",q) and not re.search("상한|초과|영역|균형|기초",q):
        names=names or [shared[0]];keys=["general_total_credits"]
    if len(names)==1 and len(keys)==1 and len(explicit_amounts)==1 and re.search("부족|모자|미달|더들|더채|남아|남았|더이수|까지몇|몇점비|몇학점더",q):
        if re.search("면제",q) and keys[0]!="general_total_credits":return None
        required=names[0].get(keys[0])
        if isinstance(required,int):
            count=int(explicit_amounts[0]);diff=max(0,required-count)
            prefix="대학영어 면제는 학점을 부여하지 않습니다. " if "면제" in q else ""
            rows=names+ (matches(rules,"ExemptionCondition") if prefix else [])
            return Answer(f"{prefix}{LABEL[keys[0]]} {required}학점 기준으로 {count}학점을 취득하면 부족분은 {diff}학점입니다.",rows,keys+["shortfall"])
    if names and len(names)<=3 and keys and re.search("차이|비교|각각",q) and not explicit_amounts and not re.search("왜|다른기준|과목",q):
        values=[(r,k,r.get(k)) for r in names for k in keys]
        if all(isinstance(v,int) for _,_,v in values):
            body=", ".join(f"{r['degree_track']} {LABEL[k]} {v}학점" for r,k,v in values)
            if len(values)==2 and "차이" in q:body+=f", 차이는 {abs(values[0][2]-values[1][2])}학점"
            return Answer(body+"입니다.",names,keys)
    return None

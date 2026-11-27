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
    # A subtotal such as '기초교양 총량' is one metric. A separately
    # mentioned graduation total or general-education total still matches.
    overall=re.sub(r"(?:기초교양|균형교양)(?:영역)?(?:의)?(?:총이수학점|총학점|총량|학점합계|합계)?"," ",q)
    for k,exp in patterns:
        subject=overall if k in ("graduation_total_credits","general_total_credits") else q
        if re.search(exp,subject):fields.append(k)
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

    decisions=[{"규정":row["name"],"적용시작":lo,"적용종료":hi,
                "학년도별해당":{y:lo<=y<=hi for y in dict.fromkeys(years)}}
               for row,lo,hi in limits]
    return Answer({"경과규정":decisions},[row for row,_,_ in limits],["effective_interval"])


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
                    return Answer({},[row],["curriculum_year_from","curriculum_year_to","text"],route="policy")
    clauses=matches(knowledge.rules,"TransitionClause")
    dated=dated_clause(clauses, question or q, q)
    design_and_other=re.search("설계(?:학점|요건)|학점설계",q) and re.search("상담|현장실습|한국사",q)
    if dated and not design_and_other:return dated
    years=[int(v) for v in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)",q)]
    years += [2000+int(v) for v in re.findall(r"(?<!\d)(\d{2})(?:학번|학년도교육과정|교육과정|년도과정|과정)",q)]
    asked_years=years
    years=list(dict.fromkeys(y for y in asked_years if 2002<=y<=2024))
    if not years:
        # A named historic exemption can be read together with its effective interval.
        # Without a cohort, report the clause itself; never assert it applies to the student.
        if not asked_years and re.search("msc|전문교양",q) and re.search("경과|구교육과정",q) and re.search("해제|면제|풀린|풀렸|폐지",q):
            terms=[t for t in ("msc","전문교양") if t in q]
            options=[r for r in clauses if "이수 해제" in r["text"] and all(t in canonical(r["text"]) for t in terms)]
            if options:return Answer({},options,["curriculum_year_from","curriculum_year_to","text"],route="policy")
        return None
    measures=[(t,k) for t,k in [("교양","교양"),("전필|전공필수","전공필수"),("전선|전공선택","전공선택")] if re.search(t,q)]
    if measures and re.search("몇|학점|소급|비교|얼마|경과표|괄호",q) and not re.search("상한|초과|설계|영역|의무|면제|해제|중복|잔여|msc|전문교양",q):
        values_by_year={};used=[];numeric=[]
        for y in years:
            relevant=[r for r in clauses if r["curriculum_year_from"]<=y<=r["curriculum_year_to"] and "교양 및 전공 이수 학점" in r["text"]]
            if len(relevant)!=1:return None
            row=relevant[0]
            candidates=re.findall(r"(\d{4})\s*~\s*(\d{4})\s+(\d+)\s+(\d+)\s+(\d+)(?:\((\d+)\))?",row["text"])
            cell=next((v for v in candidates if int(v[0])<=y<=int(v[1])),None)
            if cell is None:return None
            cols={'교양':2,'전공필수':3,'전공선택':4}
            if len(years)==1 and cell[5] and re.search("괄호",q) and re.search("더해|더해서|합산|더하",q):
                return Answer(dict(전공선택학점=int(cell[4]),최소전공인정학점=int(cell[5]),두값합산=False),[row],["text","minimum_recognition"],route="policy")
            numeric.append([int(cell[cols[key]]) for _,key in measures])
            held=re.findall(r"(?<!\d)(\d{1,3})\s*학점",question or "")
            if len(years)==1 and len(measures)==1 and len(held)==1 and re.search("부족|남은학점|얼마나더",q) and re.search("지금|채웠|들었|이수했|취득했",q):
                key=measures[0][1];limit=int(cell[cols[key]])
                if key=="전공선택" and cell[5] and re.search("괄호속|괄호안|최소전공인정",q):limit=int(cell[5])
                gap=max(0,limit-int(held[0]))
                return Answer(dict(교육과정=y,항목=key,기준=limit,부족학점=gap),[row],["text","shortfall"],route="policy")
            values_by_year[y]={key:int(cell[cols[key]]) for _,key in measures}
            if cell[5] and re.search("최소|괄호",q):values_by_year[y]["최소전공인정학점"]=int(cell[5])
            used.append(row)
        facts={"학년도별학점":values_by_year}
        if len(years)==2 and re.search("차이|얼마나차|몇학점차",q):
            facts["두연도차이"]={key:abs(a-b) for (_,key),a,b in zip(measures,*numeric)}
        return Answer(facts,used,[k for _,k in measures])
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
        scope={"질문적용학년도":years[0],"발견한적용조항":[{"주제":label,"적용시작":row["curriculum_year_from"],
              "적용종료":row["curriculum_year_to"],"해당학년도적용":True} for label,row in zip(targets,selected)]}
        cap=next((r for r in selected if "교양 최대 상한" in r["text"]),None)
        if cap and "잔여학점으로 인정" in cap["text"]:
            scope["해당교육과정의교양상한초과분잔여인정"]=True
        return Answer(scope,selected,targets)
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
            return Answer(dict(시험=name,예상점수=score,기준점수=threshold,부족점수=max(0,diff)),[r],["score_literal","projected_score"])
        return Answer(dict(시험=name,성적=score,기준=threshold,충족=diff<=0,부족점수=max(0,diff)),[r],["score_literal"])
    if re.search("되나|충족|가능|넘었|되나요",q) and which[0]=="OPIc":return None
    return Answer(dict(시험=name,기준=literal),[r],["score_literal"])


def balanced_distribution(q, areas, required):
    numerals={"한":1,"두":2,"세":3,"네":4}
    def count(token):
        return numerals[token] if token in numerals else int(token)
    unit=r"(\d+(?:\.\d+)?|한|두|세|네)"
    credit=re.search(r"(?<![\d.])"+unit+r"(?:학점|점)(씩|짜리)",q)
    if not credit or not re.search("각각|모든영역|각영역|영역마다|영역별|씩",q):
        return None
    number=re.search(r"(\d+|한|두|세|네)(?:개)?(?:모든)?영역",q)
    covered=count(number[1]) if number else len(areas) if re.search("모든영역|각영역|영역마다|영역별|전영역",q) else None
    if covered is None or not 0<covered<=len(areas):
        return None
    every=re.search(r"(\d+|한|두|세|네)(?:개)?과목씩",q)
    per_area=count(every[1]) if every and credit[2]=="짜리" else 1
    if not per_area:return None
    each=float(credit[1]) if credit[1] not in numerals else numerals[credit[1]]
    earned=covered*per_area*each
    return dict(영역수=covered,영역당과목=per_area,과목당학점=each,총학점=earned,
                필수영역수=len(areas),균형교양기준학점=required,미이수영역수=len(areas)-covered,
                부족학점=max(0,required-earned))


def general_conditions(knowledge,q):
    rules=knowledge.rules
    track=next(r for r in rules if r["kind"]=="CurriculumTrack" and r["degree_track"]=="단일전공")
    amounts=re.findall(r"(?:교양(?:학점)?(?:이|은|을)?)(\d{1,3})(?!\d)|(?<!\d)(\d{1,3})(?:학점|점)(?:의)?교양",q)
    amounts=[int(left or right) for left,right in amounts]
    if "균형" in q or sum(word in q for word in ("디지털커뮤니케이션","인문예술","사회와문화"))>=2:
        rows=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="균형교양"]
        required=track["balanced_credits"]
        if facts:=balanced_distribution(q,{r["area"] for r in rows},required):
            return Answer(facts,rows+[track],["area","balanced_credits","shortfall"])
        mentioned=[r for r in rows if norm(r["area"]) in q]
        missing=[r["area"] for r in rows if r not in mentioned]
        if len(mentioned)>=2 and missing and re.search("충족|채웠|됐나|되나",q) and not re.search("없|안들|말고|제외",q):
            return Answer(dict(미이수영역=missing),rows,["area","method"])
    if "대학영어" in q and re.search("택1|하나만|둘다|모두이수",q):
        row=next(r for r in rules if r["kind"]=="Requirement" and r.get("area")=="글로벌의사소통")
        return Answer({},[row],["method","credits"])
    if re.search(r"대학영어면제(?:니까|라서)?(?:그냥)?\d{1,2}(?:면|만|이면)",q):
        value=int(re.search(r"면제(?:니까|라서)?(?:그냥)?(\d{1,2})",q)[1])
        minimum=track["general_total_credits"]
        return Answer(dict(부족학점=max(0,minimum-value),교양최소=minimum,제시한교양학점=value),matches(rules,"ExemptionCondition")+[track],["general_total_credits","shortfall","credit_recognition"])
    if "교양" not in q:return None
    cap=next(r for r in rules if r["kind"]=="CreditRecognitionCap")
    if re.search("상한|초과|넘긴|넘는|넘겼|넘치|잔여로",q) or (amounts and re.search("졸업.{0,9}인정|졸업학점.{0,12}인정",q) and not re.search("면제|편입|이전|과거|단일.*전공.*교양",q)):
        arts=re.search("예술대학|예대",q); compare=arts and re.search("일반|컴공|비교|차이",q)
        if re.search(r"\d+(?:학점|점)(?:을)?초과(?:한|하는|하면|했다면)",q) and re.search("표시|총취득|성적",q):
            return Answer({},[cap],["credits","arts_credits","transcript"])
        if not amounts:
            nums=re.findall(r"(?<!\d)(\d{1,3})(?:학점|점)",q)
            if len(nums)==1:amounts=[int(nums[0])]
        if len(amounts)==1:
            value=amounts[0]
            limits={"일반":cap["credits"],"예술대학":cap["arts_credits"]}
            targets=list(limits) if compare else ["예술대학" if arts else "일반"]
            amounts_by_group={k:{"인정학점":min(value,limits[k]),"초과학점":max(0,value-limits[k])} for k in targets}
            facts={"취득학점":value,"인정결과":amounts_by_group}
            if "잔여" in q and cap.get("excess_graduation_recognition") is False:
                facts["상한초과분중졸업잔여산입학점"]=0
            return Answer(facts,[cap],["credits","arts_credits","excess"])
        if re.search("취득|표시|성적",q):
            return Answer({},[cap],["credits","arts_credits","transcript"])
    if re.search("면제|면재",q) and re.search("대학영어|토익|영어",q) and re.search("교양.*(?:학점|들|점)|학점.*줄",q) and not re.search("편입|야간",q):
        minimum=track["general_total_credits"]
        if not amounts:
            values=re.findall(r"(\d{1,2})(?:학점|점)(?:만|이면|인데|상태)",q)
            if len(values)==1:amounts=[int(values[0])]

        if not re.search("몇점|점수기준|점이면.*(?:면제되|면제가능)",q):
            fields=["credit_recognition","general_total_credits","shortfall"]
            if "graduation_total_credits" in track_fields(q):
                fields.append("graduation_total_credits")
            facts={"교양기준":minimum}
            exemptions=matches(rules,"ExemptionCondition")
            if any("학점인정이아니" in norm(r["text"]) and "다른교양" in norm(r["text"]) for r in exemptions):
                facts["과목 이수면제와 교양학점"]={"면제 자체로 취득하는 학점":0,
                                             "면제 후 교양 최소학점":minimum,"면제된 학점만큼 다른 교양 이수":True}
            if len(amounts)==1:facts.update(취득학점=amounts[0],부족학점=max(0,minimum-amounts[0]))
            return Answer(facts,exemptions+[track],fields)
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
            return Answer({},[row],["definition"])
    if "로드맵" in q and not re.search("선수|의무|필수라는|관계|대체",q):
        courses=course_rows(knowledge,question)
        names={r["course_name"] for r in courses}
        placement=[r for r in matches(rules,"RoadmapPlacement") if r["course_name"] in names]
        if names and len(placement)==len(names) and re.search("학기|학년|능력|언제|어디|배치|열",q):
            return Answer({},placement,["year","term","major_ability"])
    if re.search("정의|어떤능력|무슨뜻|무엇을뜻|어떤점이달라|구체적",q) and re.search("능력|팀워크|팀웍|주체적창의력",q):
        types=("전공기초","주체적창의력","팀워크","문제해결","연구능력")
        wanted=[t for t in types if t in q.replace("팀웍","팀워크")]
        selected=[r for r in matches(rules,"MajorAbilityDefinition") if any(t in norm(r["name"])[:15] for t in wanted)]
        if selected:return Answer({},selected,["definition"])
    if re.search("전공필수",q) and re.search("0학점|영학점|학점(?:이)?안붙|학점없는",q) and re.search("목록|이름|두개|두과목|뭐|무엇|어떤|과목명|머엿",q):
        zero=[r for r in knowledge.courses if r["category"]=="전공필수" and r["credits"]==0]
        if zero:return Answer({},zero,["category","credits","course_name"])
    named=course_rows(knowledge,question)
    if 1<=len(named)<=3 and re.search("필수|권장|반드시|꼭들어|안들|안들으|졸업불가",q) and not re.search("선수|대체|인정학점|경과|부전공|몇학기|학년|주전공",q):
        recs=[r for r in matches(rules,"Recommendation") if any(c["course_code"]==r["course_code"] for c in named)]
        if len(recs)==len(named):
            return Answer({},recs+named,["recommendation","category"])
        if len(named)==1 and named[0]["category"] in ("전공필수","전공선택") and not re.search("시수|영문|코드|학수번호|전공능력|핵심역량",q):
            return Answer({},named,["course_name","credits","category"])
    if len(named)==1 and re.search("현장실습|심층상담",q) and re.search("신청|수강가능|들을수|계절|정규|어느학기",q):
        course=named[0]["course_name"]
        policy=next((r for r in matches(rules,"OfferingPolicy") if ("상담" in course and "상담" in r["name"]) or
                    ("실습" in course and (("1,3" in r["name"] and course[-1] in "13") or (course.endswith("4") and "실습4" in r["name"])))),None)
        if policy:
            return Answer({},[policy],["offering_policy"])
    if re.search("교양",q) and not re.search("편입|야간|계약|사범|간호|재직",q):
        cap=matches(rules,"CreditRecognitionCap")[0]
        nums=[int(x) for x in re.findall(r"(?<!\d)(\d{1,3})(?:학점|점|을|을채|들었)",q)]
        if re.search("상한|초과|넘(?:기|는|어|친|긴)|최대|까지인정|교양.*잔여로",q):
            arts="예술대학" in q or "예대" in q
            if arts and re.search("일반|컴공|비교|차이|말고",q):return None
            limit=cap["arts_credits"] if arts else cap["credits"]
            if len(nums)==1:
                amount=nums[0];extra=max(0,amount-limit)
                facts={"졸업교양인정학점":min(amount,limit),"상한초과학점":extra}
                if "잔여" in q and cap.get("excess_graduation_recognition") is False:
                    facts["상한초과분중졸업잔여산입학점"]=0
                return Answer(facts,[cap],["arts_credits" if arts else "credits","excess"])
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
            rows=names+(matches(rules,"ExemptionCondition") if "면제" in q else [])
            return Answer(dict(목표학점=required,취득학점=count,부족학점=diff),rows,keys+["shortfall"])
    if names and len(names)<=3 and keys and re.search("차이|비교|각각",q) and not explicit_amounts and not re.search("왜|다른기준|과목",q):
        values=[(r,k,r.get(k)) for r in names for k in keys]
        if all(isinstance(v,int) for _,_,v in values):
            facts={"학점차이":abs(values[0][2]-values[1][2])} if len(values)==2 and "차이" in q else {}
            return Answer(facts,names,keys)
    return None

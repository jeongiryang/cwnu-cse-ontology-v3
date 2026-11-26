"""Keep each rule's applicability and arithmetic together for multi-part questions."""
import re
import unicodedata

from .course_planning import planned
from .distilled import canonical, course_rows
from .distilled_rules import matches, score_answer, score_forecast
from .policies import cited, residual_overlap_policy, residual_overlap_question
from .program_guidance import guidance
from .vocabulary import linked_rules


def tagged_amount(q,label):
    m=re.search(label+r"(?:은|는|이|가|을|를|으로|학점은|학점이|학점|인정학점이|인정학점은)?(?:지금|이미|현재)?(\d{1,3})(?!\d)",q)
    return int(m[1]) if m else None


def stated_balances(question):
    """Bind submitted amounts to their own ledger columns, preserving fractional credits."""
    text=re.sub(r"\s+","",unicodedata.normalize("NFKC",question))
    fields={"general_total_credits":r"교양(?:이수표|이수내역|성적표|인정내역|취득내역)?",
            "graduation_total_credits":r"(?<!교양)(?<!전공)(?:졸업)?(?:총|누적|전체)"}
    values={}
    for field,label in fields.items():
        pattern=(label+r"(?:총)?(?:취득|인정|이수|누계)?(?:학점)?(?:으로|에는|에서|은|는|이|가|을|를|상|에)?"
                 r"(?:지금|현재|이미|딱)?[:=]?(\d{1,3}(?:\.\d+)?)(?!\d|\.\d)(?:학점)?(?!학번|학년|과목|점수)")
        matches={float(m[1]) for m in re.finditer(pattern,text)
                 if not re.search("기준|최소|목표|요구",text[max(0,m.start()-3):m.start()])}
        if len(matches)==1:values[field]=matches.pop()
    return values


def credit_shortfalls(question,track,balances,exemption=None):
    names={"general_total_credits":"교양","graduation_total_credits":"졸업 총학점"}
    results={names[k]:{"인정된 학점":v,"원표 기준":track[k],"부족학점":max(0,track[k]-v)}
             for k,v in balances.items()}
    fields=list(balances)
    if "graduation_total_credits" not in balances and re.search("총학점|총취득학점",canonical(question)):
        results[names["graduation_total_credits"]]={"원표 기준":track["graduation_total_credits"],"계산에 필요한 입력":"인정된 총학점"}
        fields.append("graduation_total_credits")
    facts={"항목별 이수·부족 학점":results}
    if len(balances)==2:
        extra=results["교양"]["부족학점"]
        facts["교양과 졸업총학점에 함께 인정되는 과목을 추가 취득할 경우"]={
            "추가로 인정받을 교양학점":extra,"그 후 교양 부족":0,
            "그 후 총학점 부족":max(0,results["졸업 총학점"]["부족학점"]-extra)}
    if exemption:fields.extend(["credit_recognition","replacement_general_credits_required"])
    return planned(facts,[track,exemption] if exemption else [track],*fields)


def general_credit_amount(question):
    """An earned amount submitted for comparison with the published general-education cap."""
    q=canonical(question)
    if ("교양" not in q or "인정" not in q or re.search("성적표|총취득|잔여|면제|경과|소급|전공과|전공필수|전공선택|전공합계|졸업총|학기|과목|신청|학점차이|비교|대체|기초교양|균형교양|편입|야간|재직|계약학과",q)
            or re.search(r"(?<!\d)(?:20(?:0\d|1\d|2[0-5])|(?:0\d|1\d|2[0-5])\s*학번)",question)):
        return None
    amounts=re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*학점",question)
    if len(amounts)!=1:return None
    earned=re.search(r"교양\s*(?:학점)?\s*(?:이|을|은|에서|으로)?\s*(?:정확히|딱)?\s*"+re.escape(amounts[0])+r"\s*학점",question)
    return float(amounts[0]) if earned else None


def restricted_offerings(knowledge,q):
    if "제한" not in q or not getattr(knowledge,"query_topics",None):return []
    return [r for r in linked_rules(knowledge,"restricted-enrollment","RESTRICTED_OFFERING")
            if canonical(r["course_name"]) in q or r["course_code"].lower() in q]


def score_and_restriction(knowledge,q):
    if selected:=restricted_offerings(knowledge,q):
        values=knowledge.query_topics["restricted-enrollment"]["edge_fields"]["RESTRICTED_OFFERING"]
        conditions={r["course_name"]:{**values[r["id"]],"제한 사유":r["reason"],"학수번호":r["course_code"]}
                    for r in selected}
        return planned({"수강제한근거":conditions},selected,"restricted_department","credits_hours_literal","reason","course_code")
    if re.search("gtelp|지텔프",q):
        topic="english-exemption-scales";rel="EXEMPTION_SCORE"
        rows=[r for r in linked_rules(knowledge,topic,rel) if r["test"]=="G-TELP"]
        values=knowledge.query_topics.get(topic,{}).get("edge_fields",{}).get(rel,{})
        readings=re.findall(r"(?:level|레벨|등급)([23])(?:성적|점수)?(?:이|가|은|는)?(\d{2,3})점|([23])(?:급|등급|레벨)(?:성적|점수)?(?:이|가|은|는)?(\d{2,3})점",q)
        results=[];evidence=[]
        for a,b,c,d in readings:
            level=int(a or c);score=int(b or d)
            row=next((r for r in rows if values[r["id"]]["level"]==level),None)
            if row is None:continue
            limit=values[row["id"]]["minimum_score"]
            results.append({"등급":level,"제시점수":score,"기준점수":limit,"충족":score>=limit,"부족점수":max(0,limit-score)})
            evidence.append(row)
        if results:return planned({"등급별판정":results},evidence,"test","score_literal")
    return None


def marginal_general_course(q):
    return bool("교양" in q and re.search("처음더들|추가이수|새로들",q)
                and re.search("졸업학점|상한|졸업소요학점",q))


def campus_general_credit_bounds(knowledge, q):
    """Keep the common table's qualifications attached to the requested credit bounds."""
    q = q.replace("교양교과목", "교양").replace("교양과목", "교양")
    if ("교양" not in q or re.search("기초|균형|확대|영역|전공|과목|면제|부족|잔여|성적|취득했|이수했|수강했|차이|몇점더", q)
            or re.search("초과|넘[는은긴쳤]|기록|표시|합산|추가|대체|재수강|총취득|졸업총학점|계산|소급|경과", q)):
        return None
    minimum_requested = bool(re.search("최소|최저|하한", q))
    maximum_requested = bool(re.search("최대|상한|한도|어디까지인정", q))
    if not (minimum_requested or maximum_requested):
        return None
    university = getattr(knowledge, "university", None)
    if ((university and any(s.get("college") or s.get("kind") == "단과대학" for s in university.scopes_in(q)))
            or re.search("컴공|컴퓨터공학|예대|예술대|사범|간호|야간|재직|성인학습|계약학과|편입", q)):
        return None
    minimum = next((r for r in matches(knowledge.rules, "CreditThreshold")
                    if r.get("metric") == "general_total_credits" and r.get("exceptions")), None)
    cap = next(iter(matches(knowledge.rules, "CreditRecognitionCap")), None)
    if (minimum_requested and minimum is None) or (maximum_requested and (cap is None or cap.get("arts_credits") is None)):
        return None
    bounds, rows = {}, []
    if minimum_requested:
        bounds["최소 이수학점"] = {"일반": minimum["credits"], "대상별 예외 원문": minimum["exceptions"]}
        rows.append(minimum)
    if maximum_requested:
        bounds["졸업에 인정되는 교양학점 상한"] = {"일반": cap["credits"], "예술대학": cap["arts_credits"]}
        rows.append(cap)
    return planned({"교양 학점 기준과 적용 대상": bounds}, rows, "credits", "arts_credits", "exceptions")


def policy_math(knowledge, question):
    q=canonical(question)
    if score_forecast(question):
        forecast=score_answer(knowledge,q,question)
        if forecast:return forecast
    specific=score_and_restriction(knowledge,q)
    if specific:return specific
    one=course_rows(knowledge,question)
    if len(one)==1 and re.search("과목표에있는지|편성표에있나|과목표에있나|개설목록에있는",q):
        course=one[0]
        return planned({},one,"course_name","course_code","category")
    tracks=matches(knowledge.rules,"CurriculumTrack")
    default=next(r for r in tracks if r['degree_track']=='단일전공')
    selected=[r for r in tracks if r['degree_track'] in q]
    amounts=re.findall(r"(?<!\d)(\d{1,3})\s*학점",question)
    current=not re.search(r"(?:20(?:0\d|1\d|2[0-5]))(?:학년도|학번|년과정)|과거|소급|경과조치",q)
    if current and len(selected)>1 and len(amounts)==1 and re.search("전공총량|전공소계|전공으로인정|전공합계",q) and re.search("더필요|남는전공|부족분",q):
        ordered=sorted(selected,key=lambda r:q.index(r["degree_track"]))
        held=int(amounts[0])

        return planned(dict(부족학점={r['degree_track']:max(0,r['major_total_credits']-held) for r in ordered}),ordered,"major_total_credits","shortfall")
    if current and len(one)==1 and one[0]["category"].endswith("교양") and len(amounts)==1 and marginal_general_course(q):
        cap=next(r for r in knowledge.rules if r["kind"]=="CreditRecognitionCap")
        ceiling=cap["arts_credits"] if "예술대" in q else cap["credits"]
        held=int(amounts[0]);credit=one[0]["credits"]
        extra=min(ceiling,held+credit)-min(ceiling,held)
        return planned(dict(추가인정학점=extra,기존학점=held,상한=ceiling),[cap,*one],"credits","excess_graduation_recognition","marginal_credits")
    track=selected[0] if len(selected)==1 else default
    general=track['general_total_credits']
    if "균형교양" in q and re.search("모두|전부|한영역에만",q) and re.search("영역을다|네영역|4개영역|영역이충족",q):
        groups=linked_rules(knowledge,"degree-credit-targets","BALANCED_THRESHOLD")
        req=next((r for r in groups if r.get("areas")),None)
        if req:
            areas=req["areas"];held=[a for a in areas if canonical(a) in q]
            if len(held)==1:
                missing=[a for a in areas if a not in held]
                return planned(dict(이수영역=held,남은영역=missing),[req],"areas")
    major=tagged_amount(q,"전공");gen=tagged_amount(q,"교양")
    if major is not None and gen is not None and re.search("남는몫|남는학점|둘을빼|두기준을빼",q) and re.search("총|졸업",q):
        limit=track["graduation_total_credits"]
        gap=max(0,limit-gen-major)
        return planned(dict(졸업총학점=limit,교양=gen,전공=major,남는학점=gap),[track],"graduation_total_credits","general_total_credits","major_total_credits")
    if major is not None and gen is not None and re.search("부족분|모자|부족",q):
        g=max(0,general-gen);m=max(0,track['major_total_credits']-major)

        return planned(dict(전공부족학점=m,교양부족학점=g),[track],"major_total_credits","general_total_credits")
    if major is not None and len(selected)==2 and re.search("부족|차이",q):
        needs=[max(0,r['major_total_credits']-major) for r in selected]

        return planned(dict(부족학점=needs,차이=abs(needs[0]-needs[1])),selected,"major_total_credits")
    if gen is not None and re.search("예술대|예대",q) and re.search("컴공|컴퓨터공학|일반대",q) and re.search("차이|비교|각각|나도|컴공도",q):
        cap=matches(knowledge.rules,"CreditRecognitionCap")[0]
        regular=min(gen,cap['credits']);arts=min(gen,cap['arts_credits'])
        return planned(dict(취득학점=gen,컴공인정=regular,예술대인정=arts,차이=abs(regular-arts)),[cap],"credits","arts_credits")
    current=not re.search(r"소급|경과|과거|편입|야간|사범|간호|재직|성인학습|계약학과|면제|20(?:0\d|1\d|2[0-5])|(?<!\d)(?:0\d|1\d|2[0-5])학번",q)
    if current and not one and "교양" in q:
        cap=matches(knowledge.rules,"CreditRecognitionCap")[0]
        arts="예술대" in q;limit=cap["arts_credits"] if arts else cap["credits"]
        earned=general_credit_amount(question)
        if earned is None and gen is None and not amounts:
            common = campus_general_credit_bounds(knowledge, q)
            if common:
                return common
        if earned is not None:
            uni=getattr(knowledge,"university",None)
            colleges={s["college"] for s in uni.scopes_in(q) if s.get("college")} if uni else set()
            if arts:colleges.add("예술대학")
            if "일반" in q:colleges.add("일반")
            limits={"일반":cap["credits"],"예술대학":cap["arts_credits"]}
            groups={"예술대학" if c=="예술대학" else "일반" for c in colleges} or set(limits)
            results={group:{"상한":value,"인정학점":min(earned,value),"초과학점":max(0,earned-value)}
                     for group,value in limits.items() if group in groups}
            return planned({"취득학점":earned,"인정결과":results},[cap],"credits","arts_credits")
        if re.search("상한|한도",q) and not re.search("추가|새로|잔여|기초|균형|최소|최저",q):
            if gen is not None and re.search("초과|넘은|넘친",q) and not re.search("컴공.{0,8}예술대|예술대.{0,8}컴공",q):
                return planned(dict(제시한교양학점=gen,적용한상한=limit,초과학점=max(0,gen-limit)),[cap],"credits","arts_credits")
            if gen is None and arts and re.search("일반|컴공|컴퓨터공학",q) and "차이" in q:
                return planned(dict(일반상한=cap["credits"],예술대상한=cap["arts_credits"],
                                    상한차이학점=cap["arts_credits"]-cap["credits"]),[cap],"credits","arts_credits")
        if (len(selected)==1 and "전공" in q and re.search("전부교양|모두교양|교양(?:으로만|만으로)",q)
                and re.search("전공을전혀|전공없이|전공을안|전공을하나도",q)):
            return planned(dict(제시한전공취득=0,전공최소충족=track["major_total_credits"]==0,
                                교양인정상한=limit),[track,cap],"major_total_credits","general_total_credits","credits")
        if gen is not None and re.search("성적표|총취득|취득총",q) and re.search("졸업.{0,8}인정|졸업.{0,4}잡히|인정상한",q) and not re.search("기초|균형|잔여|비교",q):
            counted=min(gen,limit);excess=gen-counted
            return planned(dict(성적표취득학점=gen,졸업교양인정=counted,초과학점=excess),[cap],"credits","arts_credits")
        if gen is None and "최소" in q and re.search("최대|상한",q) and not arts and not re.search("기초|균형|전공.{0,6}최소",q):
            return planned({},[track,cap],"general_total_credits","credits")
    claimed=[]
    for r in matches(knowledge.rules,"Exemption"):
        test=r['test'];aliases={'TOEIC':r"토익|toeic",'TOEFL':r"토플|toefl(?:ibt)?",'FLEX':r"플렉스|flex"}
        if test not in aliases:continue
        score=re.search(r"(?:"+aliases[test]+r")(?:성적)?(\d{1,3})(?!\d)",q)
        if score:claimed.append((r,int(score[1]),int(re.search(r"\d+",r['score_literal'])[0])))
    if len(claimed)==1 and re.search("면제선|기준.{0,5}넘|몇점(?:모자|부족|초과)",q) and not re.search("교양.{0,5}학점|몇학점",q):
        r,val,limit=claimed[0]
        diff=val-limit

        return planned(dict(성적=val,면제선=limit,부족점수=max(0,limit-val)),[r],'score_literal')
    if len(claimed)>1:
        eligible=[r['test'] for r,v,t in claimed if v>=t]
        return planned(dict(면제선도달시험=eligible),
                       [r for r,_,_ in claimed],"score_literal")
    if re.search("잔여",q) and "교양" in q and re.search("이중|중복|한번더|두번",q):
        remaining=tagged_amount(q,"잔여")
        if remaining is not None:
            return cited(knowledge,["graduation_residual"],[track],dict(인정잔여학점=remaining,잔여부족학점=max(0,track['graduation_remaining_credits']-remaining)))
    if gen is not None and re.search("추가|보태|보탰|더한|보충",q):
        more=re.search(r"(\d{1,3})학점(?:을|이|만큼)?(?:추가|보태|더하|보탰|보충)",q)
        if more:
            total=gen+int(more[1])

            if re.search("교양잔여|확대교양",q):return cited(knowledge,["general_residual"],[track],dict(합계학점=total,교양기준=general,부족학점=max(0,general-total)))
            return planned(dict(합계학점=total,부족학점=max(0,general-total)),[track],"general_total_credits")
    english=bool("면제" in q and re.search("영어|토익|토플|텝스|지텔프|toeic|toefl|teps|gtelp|opic|flex",q))
    exams=re.search("토익|토플|텝스|지텔프|toeic|toefl|teps|gtelp|opic|flex",q)
    credited=re.search("학점(?:을|이)?(?:자동|넣|부여|인정)|학점.{0,12}자동(?:인정|부여|산입)|자동.{0,5}학점|자동적립|학점을주는",q)
    exempt=english or (exams and re.search("기준.{0,4}넘|안들어도|면제기준",q))
    current_scope=not re.search(r"20(?:0\d|1\d|2[0-5])|(?<!\d)(?:0\d|1\d|2[0-5])학번|편입|소급|과거|경과|간호|사범|성인학습|재직자",q)
    if current_scope and not exempt and re.search("부족|모자|더필요",q) and not re.search("면제|추가이수|예상|친구|비교|초과|편입",q):
        balances=stated_balances(question)
        if len(balances)==2:return credit_shortfalls(question,track,balances)
    if current_scope and exempt and credited and not stated_balances(question) and not re.search(r"\d+점|각각|부족분|몇점|신청방법|구비서류",q):
        clause=next((r for r in knowledge.rules if r.get("kind")=="Exemption" and r.get("credit_recognition") is False and r.get("replacement_general_credits_required")),None)
        if clause:
            return planned({},[track,clause],"credit_recognition","replacement_general_credits_required","general_total_credits")
    if "대학영어" in q and len(selected)==1 and re.search("졸업.{0,6}총학점|졸업최소|총학점목표",q) and re.search("목표|기준|최소",q) and re.search("내려가|줄어|낮아|감소",q) and current_scope:
        return planned({},[track,*one],"graduation_total_credits")
    explicit_years=re.findall(r"(?<!\d)(\d{2}|(?:19|20)\d{2})(?=학번|학년도|년교육과정)",q) if english else []
    if english and all(y in ("26","2026") for y in explicit_years) and "교양" in q and re.search("부족|모자|남|더들|더필요|맞아요|맞나요|계산|충족|채운|채웠",q) and not re.search("편입|예외|사범|간호|야간|계약학과|재직|성인학습|소급|상한|과거",q):
        balances=stated_balances(question)
        if balances:
            rows=[r for r in linked_rules(knowledge,"english-exemption-scales","EXEMPTION_SCORE") if r.get("replacement_general_credits_required")]
            if rows:
                return credit_shortfalls(question,track,balances,rows[0])
    if gen is not None and re.search("일반|컴공",q) and re.search("최소|모자|부족|더필요",q) and re.search("직장|재직|성인",q):
        exceptions=matches(knowledge.rules,'RequirementException')
        return planned(dict(교양부족학점=max(0,general-gen)),[track]+exceptions,"scope","general_total_credits")
    if gen is not None and re.search("일반|컴공",q) and re.search("최소|모자|부족",q) and not re.search("잔여|상한|면제|영역|기초|균형",q):
        return planned(dict(교양부족학점=max(0,general-gen)),[track],"general_total_credits")
    if "심층상담" in q and re.search("한번더|다음학기에도|또받|다시받",q):
        course=next(r for r in knowledge.courses if r['course_name']=='심층상담')
        have=tagged_amount(q,"총학점")
        facts={"재이수시추가학점":course["credits"]}
        if have is not None:
            facts.update(현재이수학점=have,부족학점=max(0,track["graduation_total_credits"]-have))
        return cited(knowledge,["counseling"],[track,course],facts)
    if not one and "균형교양" in q and re.search("최소|최저",q) and re.search("몇학점|학점요",q) and not re.search("예외|면제|재직|과거|편입|야간",q):
        return planned({},[track],"balanced_credits")
    return None


def joined_policies(knowledge,question):
    q=canonical(question)
    program=guidance(knowledge,question,q)
    if program:return program
    exceptions=matches(knowledge.rules,"RequirementException")
    if residual_overlap_question(q):return residual_overlap_policy(knowledge,question)
    if "균형교양" in q and re.search("네영역|4개영역|4영역",q) and re.search("각각하나|한과목씩|각각한과목",q) and re.search("총|합계",q) and not re.search("편입|소급|예외",q):
        taken=re.search(r"(?:총|합계)(?:가|는)?(\d{1,2})학점",q)
        group=next((r for r in knowledge.rules if r["kind"]=="RequirementCreditGroup" and r.get("credit_role")=="required" and "균형교양" in r.get("categories",[])),None)
        if taken and group:
            need=max(0,group["credits"]-int(taken[1]))
            return planned(dict(영역별과목수충족=True,부족학점=need),[group],"areas","credits")
    if re.search("개설과목수|편성과목수",q) and "계절수업" in q and re.search("합계|포함|들어가",q):
        row=next((r for r in knowledge.rules if r["kind"]=="TableAggregate" and r["name"]=="개설 과목수"),None)
        if row:
            counts={k:v for k,v,_ in knowledge.aggregates.get(row["id"],[])}
            if "계절수업" in counts and "합계" in counts:
                return planned(dict(편성과목수=counts),[row],"offering_terms","total_count")
    if re.search("과목명|수업이름|과목이름",q) and re.search("두줄|별도학점|중복인정|두번인정",q):
        return cited(knowledge,["retake"],facts={})
    if re.search("다른대학|타대학",q) and "편입" in q and re.search("이름이같|같은과목|과목명이같",q):
        return cited(knowledge,["returning","separate"],facts={})
    if re.search("졸업장|졸업시점|졸업연도",q) and re.search("학번|교육과정",q) and re.search("선택|자동|적용",q):
        return cited(knowledge,["cohort","readmission"],facts={})
    if "편입" in q and re.search("전공필수.*면제|일반신입생.*영역|균형교양.*0과목",q):
        bal=next(r for r in knowledge.rules if r['kind']=='RequirementCreditGroup' and r.get('credit_role')=='required' and '균형교양' in r.get('categories',[]))

        facts={"편입생교양이수의무":False,"일반신입생필요영역수":len(bal["areas"]),
               "일반신입생균형교양학점":bal["credits"]}
        per_area=re.search(r"영역별\s*(?:각\s*)?(\d+)과목",bal.get("method",""))
        if per_area:facts["일반신입생영역별최소과목수"]=int(per_area[1])
        if "전공필수" in q:facts["교양면제로전공필수도면제"]=False
        return cited(knowledge,["exceptions","balanced"],exceptions+[bal],facts)
    if "복학" in q and re.search("졸업|경과",q) and re.search("수강|과목을고|편성표",q):
        return cited(knowledge,["returning","enrollment"],facts={})
    if "재입학" in q and re.search("재수강|다시들|두배",q):return cited(knowledge,["retake","readmission"])
    if re.search("재수강|다시이수",q) and re.search("두번|두배|두차례",q):
        val=re.findall(r"(?<!\d)(\d{1,2})학점",q)
        if val and len(set(val))==1:
            return cited(knowledge,["retake"],facts=dict(중복제외인정학점=val[0]))
    if "부전공" in q and re.search("학년|학기",q) and ("※" in question or "필수표시" in q):
        return cited(knowledge,["minor"],facts={})
    if re.search("자유선택|잔여학점",q) and "균형교양" in q and re.search("빈영역|남은영역|없는영역",q):
        group=next(r for r in knowledge.rules if r['kind']=='RequirementCreditGroup' and '균형교양' in r.get('categories',[]) and r.get('credit_role')=='required')
        return cited(knowledge,["balanced"],[group],facts={})
    if "같은영역" in q and re.search("옮겨|다른영역에|다른영역으로",q):
        vals=[int(v) for v in re.findall(r"(\d{1,2})학점",q)]
        if len(vals)==2 and re.search('둘다|두과목',q):
            return cited(knowledge,["balanced"],facts=dict(피연산자=vals,합계학점=sum(vals),인정영역수=1))
    if re.search("0학점|영학점|학점0",q) and (re.search("필수|전공필수",q) or re.search("지워|삭제|뺐",q)):
        zero=[r for r in knowledge.courses if r['category']=='전공필수' and r['credits']==0]
        named=[r for r in zero if canonical(r['course_name']) in q]
        if named and re.search("다른0학점|나머지.*과목",q):
            other=[r for r in zero if r not in named]
            return cited(knowledge,["required_substitution"],zero,facts=dict(남은영학점필수=[r['course_name'] for r in other]))
        if named and re.search("지워|삭제|뺐",q):
            omitted={r["course_code"]:r for r in named}
            facts={"기록에서 빠지는 전공필수 과목":[r["course_name"] for r in omitted.values()],
                   "누락되는 필수과목 수":len(omitted),"취득학점변화":-sum(r["credits"] for r in omitted.values())}
            return planned(facts,named,'credits','category')
    if "대체" in q and "다른대학" in q:
        return cited(knowledge,["separate","required_substitution"],facts={})
    return None

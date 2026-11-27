"""Resolve the applicability of published interview policies before projecting PDF columns."""
import re

from .distilled import Answer, canonical, course_rows
from .distilled_rules import balanced_distribution
from .course_planning import area_plan


def cited(knowledge, keys, rows=(), facts=None, fields=()):
    selected=[knowledge.interview_policies[key] for key in keys]
    evidence={"조교 규정":[r["text"] for r in selected], **(facts or {})}
    refs=tuple(dict.fromkeys(ref for row in selected for ref in row["references"]))
    return Answer(evidence, list(rows), list(fields), route="policy", interview_ids=refs, policy_keys=tuple(keys))


def linked_course_substitution(knowledge, question, subjects):
    """Link a proposed replacement to both offerings and the department's interview rule."""
    from .audit_scope import CSE
    from .retrieval import norm

    q = canonical(question)
    if not re.search("대체|대신|갈음|바꿔이수|바꾸어이수", q):
        return None
    if (subjects and set(subjects) != {CSE}) or "required_substitution" not in knowledge.interview_policies:
        return None
    rows = course_rows(knowledge, question)
    if len(rows) != 2 or not any(r["category"] == "전공필수" for r in rows):
        return None
    university = knowledge.university
    shared = None
    for row in rows:
        code = row["course_code"]
        ids = (university.by_code.get(code, ()) if code.lower() in q else
               university.by_name.get(norm(row["course_name"]), ()))
        departments = {university.units[key]["department"] for key in ids
                       if university.units[key]["chapter"] == "전공 교육과정"}
        shared = departments if shared is None else shared & departments
    if CSE not in shared or not subjects and shared != {CSE}:
        return None
    return cited(knowledge, ["required_substitution"], rows,
                 {"원문상과목간대체승인근거": False}, ["course_name","course_code","category"])


def course_frequency_policy(knowledge, question):
    ask = canonical(question.rsplit(" / ",1)[-1])
    if not re.search("몇번|몇회|몇차례|한번|횟수|매학기|학기마다|최소.{0,12}번|회이상", ask):
        return None
    if re.search(r"경과|소급|과거|20(?:0\d|1\d|2[0-4])", ask):
        return None
    policy = knowledge.interview_policies.get("counseling")
    if not policy:
        return None
    focus=question.rsplit(" / ",1)[-1]
    rows=course_rows(knowledge,focus)
    if not rows and focus!=question:rows=course_rows(knowledge,question)
    if not rows or any(r["course_name"] not in policy["text"] for r in rows):
        return None
    return cited(knowledge, ["counseling"], rows, fields=["course_name","course_code","credits","category"])


def residual_overlap_question(q):
    """Whether a normalized request asks to allocate the same credits to both balances."""
    return ("교양잔여" in q and "졸업잔여" in q and
            bool(re.search("같은학점|동일학점|또표시|중복|두번|동시에|이미센",q)))


def residual_overlap_policy(knowledge,question):
    from .audit_scope import CSE
    from .context_resolution import departments
    scope=departments(knowledge,question)
    if scope and scope!=[CSE]:return None
    keys=["general_residual","graduation_residual"]
    rules=[knowledge.interview_policies[key]["text"] for key in keys]
    return cited(knowledge,keys,facts={"잔여학점 배분의 적용 학과":CSE,
                 "교양 잔여로 쓰려는 수업의 영역 규정":rules[0],"이미 산입한 학점을 졸업 잔여로 쓰는 규정":rules[1]})


def general_residual_rule_requested(question):
    q=canonical(question)
    return residual_overlap_question(q) or bool(re.search("교양잔여|남은교양",q) and re.search(
        "확대|균형|기초교양|어느영역|어떤영역|어느교양|영역제한",q))


def residual_rule_requested(question):
    q=canonical(question)
    return residual_overlap_question(q) or bool(re.search("졸업잔여|졸업.*남은학점",q) and re.search(
        "자유선택|(?:어떤|어느|무슨)영역|중복|두번|무슨과목|이미센.*동시|동시에잡",q))


def with_record_policy(knowledge,question,result):
    """Keep the transcript rule with the graduation cap and any calculated amounts."""
    q=canonical(question)
    if ("교양" not in q or not re.search("초과|상한|한도|넘(?:은|는|긴|친|었)",q)
            or not re.search("총취득|누적학점|성적표|성적증명|성적에|총학점에|기록|표시",q)):
        return result
    cap=[r for r in knowledge.rules if r["kind"]=="CreditRecognitionCap"]
    if not cap:return result
    policy=cited(knowledge,["general_cap_record"],cap,fields=["credits","arts_credits"])
    if result is None:return policy
    facts={**result.facts,"조교 규정":list(dict.fromkeys([*result.facts.get("조교 규정",[]),*policy.facts["조교 규정"]]))}
    rows={r["id"]:r for r in [*result.rows,*cap]}
    return Answer(facts,list(rows.values()),list(dict.fromkeys([*result.fields,*policy.fields])),
                  route=result.route,interview_ids=tuple(dict.fromkeys([*result.interview_ids,*policy.interview_ids])),
                  policy_keys=tuple(dict.fromkeys([*result.policy_keys,*policy.policy_keys])))


def specific_policy(knowledge,question):
    q=canonical(question)
    rules=knowledge.rules
    if residual_overlap_question(q):return residual_overlap_policy(knowledge,question)
    if (re.search("대학영어|공인영어|글로벌의사소통",q) and "면제" in q
            and re.search("그과목학점|학점(?:도|이|을)?(?:자동|인정|취득|받|얻|생기)|면제자체.{0,8}학점",q)
            and not re.search(r"몇점|토익|toeic|toefl|teps|flex|점수기준|\d+점|총학점|최소|부족|편입|모자|다른교양",q)):
        waivers=[r for r in rules if r["kind"]=="ExemptionCondition" and "학점인정이아니" in canonical(r["text"])]
        if waivers:
            return Answer({},waivers,["text"],route="policy")
    if re.search("균형교양|균교", q) and re.search("편입|야간|재직|성인학습|계약학과|간호|사범", q):
        # The area table describes ordinary entrants. Resolve the named exception first.
        return applicability(knowledge, question)
    if (re.search("균형교양|균교",q) and re.search("최소|이수량|몇학점|학점기준",q)
            and not re.search(r"경과|편입|야간|재직|면제|들었|이수했|부족|남았|과목|각각|영역|대체|기초교양|확대교양|교양합계|상한|인정|졸업|전공|학기|잔여|\d+(?:학점|점)",q)):
        group=next((r for r in rules if r["kind"]=="RequirementCreditGroup" and r.get("credit_role")=="required"
                    and r.get("categories")==["균형교양"]),None)
        if group:
            exceptions=[r for r in rules if r["kind"]=="RequirementException" and "영역별" in r["text"]]
            return cited(knowledge,["balanced"],[group,*exceptions],{"일반 균형교양 최소학점":group["credits"]},["areas","credits"])
    if re.search("균형교양|균교",q) and "영역" in q:
        if re.search("몇영역|몇개영역|몇개의영역|영역수|몇개나남",q):
            courses=course_rows(knowledge,question)
            titles={canonical(r["course_name"]) for r in courses}
            quoted={canonical(title) for title in re.findall(r"[『「‘“]([^』」’”]+)[』」’”]",question)}
            if (courses and quoted<=titles and all(r.get("category")=="균형교양" and r.get("area") for r in courses)
                    and not re.search("면제|특례|학점합계|학수번호|시수",q)):
                coverage=area_plan(knowledge,courses,q)
                if coverage:return coverage
        areas=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="균형교양"]
        absent=[]
        for row in areas:
            name=re.escape(canonical(row["area"]))
            if re.search(name+r"(?:영역|교과목|과목|수업|을|를|이|가|은|는|에서|의)*(?:하나도|한개도)?(?:없|안들|못들|미이수|이수하지않|듣지않)",q):
                absent.append(row["area"])
        group=next((r for r in rules if r["kind"]=="RequirementCreditGroup" and r.get("credit_role")=="required" and "균형교양" in r.get("categories",[])),None)
        if group and absent and not re.search("없지(?:는)?않|없진않|없는(?:건|것은)아니|졸업판정|자유선택",q):
            exceptions=[r for r in rules if r["kind"]=="RequirementException" and "영역별" in r["text"]]
            facts={"일반 기준 필수 영역":group["areas"],"일반 기준 총학점":group["credits"],"질문에서 과목이 없다고 한 영역":absent}
            taken=re.search(r"(?:균형\s*교양|균교)\s*(?:에서|은|는|을|를)?\s*(\d+(?:\.\d+)?)\s*학점\s*(?:을|만|은|는|까지)?\s*(?:채웠|들었|이수했|취득했|모았)",question)
            if taken:
                earned=float(taken[1])
                facts["질문에서 제시한 이수학점"]=earned
                facts["일반 기준 총학점 충족"]=earned>=group["credits"]
            return cited(knowledge,["balanced"],[*areas,group,*exceptions],facts,["area","method","credits"])
    if re.search("균형교양|균교",q) and "자유선택" in q and "영역" in q:
        areas=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="균형교양"]
        return cited(knowledge,["balanced","graduation_residual"],areas,{"자유선택학점으로미이수영역대체가능":False,
                     "영역충족조건":"해당 영역에 편성된 과목 이수"},["area","method"])
    if re.search("균형교양|균교",q) and re.search('각각|각영역|영역마다|영역별|네영역|4개영역',q):
        areas=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="균형교양"]
        if not re.search("편입|야간|재직|면제|특례",q):
            group=next((r for r in rules if r["kind"]=="RequirementCreditGroup" and r.get("credit_role")=="required"
                        and r.get("categories")==["균형교양"]),None)
            if group and (counts:=balanced_distribution(q,set(group["areas"]),group["credits"])):
                return cited(knowledge,["balanced"],[*areas,group],counts,["area","method","credits"])
        if areas:
            return cited(knowledge,["balanced"],areas,{"영역별이수방법":{r["area"]:r["text"] for r in areas}},["area","method"])
    if re.search("편입|다른대학|타대학",q) and re.search("같은과목|같은이름|이름이같|이름만|과목명일치",q) and re.search("인정|대체",q):
        return cited(knowledge,["required_substitution"],facts={"공식개별인정자료제출":False,"과목명만으로인정확정가능":False,"확인사항":["대학의 공식 인정과목","인정 이수구분"]})
    return None


def applicability(knowledge, question):
    # Interview headings can supply the subject without being the operation the student asks for.
    q = canonical(question)
    explicit = re.sub(r"^\s*\[[^\]]+\]\s*", "", question)
    ask = canonical(explicit.rsplit(" / ", 1)[-1])
    rules = knowledge.rules
    transitions = [r for r in rules if r["kind"] == "TransitionProvision"]
    exceptions = [r for r in rules if r["kind"] == "RequirementException" and "편입" in r["text"]]
    curriculum = bool(re.search("교육과정|학번|졸업요건|졸업기준|적용과정|커리큘럼", q))
    if "복학" in q and "재입학" in q and re.search("과정|연도|학번",ask):
        return cited(knowledge,["returning","readmission"])
    if re.search("전과|편입",q) and re.search("적용|누가|사례|학번|교육과정",q):
        text=knowledge.interview_policies["cohort"]["text"]
        source=re.search(r"(20\d{2})\s*교육과정은\s*(20\d{2})학번과\s*(20\d{2})년에\s*(\d)학년",text)
        stated={int(y) if len(y)==4 else 2000+int(y) for y in re.findall(r"(?<!\d)(20\d{2}|\d{2})(?=년)",q)}
        if source:
            edition,fresh,transfer,grade=map(int,source.groups())
            if transfer in stated and str(grade)+"학년" in q:
                facts={"조교의적용사례":{"전과·편입연도":transfer,"당시학년":grade,"적용교육과정연도":edition},
                       "같은교육과정의일반신입학번":fresh}
                if re.search("신입|1학년으로|처음들어",q):facts["전과편입연도의신입학도같은사례"]=transfer==fresh
                return cited(knowledge,["cohort"],facts=facts)
    if re.search("없어진|없어지|폐지|사라진|사라지",q) and re.search("대체|다른수업|다른과목",q):
        if re.search("별도.{0,5}문서|문서.{0,5}따로",ask):
            return cited(knowledge,["replacements"],facts={"별도문서존재여부":"원자료에 명시 없음"})
        if "전공필수" in q:return cited(knowledge,["replacements","required_substitution"])
        if not course_rows(knowledge,explicit) and re.search("확인|조회|찾아|어떻게",ask):
            return cited(knowledge,["replacements"])
    if frequency := course_frequency_policy(knowledge, question):
        return frequency
    if "상담" in q and re.search("횟수|몇번|매학기",q) and re.search(r"(?:2026|26학번)|현재",q) and not re.search(r"20(?:0\d|1\d|2[0-4])",q):
        return cited(knowledge,["counseling"])
    if "직장" in q and re.search("일반컴공|컴공일반|일반컴퓨터공학",q) and "교양" in q and not re.search(r"20(?:0\d|1\d|2[0-5])",q):
        track=next(r for r in rules if r["kind"]=="CurriculumTrack" and r["degree_track"]=="단일전공")
        return cited(knowledge,["exceptions"],[track],dict(교양최소학점=track['general_total_credits']))
    # A student's graduation cohort and the term used to look up an offering are separate scopes.
    term_table = re.search("편성표|개설표|과목표|개설목록|수강목록", ask)
    attending = re.search("이수|수강|듣|들으|들을|수업|개설", ask)
    if (term_table and attending and re.search("어느학기|어떤학기|이번학기|수강학기|예전학번|이전학번|과거학번",ask)
            and (re.search("학번|복학|입학|교육과정적용",ask) or not course_rows(knowledge,explicit))):
        return cited(knowledge,["enrollment"])
    if re.search("재입학",q) and re.search("과정|학번|졸업요건",ask):
        return cited(knowledge,["readmission"])
    if curriculum:
        if re.search("복학|복학생", ask) and not re.search("수강신청일|등록금", ask):
            return cited(knowledge,["returning"])
        if "재입학" in q or re.search("선택적용|골라|바꿀|변경.*선택|선택.*교육과정", q):
            return cited(knowledge,["readmission"])
        if "확정" in ask or "최종본" in ask:
            return cited(knowledge,["final"])
        if re.search("전과|편입", q) and re.search("적용|같은|졸업요건|어느.*과정", ask):
            return cited(knowledge,["returning","cohort"], exceptions,
                         {})
        if re.search("이전|기존|예전|옛|과거", q) and "과목" in ask and re.search("이수|수강|들을", ask):
            return cited(knowledge,["enrollment"])
        if "재학생" in ask and re.search("적용|바뀌|전환", ask):
            return cited(knowledge,["continuing","readmission"])
        if re.search("적용대상|누구에게적용|누가적용|누가대상", ask) and "2026" in q:
            return cited(knowledge,["cohort"])
        if re.search("2025|25학번",q) and re.search("졸업요건|졸업기준|전체요건",ask):
            return cited(knowledge,["continuing"], transitions,
                         {})
    if re.search("폐지|폐강|없어진|사라진", q) and re.search("대체|동일교과", q):
        return cited(knowledge,["replacements"])
    if all(word in ask for word in ("대체","경과","예외")):
        if re.search("규정이?있|규정.{0,4}존재",ask):
            clause=next((r for r in rules if r["kind"]=="TransitionClause"),None)
            rows=([clause] if clause else [])+exceptions[:1]
            facts={"규정유무":True,"확인할적용조건":["교육과정 연도","조항별 적용 대상"]}
            return cited(knowledge,["separate"],rows,facts)
        return cited(knowledge,["separate"], transitions)
    if "2026" in q and "경과조치" in ask and not re.search("과목|이전|기존|다른학번",ask):
        return cited(knowledge,["transitions"], transitions)
    if re.search("소급",ask) and "2026" in ask and re.search("기존|이전|옛",ask):
        return cited(knowledge,["transitions"], transitions)
    if re.search("중복|재수강|다시수강|재이수|동일교과", ask) and re.search("재수강|동일교과|재이수|다시수강",ask):
        return cited(knowledge,["required_retake"] if "전공필수" in q else ["retake"])
    if "부전공" in q and (re.search("필수표시|부전공필수|부전공별도표시|컴퓨터공학부전공|부전공학생|부전공하는",q) or "※" in question) and "로드맵" not in q:
        flagged = [c for c in knowledge.courses if c.get("minor_required")]
        if re.search("단일전공|대체|의무|반드시|모두|전부|별도의미|꼭",ask) and not re.search("표시가있는지|표시여부",ask):
            return cited(knowledge,["minor"], flagged)
        if re.search("목록|이름|코드|번호|세과목|3개|어떤과목|어느과목",ask) and not course_rows(knowledge,explicit.rsplit(" / ",1)[-1]):
            return Answer({},
                          flagged, ["minor_required","course_name","course_code"],route="policy")
    if re.search("대체|대신|바꿔이수|바꾸어이수", ask) and ("전공필수" in q or "졸업논문" in q or ("필수" in ask and not re.search("부전공|교양|선수",ask))):
        required = [c for c in course_rows(knowledge,question) if c["category"]=="전공필수"]
        if required or "전공필수" in q:
            rows = course_rows(knowledge,question)

            return cited(knowledge,["required_substitution"], rows, dict(원문상과목간대체승인근거=False))
    if general_residual_rule_requested(question):
        policy=knowledge.interview_policies["general_residual"]["text"]
        categories={row["category"] for row in knowledge.courses if row.get("category") and row["category"] in policy}
        areas=sorted(categories,key=policy.index)
        groups=[r for r in rules if r["kind"]=="RequirementCreditGroup" and r.get("credit_role")=="optional"
                and areas and set(r.get("categories",[]))==set(areas)]
        facts={"교양 잔여 이수를 허용하는 구분":areas} if areas else {}
        if len(groups)==1 and isinstance(groups[0].get("credits"),(int,float)):
            facts["교양 잔여 공유 학점"]=groups[0]["credits"]
        named=[area for area in areas if canonical(area) in ask]
        if named:facts["질문한 교양 구분"]=named
        return cited(knowledge,["general_residual"],groups,facts)
    if residual_rule_requested(question):
        return cited(knowledge,["graduation_residual"])
    groups=[term for term,pattern in (("사범","사범계열|사범대학"),("간호","간호학과"),("야간","야간학과"),
            ("성인학습자","성인학습자(?:관련)?학과"),("재직자","재직자(?:관련)?학과"),("계약학과","계약학과"))
            if re.search(pattern,ask)]
    if (groups and "편입" not in ask and re.search("교양|균교|영역.{0,3}최소",q) and re.search("최소|면제|제외|의무|영역",ask)
            and not re.search("상한|20(?:0\\d|1\\d|2[0-5])|과거교육과정",ask)):
        minimum=next(r for r in rules if r["kind"]=="RequirementException" and re.search(r"최소\s*\d+학점",r["text"]))
        credits=int(re.search(r"최소\s*(\d+)학점",minimum["text"])[1])
        scope={}
        for group in groups:
            if group not in minimum["text"]:continue
            exempt=any(group in clause["text"].split("적용 제외")[0] for clause in exceptions)
            scope[group]={"교양최소학점":credits,"영역별최소적용제외":exempt}
        if scope:return Answer({"학과별적용":scope},[minimum]+exceptions,["minimum","area_exception"],route="policy")
    if ("편입" in q and re.search("교양|균교|네영역|4영역|네개영역",q)
            and re.search("면제|예외|제외|의무|필수|안들|적용|채워|이수해야|들어야|다듣",ask)
            and (transfer_rules := [r for r in exceptions if re.search(r"편입생은\s*교양\s*이수\s*의무\s*없",r["text"])])):
        regular = re.search("일반(?:학생|신입생|입학생)|신입생|신입학|일반입학|정상입학", ask)
        if regular and "균형" in ask:
            areas = [r for r in rules if r["kind"] == "Requirement" and r.get("category") == "균형교양"]

            return Answer(dict(편입생교양의무=False,일반신입생필요영역수=len(areas)),
                          transfer_rules + areas, ["area", "method"], route="policy",
                          interview_ids=tuple(dict.fromkeys(knowledge.interview_policies["exceptions"]["references"] + knowledge.interview_policies["balanced"]["references"])),
                          policy_keys=("exceptions","balanced"))
        facts={"편입생교양이수의무":False}
        if re.search("재직자|성인학습자",ask):
            policy=knowledge.interview_policies["exceptions"]["text"]
            facts["예외대상범위"]="재직자·성인학습자 관련 학과"
            if "컴퓨터공학과에는 해당하지 않습니다" in policy:facts["컴퓨터공학과의재직개인자동면제"]=False
        return cited(knowledge,["exceptions"],transfer_rules,facts)
    if re.search("겹쳐|겹치|중복|동시|양쪽|둘다|두영역",ask):
        areas=[r for r in rules if r["kind"]=="Requirement" and r.get("category")=="균형교양"]
        mentioned=[r for r in areas if canonical(r["area"]) in ask]
        evidence=[c for c in course_rows(knowledge,explicit) if c.get("category")=="균형교양"]
        single=re.search("한과목|한수업|같은과목|같은수업|한강의|하나의과목|한번",ask) or len(evidence)==1
        if single and ("균형" in q or len(mentioned)>=2) and not re.search("학점.*부족|합계|영역마다.*씩",ask):
            facts={'조교 규정':[knowledge.interview_policies['balanced']['text']],'한과목인정영역수':1}
            if evidence:facts["지목한과목의영역"]=[{"학수번호":r["course_code"],"과목":r["course_name"],"영역":r["area"]} for r in evidence]
            return Answer(facts,areas+evidence,["area","method"],route="policy",
                          interview_ids=tuple(knowledge.interview_policies["balanced"]["references"]),policy_keys=("balanced",))
    if re.search("균형교양|균형.*영역|균형을네영역",q) and re.search("두영역|동시|한과목이|3학점이아니|1학점|2학점짜리",ask) and not re.search("씩|부족|합계",ask):
        groups=[r for r in rules if r["kind"]=="RequirementCreditGroup" and r["name"].startswith("균형교양")]
        return cited(knowledge,["balanced"],groups,dict(균형교양학점=groups[0]['credits']) if groups else {})
    return None

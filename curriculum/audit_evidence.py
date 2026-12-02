"""Match ledger outcomes to the actual course offering before explaining a missing subject."""
import re
from .distilled import canonical, course_rows
from .personal_courses import CLAUSES, course_entries
from .retrieval import explicit_title_spans, norm
from .transcript import decision_facts, foundation_choices, ledger_values
from .query_trace import run
from .ledger_query_values import submission_measures
from .university_graph import DOC


def certification_sources(knowledge, excerpt, original):
    """Cite the graduation policy and the matching physical pages for the CSE calculation."""
    with knowledge.session() as session:
        rows = run(session, """
            MATCH (s:SourcePage)-[:EXCERPT_OF]->(p:UniversityPage)
            WHERE s.excerpt_page IN $excerpt
            RETURN p.id AS id, p.physical AS page, 'coursework' AS role
            UNION
            MATCH (:UniversityDoc {id:$doc})-[:HAS_CHAPTER]->(:UniversityChapter)-[:HAS_PAGE]->(p:UniversityPage)
            WHERE p.physical IN $original
            RETURN p.id AS id, p.physical AS page, 'certification' AS role
        """, excerpt=excerpt, original=original, doc=DOC)
        return [dict(row) for row in rows]


def cited_audit_sources(retrieved, answer):
    """Keep the certification regulation only when the streamed answer uses it."""
    explains_certification = bool(re.search(r"졸업(?:자격)?인증|인증(?:제|요건|기준|여부|결과|충족|은|을|이|항목)", norm(answer)))
    selected = {}
    for row in retrieved:
        if row["role"] == "coursework" or explains_certification:
            selected[row["id"]] = {"id":row["id"], "page":row["page"]}
    return list(selected.values())


def missing_title_offerings(question, ledger, offerings):
    """Narrow a complete record's missing-title lookup without dropping a requested total or decision."""
    if not ledger.get("record_complete") or ledger.get("issues"):
        return []
    q=norm(question)
    if not (re.search("필수|전필",q) and re.search("빠[지진졌져]|누락|미이수|못들",q) and
            re.search("과목명|과목이름|어떤과목|어느과목|무슨과목|과목.{0,5}(?:뭐|무엇)|필수(?:하나|한과목)?(?:는|가)?(?:뭐|무엇)",q)):
        return []
    focus=re.sub(r"(?:전체|총|취득|이수)?학점(?:과|은|을)?(?:별개로|말고|상관없이)","",q)
    if (len(re.findall(r"[?？]",question.strip().rstrip("?？")))>0 or
            re.search(r"몇학점|얼마|몇과목|몇개|왜|이유|시수|부족분|판정|졸업인증|인정여부|"
                      r"(?:총|전공|교양|인정|취득)학점(?:은|도|을)?(?:각각|몇|알려)|학점(?:도|과함께)|"
                      r"확정|졸업가능|총합|잔여|부족학점|제외사유|인정학점|성적등급",focus)):
        return []
    missing=next((r.get("missing_items",[]) for r in ledger.get("rules",[]) if r["key"]=="required_courses"),[])
    names={norm(n) for n in missing}
    matched=[r for r in offerings if r.get("category")=="전공필수" and norm(r["course_name"]) in names]
    return matched if names and len(matched)==len(names) and {norm(r["course_name"]) for r in matched}==names else []


def requested_ledger_summary(question, ledger):
    """Resolve independently requested file totals and outcomes against the same uploaded ledger."""
    q=norm(question)
    rules={r["key"]:r for r in ledger.get("rules",())}
    total=rules.get("total",{}).get("earned")
    asks_total=re.search(r"(?:인정|집계|취득|총)(?:된)?(?:총량|총?학점)|학점(?:의)?(?:합계|합산|총합)|(?:인정(?:되는|된)?|취득한)?전체학점|총(?:인정)?학점|셀수있는학점",q)
    coursework=re.search(r"(?:학점과?과목|학점·과목|이수)(?:요건|기준)|졸업(?:요건|이|을)?(?:을|까지|도)?확정|이수요건판정",q)
    certification=re.search(r"졸업(?:자격)?인증|인증(?:의)?(?:공식|처리|확인상태)|졸업(?:이|도|이이미)?확정",q)
    if total is None or not asks_total or not (coursework or certification):return None
    # Detailed grades, exceptions and per-course calculations need their own full packets.
    if re.search(r"가정|가상|만약|가산|면제|재수강|중복|왜|사유|차이|부족학점|학수번호|영문명|시수|등급별|"
                 r"교양.{0,8}(?:합|몇학점)|전공선택.{0,12}(?:알려|인가|구분|학점)|영역.{0,8}(?:어디|무엇|어떤)",q):
        return None
    states=decision_facts(ledger)
    summary={"파일에서 확인된 총 인정학점":total,"전체 내역 제출":bool(ledger.get("record_complete"))}
    if coursework:summary["학점·과목 이수요건"]=states["학점·과목 이수요건"]
    if certification:summary["졸업인증"]=states["졸업인증"]
    if re.search(r"(?:전필|필수|0학점)",q) and re.search(r"못들|빠뜨|누락|미이수|빠[지진져졌]",q):
        summary["파일에서 확인되지 않은 전공필수"]=rules.get("required_courses",{}).get("missing_items",[])
    return {"파일에서 질문한 판정 항목":summary},[],list(summary)


def audit_packet(knowledge, claims, ledger, question, file_lookup=None):
    if summary:=claims.get("파일에서 질문한 판정 항목"):
        names={norm(name) for name in summary.get("파일에서 확인되지 않은 전공필수",[])}
        records=[c for c in knowledge.courses if c.get("category")=="전공필수" and norm(c["course_name"]) in names]
        if "이수구분" in norm(question):
            extra,matched=compound_ledger_fields(knowledge,question,ledger)
            fields=extra.get("질문한 과목별 값",{})
            if fields:
                summary={**summary,"요청한 과목별 편성값":fields}
                records.extend(row for row in matched if row["course_name"] in fields and row not in records)
            else:
                summary={**summary,"편성행 확인에 필요한 정보":"과목명 또는 학수번호"}
        return {**claims,"파일에서 질문한 판정 항목":summary,
                **({"졸업인증":summary["졸업인증"]} if "졸업인증" in summary else {})},records
    facts=ledger_values(claims,ledger)
    if facts.get("전체판정") or "판정" in facts or re.search("최종|졸업(?:자격)?인증|졸업.{0,5}(?:가능|확정|판정|할 수)",question):
        facts.update(decision_facts(ledger))
        facts.pop("전체판정", None)
    rules=facts.get("요건",[])
    missing={norm(name) for r in rules for name in r.get("missing_items",[])}
    rows=[r for r in knowledge.courses if norm(r["course_name"]) in missing and r.get("category")=="전공필수"]
    foundation_sources=[]
    unfilled={norm(area) for rule in rules if rule.get("key")=="foundation_areas" for area in rule.get("missing_items",[])}
    taken=[r for r in ledger.get("recognized",[]) if r.get("category")=="기초교양" and norm(r.get("area","")) in unfilled]
    if taken:
        methods=[r for r in knowledge.rules if r.get("kind")=="Requirement" and r.get("category")=="기초교양"
                 and norm(r.get("area","")) in unfilled and r.get("method")]
        if methods:
            foundation_sources.extend(methods)
            codes={r.get("code") for r in taken}
            foundation_sources.extend(c for c in knowledge.courses if c["course_code"] in codes)
            choices={r["area"]:foundation_choices(knowledge,r["area"],methods,department="컴퓨터공학과",
                        international=ledger.get("_ledger_context",{}).get("international",False)) for r in taken}
            eligible={norm(name) for group in choices.values() for name in group}
            foundation_sources.extend(c for c in knowledge.courses if norm(c["course_name"]) in eligible and c.get("category")=="기초교양")
            facts["과목 이수와 기초교양 영역 충족 대조"]={
                "학점이 인정된 과목":[{"과목":r["name"],"학수번호":r["code"],"편성 영역":r["area"],
                                 "인정학점":r["credits"],"이 학생의 해당 영역 필수 요건 충족":False} for r in taken],
                "해당 학생의 영역별 이수 대상 과목":choices,
                "충족되지 않은 영역의 원문 이수방법":list(dict.fromkeys(r["method"] for r in methods))}
            if ledger.get("record_complete") and re.search("최종|전체.*판정",question):
                total=next((r for r in ledger.get("rules",[]) if r["key"]=="total"),{})
                if "earned" in total:
                    facts["과목 이수와 기초교양 영역 충족 대조"]["파일 전체 졸업 인정 총학점"]=total["earned"]
    if rows:
        facts["미이수필수과목상세"]=[{"과목":r["course_name"],"학수번호":r["course_code"],
                                   "편성학점":r["credits"],"이수구분":r["category"]} for r in rows]
        zero=[r["course_name"] for r in rows if r.get("credits")==0]
        if zero and re.search("0학점|영학점|상담",question):
            facts["미이수영학점과목명"]=zero
            facts["미이수영학점과목수"]=len(zero)
        failures=[e for e in ledger.get("excluded",[]) if norm(e.get("course","")) in missing]
        if failures:
            facts["해당과목의제외행"]=ledger_values(failures,ledger)
    if facts.get("제외") or facts.get("해당과목의제외행"):
        facts["제외행의인정학점기여"]=0
    q=norm(question)
    if re.search("인정|배정|잡힌|잡혀|쌓인|누적",q) and rules:
        facts["현재인정학점"]={r["label"]:r["earned"] for r in rules if "earned" in r}
    if facts.get("확인사항"):
        if ledger.get("record_complete") and re.search("전체.{0,3}판정|최종.{0,3}판정",q):
            total=next((r for r in ledger.get("rules",()) if r["key"]=="total"),{})
            if total.get("earned") is not None:facts["미확정 행을 제외하고 현재 확정된 총학점"]=total["earned"]
        outside = re.search("외부|타대학|타교|교류|다른(?:학교|대학)|밖에서", q)
        keys = ("확인항목","외부이수시확인항목") if outside else ("확인항목",)
        facts["확인할항목"]=list(dict.fromkeys(
            value for issue in facts["확인사항"] for field in keys
            for value in (issue.get("미확정근거") or {}).get(field, [])
        ))
    extra,offerings=compound_ledger_fields(knowledge,question,ledger)
    filtered,filtered_rows,_=file_lookup if file_lookup is not None else submission_measures(knowledge,question,ledger)
    if "성적등급별 인정학점" in filtered and claims.keys()=={"인정과목","인정학점합계"}:
        # This fallback adds every name mentioned, including the subject of an unrelated code lookup.
        facts.pop("인정학점합계",None)
        facts.pop("인정과목",None)
    extra.update(filtered)
    offerings.extend(filtered_rows)
    if course_status:=facts.get("과목별인정"):
        rows.extend(c for c in course_rows(knowledge,question) if c["course_name"] in course_status)
    if "0학점 전공필수의 개별 이수 상태" in extra:
        facts["전체내역"]=bool(ledger.get("record_complete"))
    if extra:
        facts["질문에서 지정한 항목"]=extra
    return facts,list({r["id"]:r for r in [*rows,*foundation_sources,*offerings]}.values())


def compound_ledger_fields(knowledge,question,ledger):
    """Bind each question clause to the ledger-wide total or its own named subjects."""
    clauses=[canonical(c) for c in CLAUSES.split(question) if c.strip()]
    if len(clauses)<2 or not ledger.get("rules"):return {},[]
    q=canonical(question)
    rules={r["key"]:r for r in ledger["rules"]}
    extra={};matched={}
    paired=re.search(r"(교양|전공)\s*(?:[·ㆍ/,]|및|과|와|이?랑|하고)\s*(교양|전공)(?!필수|선택)",question)
    if (paired and paired[1]!=paired[2] and re.search("합|각각|취득|인정|이수학점",q)
            and all(key in rules for key in ("general","major"))):
        areas={rules[key]["label"]:rules[key]["earned"] for key in ("general","major")}
        extra["교양과 전공의 개별 인정학점 및 두 항목의 합"]={**areas,"두 항목만의 합계":sum(areas.values())}
    if re.search("학점과목판정|학점과과목.{0,5}판정",q) and ledger.get("record_complete"):
        missing=rules.get("required_courses",{}).get("missing_items",[])
        if missing:extra["미이수 전공필수 과목"]=missing
    if "total" in rules and re.search("총(?:인정|취득)?학점|졸업인정총합|(?:파일|이수내역|성적표|목록)(?:에서|의)?(?:전체)?총합",q):
        total=rules["total"]
        extra["파일 전체 졸업 인정 총학점"]={k:total[k] for k in ("earned","required","missing") if k in total}
        if "면제" in q and "english_exempt" in ledger.get("_ledger_context",{}):
            extra["영어 이수면제 적용"]=ledger["_ledger_context"]["english_exempt"]
            extra["면제 적용 후 총학점 기준"]=total["required"]
    if (ledger.get("record_complete") and not ledger.get("issues") and "총학점" in q and re.search("전공필수|전필",q)
            and re.search("충족|미충족|판정",q) and not re.search("예상|가정|하면|졸업인증|교양|잔여|철회|대신에들",q)
            and all(key in rules for key in ("total","major_required","required_courses"))):
        measured={name:{"인정학점":rules[key]["earned"],"필요학점":rules[key]["required"],"판정":rules[key]["status"]}
                  for key,name in (("total","총학점"),("major_required","전공필수 학점"))
                  if all(rules[key].get(field) is not None for field in ("earned","required","status"))}
        if len(measured)==2:
            extra["총학점 및 전공필수 충족 비교"]={**measured,"미이수 필수 과목":rules["required_courses"].get("missing_items",[])}
    if re.search("0학점|영학점|학점이0",q) and re.search("전필|필수",q) and re.search("통과|인정|미이수|미취득|누락|빠[지진져졌]",q):
        status={}
        for c in knowledge.courses:
            if c.get("credits")!=0 or c.get("category")!="전공필수":continue
            confirmed=course_entries(ledger["recognized"],c)
            if course_entries(ledger["issues"],c,unresolved=True):state="최종 인정행 확인 필요"
            elif confirmed:state="이수 인정"
            elif course_entries(ledger["excluded"],c):state="성적표에서 인정 제외"
            else:state="이수 기록 없음"
            status[c["course_name"]]=state
            matched[c["id"]]=c
        if status:extra["0학점 전공필수의 개별 이수 상태"]=status
    preceding=[]
    for clause in clauses:
        courses=course_rows(knowledge,clause)
        if (not courses and len(preceding)==2 and re.search(r"(?:이|그)(?:둘|두과목|두줄).{0,12}(?:합|소계)",clause)):
            courses=preceding
        else:
            preceding=courses
        if not courses:continue
        positions=explicit_title_spans(clause,(norm(c[k]) for c in courses for k in ("course_name","course_code")))
        located=[]
        for c in courses:
            places=[positions[key] for key in (norm(c["course_name"]),norm(c["course_code"])) if key in positions]
            if places:
                start,end=min(places)
                located.append((start,end,c))
        located.sort(key=lambda entry:entry[:2])
        after_names=clause[located[-1][1]:] if located else ""
        # A field after a coordinated list applies to all names. Separate fields
        # between two names still bind to their own course only.
        shared=len(located)>1 and all(re.fullmatch(r"(?:과|와|이?랑|하고|및|그리고|또는|또|은|는|도)*",
                clause[prev[1]:nxt[0]]) for prev,nxt in zip(located,located[1:]))
        joint_sum=shared and re.match(r"(?:의|을|를|만|두과목|두줄|인정학점|학점)*(?:합계|합산|소계|총합|더하면)",
                                      after_names)
        if re.search("봐주세요|살펴봐|내역에서.{0,80}확인해",clause):
            summary=extra.setdefault("제출 내역에서 확인을 요청한 과목",{})
            for c in courses:
                accepted=course_entries(ledger["recognized"],c)
                if course_entries(ledger["issues"],c,unresolved=True):value="최종 인정 행 확인 필요"
                elif accepted:value={"인정":True,"인정학점":sum(r["credits"] for r in accepted)}
                elif course_entries(ledger["excluded"],c):value="성적표에서 인정 제외"
                else:value="제출 내역에 기재되지 않음"
                summary[c["course_name"]]=value
                matched[c["id"]]=c
        if 1<len(courses)<=6 and (joint_sum or re.search("인정학점(?:의)?합|두(?:줄|과목).{0,10}합|(?:이|그)?둘(?:의|만).{0,7}합",clause)):
            amounts={};pending=False
            for c in courses:
                recorded=course_entries(ledger["recognized"],c)
                unknown=bool(course_entries(ledger["issues"],c,unresolved=True))
                amounts[c["course_name"]]=None if unknown else sum(r["credits"] for r in recorded)
                pending|=unknown
                matched[c["id"]]=c
            subtotal={"과목별 인정학점":amounts,"합계":None if pending else sum(amounts.values()),"미확정 행 존재":pending}
            subtotals=extra.setdefault("지정한 과목만의 인정학점 소계",[])
            if subtotal not in subtotals:subtotals.append(subtotal)
        for i,(_,end,c) in enumerate(located):
            next_start=located[i+1][0] if i+1<len(located) else len(clause)
            rest=after_names if shared else clause[end:next_start]
            values={}
            if re.search("학수번호|과목코드",rest):values["편성표 학수번호"]=c["course_code"]
            if "이수구분" in rest:values["편성표 이수구분"]=c["category"]
            if re.search("의인정학점|에서인정된학점|최종인정학점",rest):
                unknown=course_entries(ledger["issues"],c,unresolved=True)
                values["제출 파일 인정학점"]="최종 인정행 확인 필요" if unknown else sum(r["credits"] for r in course_entries(ledger["recognized"],c))
            if values:
                extra.setdefault("질문한 과목별 값",{}).setdefault(c["course_name"],{}).update(values)
                matched[c["id"]]=c
    return extra,list(matched.values())

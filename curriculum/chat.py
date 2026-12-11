"""Question to intent, evidence query, then a Korean response stream."""
from __future__ import annotations

import asyncio
import json
import re
from time import perf_counter

from .deadlines import INTENT_SECONDS, CYPHER_SECONDS
from .pasted_input import pasted_request
from .retrieval import SCHEMA
from .audit_context import select_audit
from .audit_evidence import audit_packet, certification_sources, cited_audit_sources, missing_title_offerings, requested_ledger_summary
from .ledger_query_values import submission_measures
from .audit_scope import CSE, MAJOR, PUBLIC, SCOPE, blocked_department, explicit_public_clause, personal_request, public_part, public_record_rule, required_record_inputs, scope_decision
from .grounding import academic_focus
from .distilled import catalog_answer, course_rows, record_service, service_answer, curriculum_fields_with_scope, other_record_request
from .course_planning import plan_courses
from .department_courses import department_courses
from .degree_courses import checklist_question, checklist_sources, waiver_context
from .policy_calculations import joined_policies, policy_math
from .conversation import asks_capabilities, interpret, ungrounded_turn
from . import registration, field_adviser
from .department_names import resolve_question as resolve_department_question
from .citations import cited_evidence, course_scope_sources, relevant_candidates
from .context_resolution import TRACKS, credit_field, departments as conversation_departments, resolve as resolve_context
from .graduation_overview import is_overview, overview_plan
from .context_evidence import contextual_packet
from .distilled_rules import rules_answer
from .short_lookup import short_lookup
from .personal_courses import bind_ledger_courses, personal_course_answer
from .writer_evidence import academic_payload, compact, generate_body, passage_packet
from .policies import applicability, course_frequency_policy, linked_course_substitution, general_residual_rule_requested, residual_rule_requested, specific_policy, with_record_policy
from .table_lookup import scoped_lookup

INTENT_SCHEMA={
    "type":"object",
    "properties":{
        "route":{"type":"string","enum":["course","summary","complex","document","personal","outside"]},
        "labels":{"type":"array","items":{"type":"string","enum":list(SCHEMA)},"maxItems":5},
        "keywords":{"type":"array","items":{"type":"string"},"maxItems":8},
        "names":{"type":"array","items":{"type":"string"},"maxItems":8},
        "track":{"type":"string"},"pages":{"type":"array","items":{"type":"integer","minimum":1,"maximum":19},"maxItems":4}},
    "required":["route","labels","keywords","names","track","pages"],"additionalProperties":False}

INTENT_PROMPT="""한국어 대학 교육과정 질문의 조회 의도를 JSON으로 반환한다. route는 단일 과목/course, 기준과 학점/summary, 목록·비교·행렬·로드맵·조건·예외/complex, 특정 쪽 원문/document, 개인 이력 판정/personal, 학사 외/outside이다. 규칙 자체를 묻는 질문과 자신의 졸업 판정을 구별한다. labels는 조회할 그래프 타입, keywords는 한글 원문 검색어, names는 과목명, track은 명시된 이수유형, pages는 사용자가 지정한 발췌 PDF 쪽수다. 모르는 값은 빈 배열이나 빈 문자열이다."""
def msg(system,user):
    return [{"role":"system","content":system},{"role":"user","content":user}]


async def answer(knowledge,models,question,audit=None,previous_question="",request_trace=None,*,room_history=None,department_pending=None):
    start=perf_counter()
    timings={}
    trace={} if request_trace is None else request_trace
    trace.update(query=None,query_error=None,routes=[])
    def elapsed():return round((perf_counter()-start)*1000,1)
    def span(t):return round((perf_counter()-t)*1000,1)
    stage="의도"
    try:
        yield "status",{"stage":stage}
        t=perf_counter()
        service,question=pasted_request(question)
        if not service:question=explicit_public_clause(question)
        university=getattr(knowledge,"university",None)
        clarification=False
        offering_policy=None
        department_lookup=None
        history=room_history if room_history is not None else []
        if room_history is None and previous_question:
            history=[{"n":1,"q":previous_question,"resolved":previous_question,"a":""}]
        blocked=blocked_department(audit)
        if blocked:
            # Old room answers may contain a former department-specific calculation.
            history=[{**turn,"a":""} for turn in history]
        if not service and not audit and university and department_pending is not None and not other_record_request(question):
            scope_start=perf_counter()
            department_lookup=await resolve_department_question(knowledge,models,question,department_pending)
            if department_lookup:
                timings["department_ms"]=span(scope_start)
                trace["department_resolution"]={k:v for k,v in department_lookup.items() if k not in ("original","lookup")}
                if department_lookup.get("selected"):
                    question=department_lookup["lookup"]
                else:
                    clarification=True
                    method=department_lookup["method"]
                    if method in ("invalid_choice","unbound_choice"):
                        service={"처리":"학과 선택 종료","상태":method}
                    else:
                        ids=department_lookup["ids"]
                        trace["pending_department"]={"question":department_lookup["original"],"ids":ids}
                        service={"처리":"학과 선택 요청","선택지 수":len(ids)}
                    trace["conversation"]={"action":"clarify","subjects":[],"turns":[]}
        if not service:
            service=record_service(question) or scope_decision(knowledge,question,audit,history)
        if not service and asks_capabilities(question):service,question=interpret(knowledge,question)
        if not service:service=ungrounded_turn(knowledge,question,history,has_ledger=bool(audit))
        binding=registration.lookup(question,history) if university and not service and not audit else None
        uploaded_track=(audit or {}).get("track","")
        if blocked:audit=None
        if service and service.get("처리")==SCOPE:
            trace["conversation"]={"action":"scope","audit_scope":service.get("신청 학과",""),
                                   "subjects":conversation_departments(knowledge,question)}
            if service.get("추가 확인"):trace["conversation"]["missing"]=MAJOR
        if university and audit and not service:
            # A computer-science student's file does not change the official policy of a different major.
            named=conversation_departments(knowledge,question)
            if named and CSE not in named:
                if not personal_request(question,True):audit=None
        if university and not service and not other_record_request(question):
            context_start=perf_counter()
            if audit:question=bind_ledger_courses(knowledge,question)
            if binding:
                context={"action":"lookup","lookup":binding[0],"turns":[history[-1]["n"]] if history and binding[0]!=question else []}
            else:
                context=await resolve_context(knowledge,models,question,history,audit)
            if context["action"]=="restate":context["presentation_request"]=question
            context["subjects"]=context.get("course_subjects") or conversation_departments(knowledge,context["lookup"])
            trace["conversation"]=context
            timings["context_ms"]=span(context_start)
            question=context["lookup"]
            if context["action"]=="grounded":
                timings["intent_ms"]=span(t)
                start_db=perf_counter();stage="근거 조회"
                packet,pages,records=await asyncio.to_thread(contextual_packet,knowledge,question,history,audit)
                context["subjects"]=packet["현재 조회 학과"]
                trace.update(routes=["conversation_evidence"],document="university-2026",evidence=records,
                             fields=["verified_history_sources"],followup_anchor=question)
                timings.update(db_ms=span(start_db),cypher_ms=0)
                stage="한국어 답변"
                excerpts=packet.get("대화에 연결한 근거",[])
                broad=bool(excerpts and len(excerpts)==len(records))
                # Preserve deterministic comparisons whose result may not occur verbatim in either input.
                computed=packet.keys()-{"최근문답","대화에 연결한 근거","현재 조회 학과","직전답변의원본PDF면"}
                evidence_text=[{**r,"text":" ".join(str(v) for k,v in e.items() if k!="원본PDF면")}
                               for r,e in zip(records,excerpts)] if broad and not computed else None
                async for event in stream_with_sources(models,question,packet,pages,trace,timings,elapsed,evidence_text):yield event
                timings["total_ms"]=elapsed()
                yield "done",{"timings":timings,"trace":trace}
                return
            if context["action"]=="clarify":
                service={"처리":"질문 주제 확인","확인할 항목":context["missing"],"후보":context["candidates"]}
                if context.get("missing_fields"):service["확인할 항목"]=context["missing_fields"]
                clarification=True
            if history:previous_question=""
        elif "conversation" not in trace and (service or other_record_request(question)):
            trace["conversation"]={"action":"new","remember":False}
        if not service:service,question=interpret(knowledge,question,previous_question,audit)
        if university and not service and not audit and re.search(r"강의실.{0,7}(?:호수|번호|배정)",question):
            if not re.search(r"학점|시수|실기|학수번호|이수구분|편성\s*(?:학기|학년)|영문명|강좌명|과목\s*(?:명|이름)",question):
                service=service_answer(question,knowledge)
        if university and not audit and not service and not public_record_rule(question) and re.search("성적표|이수내역|엑셀|파일",question):
            record=service_answer(question,knowledge)
            if record and record.get("처리")=="개인 졸업판정 입력 부족":service=record
        if university and not service and not audit and not other_record_request(question):
            room_scope=trace.get("conversation",{})
            plan=(registration.plan(university,question,binding[1],room_scope["subjects"]) if binding else
                  room_scope.get("published_rule_plan") or room_scope.get("ordered_course_plan") or room_scope.get("track_options_plan"))
            scope_id=(department_lookup or {}).get("selected")
            if not plan and scope_id and (is_overview(question) or checklist_question(question)):
                selected_scope=university.department_names.scopes[scope_id]
                title=selected_scope["title"]
                subjects=[s for s in room_scope.get("subjects",[]) if university.session_profiles.get(s,(s,None))[0]==title] or [title]
                if not university.historical_credits.plan(question):
                    if is_overview(question):plan=overview_plan(university,question,subjects,TRACKS,scope_id=scope_id)
                    elif len(subjects)==1:plan=checklist_sources(university,question,subjects[0],selected_scope)
            if not plan:plan=room_scope.get("department_location")
            if not plan and "course_subjects" in room_scope:plan=university.catalog_lookup(question,room_scope["course_subjects"])
            if "historical_year" in room_scope:
                reference=f'{room_scope["historical_year"]}학번 {room_scope["historical_subject"]}'
                plan=university.historical_credits.plan(question,reference)
            offering_policy = linked_course_substitution(knowledge, question, room_scope.get("subjects", []))
            if offering_policy:plan=None
            elif not plan:plan=university.select(question,previous_question)
            if scope_id and plan and plan["op"] in ("tracks","track_options"):
                scoped=university.department_names.scopes[scope_id]
                plan={**plan,"scope_id":scope_id,"ids":[key for key in plan["ids"] if
                      university.units[key].get("department")==scoped["title"] and
                      scoped["start"]<=university.units[key]["page"]<=scoped["end"]]}
            if not offering_policy:
                plan = await field_adviser.advise(university,models,question,plan,room_scope.get("subjects",[]),
                                                  trace,timings,perf_counter)
            if plan and plan["op"] in ("courses","course_scope") and plan.get("ids"):
                if all(university.units[key].get("department")==CSE for key in plan["ids"]):
                    offering_policy=course_frequency_policy(knowledge,question)
                    if offering_policy:plan=None
            if plan and plan["op"]=="search" and not plan.get("ids"):
                recovered=university.handbook.recover(question)
                if recovered:
                    trace["lookup_recovery"]={"previous":"empty_search","basis":recovered["lookup_basis"]}
                    plan=recovered
            if plan:
                timings["intent_ms"]=span(t)
                t=perf_counter()
                stage="근거 조회"
                packet,rows,coverage=await asyncio.to_thread(university.retrieve_checked,plan,question)
                if coverage:trace["field_coverage"]=coverage
                if plan["op"]=="tracks" and plan.get("subjects")==[CSE]:
                    requested=[key for key,check in (("general_residual",general_residual_rule_requested),
                               ("graduation_residual",residual_rule_requested))
                               if key in knowledge.interview_policies and check(question)]
                    if requested:
                        policies=await asyncio.to_thread(knowledge.fetch_interviews,requested)
                        packet["조교 인터뷰로 확인한 잔여학점 규정"]=[r["text"] for r in policies]
                        trace.update(interview_refs=list(dict.fromkeys(ref for p in policies for ref in p["references"])),
                                     interview_policy_ids=[p["id"] for p in policies])
                pages=sorted({r["page"] for r in rows})
                trace.update(routes=["university_"+plan["op"]],intent={k:v for k,v in plan.items() if k!="ids"},
                             document="university-2026",evidence=[{"id":r["id"],"page":r["page"]} for r in rows],
                             followup_anchor=question)
                if plan["op"]=="degree_courses" and "대학영어 이수면제 규정" in packet:
                    waiver=waiver_context([*(h["q"] for h in history),question])
                    if waiver in (None,"면제 미적용"):packet.pop("대학영어 이수면제 규정")
                    else:packet["대학영어 이수면제 규정"]["적용 상태"]=waiver
                if plan["op"]=="course_scope" and packet.get("동명과목의 요청 열 대조",{}).get("학생의 개설 구분 확인 필요",True):
                    trace["conversation"]["missing"]="동명 교과목의 개설 구분"
                if plan["op"]=="courses":
                    trace["catalogue_focus"]=list(dict.fromkeys(r["code"] for r in rows if r.get("code")))
                timings.update(cypher_ms=0,db_ms=span(t))
                stage="한국어 답변"
                # Registration rows were selected for the exact requested property. Their
                # printed headings also establish the topics offered in a clarification.
                evidence_text=rows if plan["op"]=="search" else None
                if plan["op"]=="chapter_rule" and "조회한 장" in packet and "해당 장의 원문과 규정 표" in packet:
                    # A ranked chapter is a set of candidate rows. Attribute the actual
                    # answer to the table cells and bounded graph passages it used.
                    evidence_text=[r for r in rows if r.get("text")]
                elif plan["op"]=="chapter_rule" and plan.get("passage_ranges")==[]:
                    evidence_text=[r for r in rows if r.get("text")] or None
                if plan["op"]=="course_scope":pages,evidence_text=course_scope_sources(university,plan,packet,rows,trace)
                async for event in stream_with_sources(models,question,packet,pages,trace,timings,elapsed,evidence_text):
                    yield event
                timings["total_ms"]=elapsed()
                yield "done",{"timings":timings,"trace":trace}
                return
        if not service:
            third_party=other_record_request(question)
            summary=requested_ledger_summary(question,audit) if audit and not third_party else None
            local=summary or ((personal_course_answer(knowledge,question,audit) or select_audit(question,audit)) if audit and not third_party else None)
            file_lookup=submission_measures(knowledge,question,audit) if audit and not third_party and not summary else ({},[],[])
            if not local and file_lookup[0]:local=({},file_lookup[2],["recognized"])
            if third_party:
                service=service_answer(question,knowledge) or {"처리":"타인의 이수내역 열람 불가","대상":"본인 이수내역"}
            if not (local or service):
                explicit_comparison=bool(re.search(r"(?:친구|동기).*?(?:차이|비교|왜.*다를)",question)) and not re.search(r"조회|열람|성적표를.*보여",question)
                quoted_cap = re.search(r"예(?:술대|대).*(?:컴공|컴퓨터공학)|(?:컴공|컴퓨터공학).*예(?:술대|대)",question) and "교양" in question and not re.search("조회|열람|파일|성적표|신상",question)
                if not (explicit_comparison or quoted_cap):service=service_answer(question,knowledge)
        else:local=None
        plan={}
        typed=offering_policy or (curriculum_fields_with_scope(knowledge,question,service) if service and not clarification and service.get("처리")!=SCOPE else None)
        if typed:service=None
        if not (local or service or typed):
            typed=specific_policy(knowledge,question) or department_courses(knowledge,question) or plan_courses(knowledge,question) or policy_math(knowledge,question) or joined_policies(knowledge,question)
            if not service and not typed:
                typed=applicability(knowledge,question) or scoped_lookup(knowledge,question)
            typed=with_record_policy(knowledge,question,typed)
            if not service and not typed:
                plan_start=perf_counter()
                plan=await models.plan(question) if hasattr(models,"plan") else {}
                timings["student_ms"]=span(plan_start)
                trace["student"]={k:plan[k] for k in ("kind","confidence","adapter") if k in plan}
                typed=catalog_answer(knowledge,question,plan) or rules_answer(knowledge,question,plan)
        if not service and not audit:
            anchors=course_rows(knowledge,question)
            if 0<len(anchors)<=5:trace["followup_anchor"]=" / ".join(r["course_name"] for r in anchors)
        focus=academic_focus(knowledge,question) if not (local or service or typed) else None
        if focus and focus.cells and course_rows(knowledge,question) and not any(":offering#" in x for x in focus.cells):
            focus.cells=[]
        if not (service or local or typed or focus.cells):
            typed=short_lookup(knowledge,question)
        if service or local or typed or focus.cells:
            timings["intent_ms"]=span(t)
            evidence_start=perf_counter()
            evidence=[]
            audit_sources=[]
            if local:
                claims,pages,fields=local
                if not isinstance(claims,dict):raise TypeError("개인 판정값 형식 오류")
                ledger_facts,offerings=audit_packet(knowledge,claims,audit,question,file_lookup)
                pages=sorted(set(pages)|set(file_lookup[2]))
                missing_titles=missing_title_offerings(question,audit,offerings)
                if missing_titles:
                    # A missing name is supported by its offering and the student's ledger.
                    # Credit thresholds and general-education rules are unrelated to this answer.
                    offerings=missing_titles
                    pages=[]
                    fields=["missing_required_names"]
                    ledger_facts={"성적표에서 빠진 전공필수 과목명":[r["course_name"] for r in offerings]}
                if offerings:
                    verified=await asyncio.to_thread(knowledge.fetch,[r['id'] for r in offerings])
                    if missing_titles and {r['id'] for r in verified}!={r['id'] for r in missing_titles}:
                        raise ValueError("성적표의 누락 과목과 그래프 편성 행이 일치하지 않습니다.")
                    evidence=[{'id':r['id'],'page':r['page']} for r in verified]
                    pages=sorted(set(pages)|{r['page'] for r in verified})
                if university and "졸업인증" in ledger_facts and audit.get("graduation_certification",{}).get("pages"):
                    audit_sources=await asyncio.to_thread(certification_sources,knowledge,pages,audit["graduation_certification"]["pages"])
                    pages=sorted({r["page"] for r in audit_sources})
                    trace["document"]="university-2026"
                packet={"제출한 파일의 판정":compact(ledger_facts)}
                trace["audit_calculation"]=audit.get('audit_trace')
                route="audit"
            elif service:
                if university and service.get("처리")=="개인 졸업판정 입력 부족" and "추가로 필요한 정보" not in service:
                    depts=conversation_departments(knowledge,question)
                    service={"처리":service["처리"],**required_record_inputs(question,depts[0] if len(depts)==1 else "")}
                if university and service.get("처리")=="교육과정 범위 안내" and "지원" in service:
                    service={**service,"지원":[PUBLIC+"의 졸업요건과 교과목 편성",CSE+" 학생의 성적표를 이용한 개인 졸업요건 판정"]}
                    if asks_capabilities(question):
                        service.update({"조회 가능한 과목 항목":["과목명","학수번호","학점","이수구분"],"성적표 판정 지원 학과":CSE})
                packet={"서비스 범위":service}
                pages,fields,route=[],["app_features"],"service"
                if service.get("처리")==SCOPE:
                    route="audit_scope"
                    public=public_part(question)
                    if university and public and service.get("신청 학과"):
                        department=service["신청 학과"]
                        tracks=[name for name in TRACKS if name in question] or ([uploaded_track] if uploaded_track in TRACKS else [])
                        if public=="course":
                            names=university.named_courses(question)
                            if not names:
                                names=next((v for turn in reversed(history) if (v:=university.named_courses(turn["q"]))),[])
                            lookup=" ".join([department,*names,"편성학점"]) if names else ""
                        else:
                            lookup=" ".join([department,*tracks,public])
                        public_plan=university.select(lookup) if lookup else None
                        if public_plan and public_plan["op"] in ("tracks","courses"):
                            facts,rows=await asyncio.to_thread(university.retrieve,public_plan)
                            packet.update(facts)
                            evidence=[{"id":r["id"],"page":r["page"]} for r in rows]
                            pages=sorted({r["page"] for r in rows})
                            trace["document"]="university-2026"
            else:
                if typed:
                    rows,fields,route=typed.rows,typed.fields,typed.route
                    claims=typed.facts
                    if typed.interview_ids:
                        policies=await asyncio.to_thread(knowledge.fetch_interviews,typed.policy_keys)
                        refs=list(dict.fromkeys(ref for policy in policies for ref in policy["references"]))
                        if set(refs)!=set(typed.interview_ids):raise ValueError("조교 인터뷰 출처가 일치하지 않습니다.")
                        trace.update(interview_refs=refs,interview_policy_ids=[p["id"] for p in policies])
                        if "조교 규정" in claims:claims={**claims,"조교 규정":[p["text"] for p in policies]}
                else:
                    fields,route,claims=focus.cells,"table",{}
                    chosen=[key for key in focus.ids if any(field.startswith(key.split(":aggregate")[0]) for field in fields)]
                    by_id={r["id"]:r for r in knowledge.courses}
                    rows=[knowledge.rule_by_id.get(k) or by_id[k] for k in chosen]
                if not isinstance(claims,dict):raise TypeError("조회값 형식 오류")
                facts=await asyncio.to_thread(knowledge.fetch,[r["id"] for r in rows]) if rows else []
                if fields == ["checked_catalog_codes"]:
                    trace["catalogue_check"] = claims
                elif not facts and not trace.get("interview_refs"):
                    raise ValueError("원문 행을 조회할 수 없습니다.")
                evidence=[{"id":f["id"],"page":f["page"]} for f in facts]
                pages=sorted({f["page"] for f in facts})
                packet=academic_payload(knowledge,rows,fields,facts,claims,question)
            trace.update(routes=[route],evidence=evidence,fields=fields)
            timings.update(cypher_ms=0,db_ms=span(evidence_start))
            sources={"pages":pages,"document":trace.get("document","excerpt"),"interview_refs":trace.get("interview_refs",[])}
            if not audit_sources:
                yield "sources",sources
            stage="한국어 답변"
            audit_text=[]
            async for event in generate_body(models,question,packet,pages,trace,timings,elapsed):
                if audit_sources and event[0]=="delta":
                    audit_text.append(event[1]["text"])
                yield event
            if audit_sources:
                trace["retrieved_evidence"]=audit_sources
                trace["evidence"]=cited_audit_sources(audit_sources,"".join(audit_text))
                yield "sources",{**sources,"pages":sorted({r["page"] for r in trace["evidence"]})}
            if ids:=trace.get("pending_department",{}).get("ids"):
                labels=[university.department_names.labels[key] for key in ids]
                yield "delta",{"text":"\n\n"+"\n".join(f"{number}. {name}" for number,name in enumerate(labels,1))}
            timings["total_ms"]=elapsed()
            yield "done",{"timings":timings,"trace":trace}
            return
        direct=knowledge.course_ids(question,[])
        # Already identified rows give the writer a bounded, parameterized retrieval.
        # Open-ended lists and relationships still need the graph planning step.
        scoped_ids=focus.ids+direct
        narrowed=bool(scoped_ids and len(scoped_ids)<=8 and plan.get("confidence",0)>=.65
                      and not re.search("전부|전체 목록|나열|관계|로드맵|선수|가능한 모든|어떤 과목들",question))
        if narrowed or focus.writing_sources:
            intent={"route":"course" if direct else "summary","labels":[],"keywords":[],"names":[],"track":"","pages":[]}
            trace["routes"].append("scoped_retrieval")
        else:
            try:
                async with asyncio.timeout(INTENT_SECONDS):
                    raw=await models.generate("intent",msg(INTENT_PROMPT,question),budget=300,schema=INTENT_SCHEMA)
                intent=json.loads(raw)
            except TimeoutError:
                intent={"route":"course" if direct else "summary","labels":[],"keywords":[],"names":[],"track":"","pages":[]}
                trace["routes"].append("intent_timeout_parameterized")
        if intent["route"] not in INTENT_SCHEMA["properties"]["route"]["enum"]:
            raise ValueError("의도 형식 오류")
        timings["intent_ms"]=span(t)
        trace["intent"]=intent
        candidates=knowledge.rank(question,intent,limit=6 if narrowed else 12)
        if intent.get("names"):direct=knowledge.course_ids(question,intent["names"])
        ids=[]
        if intent["route"]=="complex":
            stage="Cypher"
            yield "status",{"stage":stage}
            types=[label for label in intent["labels"] if label in SCHEMA] or list(SCHEMA)
            schema="\n".join(label+"("+SCHEMA[label]+")" for label in types)
            prompt=("Generate a read-only Neo4j Cypher query. Nodes have fields id, name, text and excerpt_page. "
                    "Use the exact case-sensitive labels and properties below. Return matching nodes as RETURN DISTINCT n.id AS id LIMIT 350. "
                    "Use Korean literal values for filters. No procedure calls, parameters, markdown, explanations or aggregate values.\n"+schema)
            if "CurriculumTrack" in types:
                tracks=sorted({r["degree_track"] for r in knowledge.rules if r.get("degree_track")})
                prompt+="\nCurriculumTrack.department is the official department name. degree_track is one of "+json.dumps(tracks,ensure_ascii=False)
            if "CourseOffering" in types:
                categories=sorted({row["category"] for row in knowledge.courses if row.get("category")})
                prompt+="\nCourseOffering.category uses these exact stored values: "+json.dumps(categories,ensure_ascii=False)
            topics=knowledge.matching_topics(question)
            if topics:
                prompt+="\nAvailable query terms are auxiliary source lookups. Follow (v:CurriculumQueryTerm {project:'cwnu-cse-ontology-v3',id:'<topic>'})-[:<relationship>]->(n:CurriculumLiteral). Return source n.id. "+json.dumps({k:list(t['links']) for k,t in topics.items()},ensure_ascii=False)
            t=perf_counter()
            try:
                async with asyncio.timeout(CYPHER_SECONDS):
                    query=await models.generate("cypher",msg(prompt,question+"\n"+json.dumps(intent,ensure_ascii=False)),budget=380)
            except TimeoutError:
                query=""
                trace["routes"].append("cypher_timeout_parameterized")
                trace["query_error"]="generation deadline"
            query=re.sub(r"^\s*```(?:cypher)?\s*|\s*```\s*$","",query,flags=re.I).strip()
            trace["query"]=query
            timings["cypher_ms"]=span(t)
            t=perf_counter()
            try:
                if query:ids=await asyncio.to_thread(knowledge.generated_ids,query)
            except Exception as exc:
                trace["query_error"]=type(exc).__name__+": "+str(exc).split("\n")[0][:220]
            timings["generated_db_ms"]=span(t)
            if query:trace["routes"].append("generated")
        else:
            timings["cypher_ms"]=0
        stage="근거 조회"
        t=perf_counter()
        if intent["route"]=="document" and intent.get("pages"):
            ids=[f"pdf19:curriculum:2026:page:{n:02}" for n in intent["pages"]]+ids
        ordered=list(dict.fromkeys(focus.ids+direct+ids+candidates))
        if intent["route"]=="outside" or focus.writing_sources: ordered=focus.ids
        facts=await asyncio.to_thread(knowledge.fetch,ordered)
        timings["db_ms"]=round(span(t)+timings.get("generated_db_ms",0),1)
        trace["routes"].append("parameterized")
        # The facts list retains all result rows for explicit lists. Source pages
        # requested directly can use their complete text in the wider context.
        if university and intent["route"]!="document" and not focus.writing_sources:
            trace["candidate_ids"]=[r["id"] for r in facts]
            track_subjects=trace.get("conversation",{}).get("subjects",[]) if is_overview(question) or credit_field(question,knowledge) else []
            facts=relevant_candidates(question,facts,set(focus.ids+direct+ids),track_subjects=track_subjects,
                                      tracks=[track for track in TRACKS if track in question])
        packet,visible=passage_packet(facts,intent["route"]=="document",focus.writing_sources)
        sources=sorted({x["page"] for x in visible if x["page"]})
        if university and not audit and not direct and not focus.writing_sources and intent["route"] in ("summary","complex","course","outside"):
            recovery=university.handbook.recover(question,visible)
            if recovery:
                new_packet,new_rows=await asyncio.to_thread(university.retrieve,recovery)
                if new_rows:
                    trace.update(lookup_recovery={"previous":"parameterized","basis":recovery["lookup_basis"],
                                                  "earlier_ids":[r["id"] for r in visible]},document="university-2026")
                    trace["routes"].append("university_chapter_recovery")
                    packet,visible=new_packet,new_rows
                    sources=sorted({x["page"] for x in visible})
                    timings["db_ms"]=round(span(t)+timings.get("generated_db_ms",0),1)
        trace["evidence"]=[{"id":x["id"],"page":x["page"]} for x in visible]
        if len(ids)>12 and not trace.get("lookup_recovery"):
            yield "rows",{"rows":[{"page":f["page"],"text":f["text"]} for f in facts if f["id"] in set(ids)]}
        stage="한국어 답변"
        named_document_search=intent["route"]=="document" and bool(intent.get("names")) and not intent.get("pages")
        broad=not focus.writing_sources and (named_document_search or
              (intent["route"]!="document" and not (ids or trace.get("lookup_recovery"))))
        async for event in stream_with_sources(models,question,packet,sources,trace,timings,elapsed,visible if broad else None):
            yield event
        timings["total_ms"]=elapsed()
        yield "done",{"timings":timings,"trace":trace}
    except Exception as exc:
        timings["total_ms"]=elapsed()
        yield "error",{"stage":stage,"type":type(exc).__name__,"detail":str(exc).split("\n")[0][:230],"timings":timings,"trace":trace}


async def stream_with_sources(models,question,packet,pages,trace,timings,elapsed,rows=None):
    document=trace.get("document","excerpt")
    if rows is None:
        yield "sources",{"pages":pages,"document":document,**({"interview_refs":trace["interview_refs"]} if trace.get("interview_refs") else {})}
    body=[]
    async for event,data in generate_body(models,question,packet,pages,trace,timings,elapsed):
        if rows is not None and event=="delta":body.append(data["text"])
        yield event,data
    if rows is not None:
        yield "sources",{"pages":cited_evidence(trace,rows,"".join(body)),"document":document}

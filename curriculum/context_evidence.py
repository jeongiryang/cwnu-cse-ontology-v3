"""Re-read factual sources referenced by a conversation before composing a follow-up."""
import json
import re

from .chat_rooms import model_history
from .audit_scope import CSE
from .context_resolution import TRACKS, credit_field, departments
from .degree_courses import recommended_rows
from .department_rules import READ_RULES, details as department_rule_details
from .policy_calculations import policy_math
from .query_trace import run
from .study_sessions import study_session
from .university_graph import DOC, course_title, norm
from .university_query import FETCH, PAGE_FETCH, TRACK_FIELDS, track_values


def find_scopes(knowledge,question,history):
    scopes=departments(knowledge,question)
    earlier=[]
    for turn in reversed(history):
        previous=turn.get("subjects") or departments(knowledge,turn["resolved"])
        if previous:
            earlier=previous
            break
    duration=re.search(r"([45])\s*년제",question)
    if duration and any("건축학부" in x for x in [*scopes,*earlier]):
        scopes=[s["title"] for s in knowledge.university.scopes
                if s["title"].startswith("건축학부 ") and duration[1]+"년제" in s["title"]]
    if scopes and re.search("비교|어느 쪽|어느쪽|차이|각각",question):
        scopes=list(dict.fromkeys([*scopes,*earlier]))
    resolved=(scopes or earlier)[:3]
    shift=study_session(question)
    if shift:
        profiles=knowledge.university.session_profiles
        mapping={dep:name for name,(dep,kind) in profiles.items() if kind==shift}
        resolved=[mapping.get(profiles.get(s,(s,None))[0],s) for s in resolved]
    return resolved


def file_observations(audit,text):
    """Select actual recognized/excluded rows separately from handbook offerings."""
    q=norm(text)
    selected={}
    for group in ("recognized","excluded","issues"):
        rows=audit.get(group,[])
        picked=[]
        for row in rows:
            name=course_title(row.get("name") or row.get("course") or "")
            code=norm(row.get("code") or "")
            if len(rows)<=3 or (name and name in q) or (code and code in q):
                picked.append({k:row[k] for k in ("name","course","code","credits","category","outcome","reason") if k in row})
        if picked:selected[group]=picked[:8]
    return selected


def additional_courses(knowledge,question,history,scopes):
    """Recalculate the last stated balances and join them to this department's elective recommendations."""
    q=norm(question)
    if (scopes!=[CSE] or not history or not re.search("무슨|어떤|추천|뭘|골라",q)
            or not re.search("더들|더수강|추가이수|추가로|보충",q)):return None
    previous=history[-1]
    if not previous.get("evidence"):return None
    plan=policy_math(knowledge,previous["q"])
    if not plan or "항목별 이수·부족 학점" not in plan.facts:return None
    gaps=plan.facts["항목별 이수·부족 학점"]
    if gaps.get("교양",{}).get("부족학점",0)<=0:return None
    ids=[r["id"] for r in plan.rows]
    if not set(ids).issubset(previous["evidence"]):return None
    uni=knowledge.university
    with knowledge.session() as session:
        proof=[dict(id=row["id"],page=row["page"]) for row in run(session,"""
            UNWIND $ids AS id MATCH (n:CurriculumLiteral {id:id})
            MATCH (:SourcePage {excerpt_page:n.excerpt_page})-[:EXCERPT_OF]->(p:UniversityPage)
            RETURN DISTINCT n.id AS id,p.physical AS page""",ids=ids)]
        if {r["id"] for r in proof}!=set(ids):return None
        offers=[r["r"] for r in run(session,FETCH,ids=recommended_rows(uni,scopes[0]))]
    choices=[]
    for r in offers:
        # On recommendation tables the printed column combines classification and area.
        category=r.get("category") or next((v for k,v in json.loads(r["values"]) if "구분" in k),"")
        if r.get("name") and r.get("credits") and "교양" in norm(category):
            choices.append({"과목":r["name"],"학점":r["credits"],"구분":category})
    facts={"계산":plan.facts,"학과 권장 교양 예시":choices,"학생의 이수과목·영역 확인":False}
    sources=proof+[{"id":r["id"],"page":r["page"]} for r in offers]
    return {"현재 조회 학과":scopes,"추가 이수 선택 자료":facts},sorted({r["page"] for r in sources}),sources


def contextual_packet(knowledge,question,history,audit):
    # Stored answers are used to resolve a reference, while every academic value comes from a new read.
    uni=knowledge.university
    scopes=find_scopes(knowledge,question,history)
    if not audit:
        choices=additional_courses(knowledge,question,history,scopes)
        if choices:return choices
    source_ids=list(dict.fromkeys(turn["evidence"][i] for i in range(12) for turn in reversed(history)
                                 if i<len(turn.get("evidence",[]))))
    # Match the full, current edition even if the previous answer used an excerpt row.
    current_course_ids=uni.course_evidence(question,scopes)
    earlier_courses=[]
    for turn in reversed(history):
        prior_scopes=turn.get("subjects") or scopes
        mentioned=uni.course_evidence(turn["resolved"],prior_scopes)
        verified=[k for k in turn.get("evidence",()) if k in uni.units and uni.units[k]["kind"]=="교과목"]
        earlier_courses.extend([*mentioned,*verified])
    recent=question+" "+" ".join(t["q"] for t in history[-3:])
    file_rows=file_observations(audit,recent) if audit else {}
    if audit:
        supported=[r for group in ("recognized","excluded") for r in file_rows.get(group,[]) if r.get("code")]
        explicit=[r for r in supported if (course_title(r.get("name") or r.get("course") or r["code"]) in norm(recent)
                                           or norm(r["code"]) in norm(recent))]
        only_course=len(audit.get("recognized",[]))+len(audit.get("excluded",[]))==1
        for row in explicit or (supported if only_course else []):
            earlier_courses.extend(uni.course_evidence(row["code"],scopes))
    course_ids=list(dict.fromkeys([*current_course_ids,*earlier_courses]))
    # A vertically split course cell can have many evidence IDs. Give each distinct
    # course a place in the bounded fetch before including its other printed strips.
    first={}
    for key in course_ids:first.setdefault(uni.units[key]["code"],key)
    course_ids=list(dict.fromkeys([*first.values(),*course_ids]))
    source_ids=list(dict.fromkeys([*course_ids,*source_ids]))[:24]
    current_tracks=[name for name in TRACKS if name in norm(question)]
    previous_tracks=next(([name for name in TRACKS if name in norm(t["resolved"])] for t in reversed(history)
                          if any(name in norm(t["resolved"]) for name in TRACKS)),[])
    tracks=current_tracks or previous_tracks
    if current_tracks and re.search("비교|바뀌|차이|달라|달라지",question):tracks=[*current_tracks,*previous_tracks]
    track_ids=[key for dep in scopes for key in uni.by_dept[dep] if uni.units[key]["kind"]=="학점구조"
               and (not tracks or norm(uni.units[key]["track"]) in tracks)]
    if course_ids and not re.search("졸업|요건|기준|단일전공|복수전공|교양합계",norm(question)):track_ids=[]
    policy=uni.policy_section(question)
    policy_ids=policy["ids"] if policy else []
    if policy_ids:track_ids=[]
    wanted=list(dict.fromkeys([*policy_ids,*track_ids,*[key for key in source_ids if key.startswith("cwnu:")]]))[:16]
    wanted=uni.offering_source_ids(wanted)
    asked_competency="핵심역량" in norm(question)
    if asked_competency:
        wanted=list(dict.fromkeys(part for k in wanted for part in (k,*uni.competency_fragments.get(k,("",()))[1])))
    if audit and re.search("졸업(?:자격)?인증|최종졸업|졸업.{0,4}확정",norm(question)):
        wanted.extend(f"{DOC}:p{page}" for page in audit.get("graduation_certification",{}).get("pages",[]))
    if audit and course_ids and not track_ids and not policy_ids:
        # Aggregate audit rules cite many pages. A course lookup should cite the offering itself.
        wanted=[k for k in wanted if not re.fullmatch(r"cwnu:changwon:2026:p\d+",k)]
    literal_ids=[k for k in source_ids if k.startswith("pdf19:")]
    page_ids=[int(m[1]) for k in wanted if (m:=re.fullmatch(r"cwnu:changwon:2026:p(\d+)",k))]
    pages=set();sources=[];records=[];schedule={};hours={};size=0
    asked_hours=bool(re.search("시수|실기|이론|실습(?:시간|기간)|수업시간|기간기준|몇주|주수",norm(question)))
    def include(key,page,row):
        nonlocal size
        row["원본PDF면"]=page
        length=len(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode())
        if size+length>12500:return
        size+=length;records.append(row);sources.append({"id":key,"page":page});pages.add(page)
    with knowledge.session() as session:
        indexed={row["r"]["id"]:row["r"] for row in run(session,FETCH,ids=wanted)} if wanted else {}
        rule_ids = [key for key in wanted if ":rule:" in key]
        if rule_ids:
            for row in run(session, READ_RULES, ids=rule_ids, revision=uni.department_rules.revision):
                include(row["id"], row["page"], department_rule_details(row))
        for page in page_ids:
            page_row=run(session,PAGE_FETCH,doc=DOC,page=page).single()
            if page_row:
                include(page_row["id"],page,{"원문":" ".join(filter(None,(page_row["text"][:550],page_row["image_text"][:550])))})
        # Return physical pages even when the evidence originally came from the 19-page excerpt.
        literal={row["n"]["id"]:(row["n"],row["physical"]) for row in run(session,"""
            UNWIND $ids AS id MATCH (n:CurriculumLiteral {id:id})
            MATCH (s:SourcePage {excerpt_page:n.excerpt_page})-[:EXCERPT_OF]->(p:UniversityPage)
            RETURN properties(n) AS n,p.physical AS physical""",ids=literal_ids)} if literal_ids else {}
    for key in wanted:
        r=indexed.get(key)
        if not r:continue
        uni.bind_course_columns(r)
        page=r["page"]
        if r["kind"]=="학점구조":
            row={"학과":uni.session_labels.get(key,r["department"] or r.get("name","")),"이수유형":r["track"],**track_values(r)}
        elif r["kind"]=="교과목":
            if key in course_ids and r.get("credits") is not None:
                schedule.setdefault((r["code"],r["name"]),set()).add((r["credits"],r.get("year"),r.get("term")))
            row={k:r.get(v) for k,v in {"학과":"department","과목":"name","학수번호":"code","영문명":"english",
                                         "이수구분":"category","학점":"credits","학년":"year","학기":"term"}.items()}
            if key in uni.category_fragments:row["이수구분"]=uni.category_fragments[key][0]
            if asked_competency and r.get("competency"):row["핵심역량"]=r["competency"]
            if asked_hours:
                for label,field in (("이론시수","theory_hours"),("실기시수","practical_hours"),("실습기간(주)","practical_weeks")):
                    if r.get(field) is not None:row[label]=r[field]
                if key in course_ids and "이론시수" in row and "실기시수" in row:
                    hours.setdefault(r["code"],set()).add((row["이론시수"],row["실기시수"]))
        else:row={"학과":r["department"],"항목":r.get("caption",""),"근거":r["text"][:460]}
        include(key,page,row)
    keys={"과목명":"course_name","학수번호":"course_code","학점":"credits","영문명":"english_name",
          "이수구분":"category","편성학년":"offering_years","편성학기":"offering_terms"}
    for key in literal_ids:
        if key not in literal:continue
        r,page=literal[key]
        row={tag:r[prop] for tag,prop in keys.items() if r.get(prop) is not None}
        row.update(근거=r.get("text","")[:430])
        include(key,page,row)
    packet={"최근문답":model_history(history),"대화에 연결한 근거":records,"현재 조회 학과":scopes}
    if asked_hours and len(hours)==2 and all(len(v)==1 for v in hours.values()):
        hour_rows={code:{"이론시수":a,"실기시수":b} for code,items in hours.items() for a,b in items}
        observed={uni.units[k]["code"] for k in current_course_ids}
        prior_codes={uni.units[k]["code"] for k in earlier_courses}
        comparison={"과목별 시수":hour_rows,"합계":{label:sum(v[label] for v in hour_rows.values()) for label in ("이론시수","실기시수")}}
        comparison["주당 전체시수 합계"]=sum(comparison["합계"].values())
        credits={code:{item[0] for (key,_),values in schedule.items() if key==code for item in values} for code in hours}
        if all(len(v)==1 for v in credits.values()):
            comparison["두 과목 편성학점 합계"]=sum(next(iter(v)) for v in credits.values())
        if len(observed)==len(prior_codes)==1 and observed!=prior_codes and observed|prior_codes==set(hours):
            previous,current=next(iter(prior_codes)),next(iter(observed))
            comparison.update(직전_조회_과목=previous,이번_조회_과목=current)
            if re.search("앞(?:쪽|의)?과목.{0,5}(?:빼|제외)",norm(question)):
                comparison.update(제외되는_시수=hour_rows[previous],남는_시수=hour_rows[current])
        packet["편성표에서 비교한 시수"]=comparison
    if re.search("같이|함께|까지|추가|붙여|두숫자|두항목",norm(question)):
        fields=[credit_field(question,knowledge)]
        for turn in reversed(history):
            previous=credit_field(turn["resolved"],knowledge) or credit_field(turn["q"],knowledge)
            if previous and previous not in fields:
                fields.append(previous);break
        requested=[name for name,field in TRACK_FIELDS.items() if field in fields]
        if len(requested)>1:
            focused=[{"학과":r["학과"],"이수유형":r["이수유형"],**{label:r[label] for label in requested}}
                     for r in records if "이수유형" in r and all(label in r for label in requested)]
            if focused:packet["요청 항목별 값"]=focused
    # Offer arithmetic only for a determinate pair. The writer handles references and wording.
    if len(schedule)==2 and all(len(vals)==1 for vals in schedule.values()):
        pair=[(name,*next(iter(vals))) for (_,name),vals in schedule.items()]
        (a,x,year_a,term_a),(b,y,year_b,term_b)=pair
        packet["두 과목의 비교"]={"비교과목":[a,b],"취득시학점합계":x+y,"학점차이":abs(x-y),
                              "학점이같음":x==y}
        if all(v not in ("",None) for v in (year_a,term_a,year_b,term_b)):
            packet["두 과목의 비교"]["편성학년학기가같음"]=(year_a,term_a)==(year_b,term_b)
    if "면제" in question and "전공" in question and re.search("숫자|몇번째|몇번",norm(question)):
        ordinal=[]
        for row in records:
            for hit in re.finditer(r"제\s*(\d+)\s*전공(?:은|는)\s+([^()\n]{1,24}?)\s*면제",row.get("근거","")):
                value={"전공번호":int(hit[1]),"면제항목":hit[2].strip(),"근거원문":hit[0],"원본PDF면":row["원본PDF면"]}
                if value not in ordinal:ordinal.append(value)
        if len(ordinal)==1:packet["질문한 전공 번호"]=ordinal[0]
    # Keeping the originally displayed location separate prevents an expanded search from shifting a citation.
    if history and history[-1].get("pages"):
        h=history[-1]
        previous_pages=h["pages"]
        if h.get("document")!="university-2026":
            previous_pages=[p+(32 if p<=13 else 245) for p in previous_pages if 1<=p<=19]
        packet["직전답변의원본PDF면"]=previous_pages
    if audit:
        from .transcript import decision_facts
        packet["현재제출파일"]={"프로필":audit.get("profile"),**decision_facts(audit),
                            "요건":audit.get("rules",[])[:16],**file_rows}
    return packet,sorted(pages),sources

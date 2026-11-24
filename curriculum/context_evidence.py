"""Re-read factual sources referenced by a conversation before composing a follow-up."""
import json
import re

from .chat_rooms import model_history
from .context_resolution import TRACKS, departments
from .query_trace import run
from .university_graph import DOC, norm
from .university_query import FETCH, PAGE_FETCH, track_values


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
    return (scopes or earlier)[:3]


def contextual_packet(knowledge,question,history,audit):
    # Stored answers are used to resolve a reference, while every academic value comes from a new read.
    uni=knowledge.university
    scopes=find_scopes(knowledge,question,history)
    source_ids=list(dict.fromkeys(turn["evidence"][i] for i in range(12) for turn in reversed(history)
                                 if i<len(turn.get("evidence",[]))))
    current_course_ids=knowledge.course_ids(question,[])
    plan=uni.select(question) or {}
    if plan.get("op")=="courses":
        current_course_ids=[*plan.get("ids",[]),*current_course_ids]
    source_ids=list(dict.fromkeys([*current_course_ids,*source_ids]))[:24]
    current_tracks=[name for name in TRACKS if name in norm(question)]
    previous_tracks=next(([name for name in TRACKS if name in norm(t["resolved"])] for t in reversed(history)
                          if any(name in norm(t["resolved"]) for name in TRACKS)),[])
    tracks=current_tracks or previous_tracks
    if current_tracks and re.search("비교|바뀌|차이|달라|달라지",question):tracks=[*current_tracks,*previous_tracks]
    track_ids=[key for dep in scopes for key in uni.by_dept[dep] if uni.units[key]["kind"]=="학점구조"
               and (not tracks or norm(uni.units[key]["track"]) in tracks)]
    if current_course_ids and not re.search("졸업|요건|기준",question):track_ids=[]
    wanted=list(dict.fromkeys([*track_ids,*[key for key in source_ids if key.startswith("cwnu:")]]))[:16]
    literal_ids=[k for k in source_ids if k.startswith("pdf19:")]
    page_ids=[int(m[1]) for k in wanted if (m:=re.fullmatch(r"cwnu:changwon:2026:p(\d+)",k))]
    pages=set();sources=[];records=[];size=0
    def include(key,page,row):
        nonlocal size
        row["원본PDF면"]=page
        length=len(json.dumps(row,ensure_ascii=False,separators=(",",":")).encode())
        if size+length>12500:return
        size+=length;records.append(row);sources.append({"id":key,"page":page});pages.add(page)
    with knowledge.session() as session:
        indexed={row["r"]["id"]:row["r"] for row in run(session,FETCH,ids=wanted)} if wanted else {}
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
        page=r["page"]
        if r["kind"]=="학점구조":
            row={"학과":r["department"] or r.get("name",""),"이수유형":r["track"],**track_values(r)}
        elif r["kind"]=="교과목":
            row={k:r.get(v) for k,v in {"학과":"department","과목":"name","학수번호":"code","영문명":"english",
                                         "이수구분":"category","학점":"credits","학년":"year","학기":"term"}.items()}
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
    # Keeping the originally displayed location separate prevents an expanded search from shifting a citation.
    if history and history[-1].get("pages"):
        h=history[-1]
        previous_pages=h["pages"]
        if h.get("document")!="university-2026":
            previous_pages=[p+(32 if p<=13 else 245) for p in previous_pages if 1<=p<=19]
        packet["직전답변의원본PDF면"]=previous_pages
    if audit:
        packet["현재제출파일"]={"프로필":audit.get("profile"),"전체판정":audit.get("status"),
                            "요건":audit.get("rules",[])[:16]}
    return packet,sorted(pages),sources

"""Local chat and transcript entry points."""
from contextlib import aclosing, asynccontextmanager, suppress
from pathlib import Path
import asyncio
import json
import os
import logging

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from .chat import answer
from .chat_rooms import ChatRooms, RoomProblem
from .audit_context import AuditResults
from .models import Models, RC12_TAG
from .model_queue import ModelSlots, observed_answer
from .retrieval import Knowledge
from .store import ROOT, SOURCE, connection
from .transcript import audit

class Question(BaseModel):
    question: str = Field(min_length=1,max_length=3000)
    audit_id: str | None = Field(default=None,max_length=80)
    previous_question: str = Field(default="",max_length=3000)
    conversation_id: str | None = Field(default=None,min_length=20,max_length=80)


@asynccontextmanager
async def lifespan(app):
    driver,database=connection()
    app.state.knowledge=await asyncio.to_thread(Knowledge,driver,database)
    if os.environ.get("V3_UNIVERSITY_GRAPH")=="1":
        from .university_query import UniversityKnowledge
        app.state.knowledge.university=await asyncio.to_thread(UniversityKnowledge,app.state.knowledge)
    app.state.models=ModelSlots(Models(), RC12_TAG)
    app.state.build=os.environ.get("V3_BUILD_ID","")
    runtime_dir=os.environ.get("V3_AUDIT_RUNTIME_DIR")
    app.state.audits=AuditResults(runtime_dir=runtime_dir)
    app.state.rooms=ChatRooms(runtime_dir=runtime_dir)
    async def expire_audits():
        while True:
            await asyncio.sleep(60)
            await asyncio.to_thread(app.state.audits.prune)
            await asyncio.to_thread(app.state.rooms.prune)
    cleanup = asyncio.create_task(expire_audits())
    try: yield
    finally:
        cleanup.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup
        app.state.rooms.close()
        app.state.audits.close()
        await app.state.models.close()
        driver.close()


app=FastAPI(title="국립창원대학교 교육과정",lifespan=lifespan)


@app.get("/")
def home():
    return FileResponse(ROOT/"web"/"index.html")


@app.get("/answer-view.js")
def answer_view():
    return FileResponse(ROOT/"web"/"answer-view.js",media_type="text/javascript")


@app.get("/source.pdf")
def source_file():
    return FileResponse(SOURCE,media_type="application/pdf")


@app.get("/university-source.pdf")
def university_source():
    return FileResponse(ROOT/"sources"/"curriculum-2026-full.pdf",media_type="application/pdf")


@app.get("/api/departments")
def departments():
    university=getattr(app.state.knowledge,"university",None)
    if not university:return ["컴퓨터공학과"]
    from .university_graph import DEPARTMENTS
    titles=[]
    for s in university.scopes:
        if s["kind"] in DEPARTMENTS:
            options=[name for name,(parent,_) in university.session_profiles.items() if parent==s["title"]]
            titles.extend(options or [s["title"]])
    return titles


@app.get("/api/health")
def health():
    models=app.state.models
    return {**({"university_pages":615,"excerpt_pages":19,"university_offering_rows":sum(len(v) for v in app.state.knowledge.university.by_code.values()),"university_edition":app.state.knowledge.university.edition} if hasattr(app.state.knowledge,'university') else {}),"source_pages":615 if hasattr(app.state.knowledge,'university') else 19,"courses":len(app.state.knowledge.courses),"models":{k:v.model for k,v in models.roles.items()},
            "build":app.state.build,"answer_mode":"grounded_llm_stream",
            "interview_graph":{"edition":app.state.knowledge.interview_edition,
                               "policies":len(app.state.knowledge.interview_policies)},"query_topics":sorted(app.state.knowledge.query_topics),
            "distilled_planner":{"configured":bool(getattr(models,"student_url","")),
                                 "base":getattr(models,"student_spec",{}).get("base"),
                                 "adapter":getattr(models,"student_spec",{}).get("adapter_sha256")}}


@app.get("/api/pages/{page}")
def source_page(page:int):
    data=app.state.knowledge.page(page)
    if not data: raise HTTPException(404,"해당 쪽이 없습니다.")
    return data


@app.post("/api/chat")
async def chat(item:Question):
    started=asyncio.get_running_loop().time()
    if not item.question.strip():raise HTTPException(422,"질문이 필요합니다.")
    result=app.state.audits.get(item.audit_id) if item.audit_id else None
    if item.audit_id and result is None:
        raise HTTPException(410,"판정 결과가 만료됐습니다. 엑셀을 다시 판정해 주세요.")
    question=item.question.strip()
    ticket=None
    if "conversation_id" in item.model_fields_set:
        try:ticket=app.state.rooms.begin(item.conversation_id,question,item.audit_id)
        except RoomProblem as exc:raise HTTPException(exc.status,detail=exc.detail) from exc
    def frame(event,data):
        return f"event: {event}\ndata: {json.dumps(data,ensure_ascii=False)}\n\n"
    async def events():
        parts=[]
        previous="" if ticket else item.previous_question
        stream=observed_answer(answer,app.state.knowledge,app.state.models,question,result,previous,
                               stream_start=started,room_history=ticket.turns if ticket else None)
        try:
            if ticket:yield frame("conversation",{"id":ticket.room})
            async with aclosing(stream) as source:
                async for event,payload in source:
                    if ticket and event=="delta":parts.append(payload["text"])
                    if ticket and event=="done":
                        payload["conversation"]=app.state.rooms.finish(ticket,question,"".join(parts),payload["trace"])
                    if event in ("done","error") and (event=="error" or payload["timings"].get("total_ms",0)>=8000):
                        logging.getLogger("uvicorn.error").info("chat_latency %s",json.dumps({"build":app.state.build,"event":event,"stage":payload.get("stage"),"code":payload.get("code"),"routes":payload["trace"].get("routes",[]),"timings":payload["timings"]},ensure_ascii=False))
                    yield frame(event,payload)
        finally:
            if ticket:app.state.rooms.release(ticket)
    return StreamingResponse(events(),media_type="text/event-stream",headers={"Cache-Control":"no-store, no-transform","X-Accel-Buffering":"no"})


@app.post("/api/audit")
async def transcript(response:Response,workbook:UploadFile=File(...),year:int=Form(...),track:str=Form(...),admission:str=Form(...),
                     mode:str=Form(...),complete:bool=Form(True),english_exempt:bool=Form(False),international:bool=Form(False),department:str=Form('컴퓨터공학과')):
    from .query_trace import queries
    response.headers["Cache-Control"] = "no-store"
    raw=await workbook.read(12*1024**2+1)
    await workbook.close()
    audit_queries=[]
    trace_token=queries.set(audit_queries)
    try:
        args=dict(year=year,track=track,admission=admission,mode=mode,complete=complete,english_exempt=english_exempt,international=international)
        if department=="컴퓨터공학과":
            result=await asyncio.to_thread(audit,app.state.knowledge,raw,**args)
        else:
            if not hasattr(app.state.knowledge,"university"):raise ValueError("전체 편람 그래프가 필요합니다.")
            from .university_audit import audit as audit_department
            result=await asyncio.to_thread(audit_department,app.state.knowledge,raw,department,**args)
        result['audit_trace']={'operation':'졸업요건 계산','department':department,'executed_cypher':audit_queries,
                               'rules':[r['key'] for r in result.get('rules',[])],'source_pages':result.get('pages',[]),
                               'coursework_status':result['coursework_status'],'graduation_certification':result['graduation_certification']}
        ticket=app.state.audits.put(result)
        return {**{k:v for k,v in result.items() if not k.startswith("_")},"audit_id":ticket}
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    finally:
        queries.reset(trace_token)

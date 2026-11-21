"""Local chat and transcript entry points."""
from contextlib import asynccontextmanager
from pathlib import Path
import asyncio
import json

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from .chat import answer
from .models import Models
from .retrieval import Knowledge
from .store import ROOT, SOURCE, connection
from .transcript import audit

class Question(BaseModel):
    question: str = Field(min_length=1,max_length=3000)


@asynccontextmanager
async def lifespan(app):
    driver,database=connection()
    app.state.knowledge=await asyncio.to_thread(Knowledge,driver,database)
    app.state.models=Models()
    try: yield
    finally:
        await app.state.models.close()
        driver.close()


app=FastAPI(title="컴퓨터공학과 교육과정",lifespan=lifespan)


@app.get("/")
def home():
    return FileResponse(ROOT/"web"/"index.html")


@app.get("/source.pdf")
def source_file():
    return FileResponse(SOURCE,media_type="application/pdf")


@app.get("/api/health")
def health():
    return {"source_pages":19,"courses":len(app.state.knowledge.courses),"models":{k:v.model for k,v in app.state.models.roles.items()}}


@app.get("/api/pages/{page}")
def source_page(page:int):
    data=app.state.knowledge.page(page)
    if not data: raise HTTPException(404,"해당 쪽이 없습니다.")
    return data


@app.post("/api/chat")
async def chat(item:Question):
    if not item.question.strip():raise HTTPException(422,"질문이 필요합니다.")
    async def events():
        async for event,payload in answer(app.state.knowledge,app.state.models,item.question.strip()):
            yield f"event: {event}\ndata: {json.dumps(payload,ensure_ascii=False)}\n\n"
    return StreamingResponse(events(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})


@app.post("/api/audit")
async def transcript(workbook:UploadFile=File(...),year:int=Form(...),track:str=Form(...),admission:str=Form(...),
                     mode:str=Form(...),complete:bool=Form(True),english_exempt:bool=Form(False),international:bool=Form(False)):
    raw=await workbook.read(12*1024**2+1)
    await workbook.close()
    try:
        return await asyncio.to_thread(audit,app.state.knowledge,raw,year=year,track=track,admission=admission,
                                       mode=mode,complete=complete,english_exempt=english_exempt,international=international)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc

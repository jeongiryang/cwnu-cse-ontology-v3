"""Reconstruct evidence after capture without generating another student's answer."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from unittest.mock import patch

from curriculum import chat, writer_evidence
from curriculum.audit_scope import CSE, is_cse, scope_ticket
from curriculum.conversation import interpret
from curriculum.grounding import academic_focus
from curriculum.models import Models
from curriculum.retrieval import Knowledge
from curriculum.store import connection
from curriculum.transcript import audit


class LookupOnly(Models):
    async def generate(self,*args,**kwargs):
        raise ValueError("Capture used a different lookup path")

    async def stream(self,*args,**kwargs):
        raise AssertionError("Evidence replay must not call a writer")
        yield


def unpack_sheet(root, directory, metadata, knowledge):
    file=root/metadata["file"]
    if not file.is_file() and metadata.get("reconstructed"):file=directory/"fixtures"/file.name
    raw=file.read_bytes()
    if sha256(raw).hexdigest()!=metadata["sha256"]:raise ValueError("Workbook changed")
    form=dict(metadata["form"])
    form["year"]=int(form["year"])
    for field in ("complete","english_exempt","international"):form[field]=str(form.get(field,field=="complete")).lower()=="true"
    department=form.pop("department",CSE)
    if not is_cse(department):
        return scope_ticket(department,form["track"])
    return {**audit(knowledge,raw,**form),"department":CSE,"supported":True}


async def run(args):
    driver,db=connection()
    knowledge=Knowledge(driver,db)
    if os.environ.get("V3_UNIVERSITY_GRAPH")=="1":
        from curriculum.university_query import UniversityKnowledge
        knowledge.university=UniversityKnowledge(knowledge)
    models=LookupOnly()
    directory=args.run
    sheets=json.loads((directory/"sheets.json").read_bytes())
    ledgers={}
    only=set(json.loads(args.only.read_bytes())) if args.only else None
    try:
        with args.output.open("w",encoding="utf8") as out:
            for line in (directory/"responses.jsonl").read_bytes().splitlines():
                row=json.loads(line)
                if only is not None and row["key"] not in only:continue
                observed={}
                fields=row.get("fields",[])
                archived=(row.get("writer") or {}).get("evidence_sha256")
                fixture=row["fixture"]
                if fixture and fixture not in ledgers:ledgers[fixture]=unpack_sheet(args.release,directory,sheets[fixture],knowledge)
                prior=row.get("prior") or {}
                anchor=prior.get("followup_anchor","")
                context={}
                if "room_state" in row:
                    from curriculum.chat_rooms import ChatRooms
                    history=[]
                    if prior:
                        temporary=ChatRooms()
                        try:
                            ticket=temporary.begin(None,row["primer"])
                            temporary.finish(ticket,row["primer"],prior["answer"],prior["trace"])
                            history=temporary.begin(ticket.room,row["question"]).turns
                        finally:temporary.close()
                    context={"room_history":history}
                    anchor=""
                if not row.get("done"):
                    observed={"match":False,"error":row.get("error")}
                elif "parameterized" in row.get("routes",[]):
                    ids=row["evidence_ids"]
                    records=knowledge.fetch(ids)
                    if archived:
                        _,question=interpret(knowledge,row["question"],anchor,ledgers.get(fixture))
                        focus=academic_focus(knowledge,question)
                        packet,visible=writer_evidence.passage_packet(records,row["intent_route"]=="document",focus.writing_sources)
                        signature=writer_evidence.evidence_signature(question,packet,row["source_pages"],row.get("interview_refs"))
                        observed={"match":signature==archived and ids==[r["id"] for r in visible],
                                  "packet":packet,"verification":"writer_input_sha256"}
                    else:
                        # Earlier recordings did not store intent. Exclude long document passages
                        # when the quote could have used a different truncation policy.
                        left=6800
                        short=[]
                        uncertain=False
                        for rec in records:
                            if left<=0:break
                            limit=min(left,650)
                            uncertain|=rec["kind"]=="원문" and len(rec["text"])>limit
                            entry=f"[발췌 {rec['page']}쪽] {rec['text'][:limit]}"
                            short.append(entry);left-=len(entry)
                        observed={"match":not uncertain and ids==[r["id"] for r in records[:len(short)]],
                                  "packet":{"원문":short},"verification":"source_ids_and_visible_passages"}
                else:
                    async def intercept(models,question,packet,pages,trace,timings,elapsed):
                        observed.update(packet=packet,question_after_routing=question,
                                        match=fields==trace.get("fields",[]) and
                                        row["evidence_ids"]==[r["id"] for r in trace.get("evidence",[])] and
                                        row["routes"]==trace.get("routes"))
                        if archived:
                            presentation=(trace.get("conversation") or {}).get("presentation_request")
                            delivered=question+"\n현재 요청한 설명 방식: "+presentation if presentation else question
                            signature=writer_evidence.evidence_signature(delivered,packet,pages,trace.get("interview_refs"))
                            observed.update(match=observed["match"] and signature==archived,verification="writer_input_sha256")
                        else:observed["verification"]="source_ids_routes_and_fields"
                        return
                        yield
                    with patch.object(chat,"generate_body",intercept):
                        async for event,payload in chat.answer(knowledge,models,row["question"],ledgers.get(fixture),anchor,**context):
                            if event=="error":observed.update(match=False,error=payload.get("detail"))
                out.write(json.dumps({"key":row["key"],"id":row["id"],**observed},ensure_ascii=False,separators=(",",":"))+"\n")
    finally:
        await models.close()
        driver.close()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("run",type=Path);p.add_argument("release",type=Path);p.add_argument("output",type=Path);p.add_argument("--only",type=Path)
    asyncio.run(run(p.parse_args()))

"""Reconstruct evidence after capture without generating another student's answer."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from curriculum import chat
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
    for field in ("complete","english_exempt","international"):form[field]=form[field]=="true"
    return audit(knowledge,raw,**form)


async def run(args):
    driver,db=connection()
    knowledge=Knowledge(driver,db)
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
                if not row.get("done"):
                    observed={"match":False,"error":row.get("error")}
                elif "parameterized" in row.get("routes",[]):
                    ids=row["evidence_ids"]
                    records=knowledge.fetch(ids)
                    observed={"match":ids==[r["id"] for r in records],"recorded_source_rows":records}
                else:
                    fixture=row["fixture"]
                    if fixture and fixture not in ledgers:ledgers[fixture]=unpack_sheet(args.release,directory,sheets[fixture],knowledge)
                    async def intercept(models,question,packet,pages,trace,timings,elapsed):
                        observed.update(packet=packet,question_after_routing=question,
                                        match=fields==trace.get("fields",[]) and
                                        row["evidence_ids"]==[r["id"] for r in trace.get("evidence",[])] and
                                        row["routes"]==trace.get("routes"))
                        return
                        yield
                    anchor=(row.get("prior") or {}).get("followup_anchor","")
                    with patch.object(chat,"generate_body",intercept):
                        async for event,payload in chat.answer(knowledge,models,row["question"],ledgers.get(fixture),anchor):
                            if event=="error":observed.update(match=False,error=payload.get("detail"))
                out.write(json.dumps({"key":row["key"],"id":row["id"],**observed},ensure_ascii=False,separators=(",",":"))+"\n")
    finally:
        await models.close()
        driver.close()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("run",type=Path);p.add_argument("release",type=Path);p.add_argument("output",type=Path);p.add_argument("--only",type=Path)
    asyncio.run(run(p.parse_args()))

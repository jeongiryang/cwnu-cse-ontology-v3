"""Inspect the frozen router and actual graph rows, stopping at the first model call."""
import argparse
import asyncio
import json
from pathlib import Path
from unittest.mock import patch

from curriculum import chat
from curriculum.retrieval import Knowledge
from curriculum.store import connection
from curriculum.university_query import UniversityKnowledge


class FirstModelCall:
    async def plan(self,*args,**kwargs):
        raise RuntimeError("review boundary: intent model")

    async def generate(self,role,*args,**kwargs):
        raise RuntimeError("review boundary: "+role)


async def inspect(cases,output):
    driver,database=connection()
    result=[]
    try:
        knowledge=Knowledge(driver,database)
        knowledge.university=UniversityKnowledge(knowledge)
        for scenario in json.loads(cases.read_bytes()):
            anchor=""
            for number,turn in enumerate(scenario["turns"],1):
                capture={"scenario":scenario["id"],"turn":number,"question":turn["question"],
                         "incoming_anchor":anchor,"expected":turn["expected"],"expected_source":turn["pages"]}
                async def stop_at_writer(models,question,packet,pages,trace,timings,elapsed):
                    capture.update(lookup_question=question,packet=packet,pages=pages,route=trace["routes"])
                    return
                    yield
                with patch.object(chat,"generate_body",stop_at_writer):
                    async for event,data in chat.answer(knowledge,FirstModelCall(),turn["question"],previous_question=anchor):
                        if event=="done":
                            anchor=data["trace"].get("followup_anchor","")
                            capture["outgoing_anchor"]=anchor
                        elif event=="error":
                            capture["unobserved_after"]=data.get("detail")
                            anchor=""
                result.append(capture)
        output.write_text("".join(json.dumps(v,ensure_ascii=False,separators=(",",":"))+"\n" for v in result),encoding="utf8")
        print("Graph lookup observable in",sum("packet" in v for v in result),"of",len(result),"turns; no model answer generated")
    finally:
        driver.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("cases",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    asyncio.run(inspect(args.cases,args.output))

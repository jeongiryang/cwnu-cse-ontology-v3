"""Exercise the actual upload, room, graph and SSE routes; the test observer records the writer's inputs."""
from pathlib import Path
import json
import os
from types import SimpleNamespace
import unittest

from fastapi.testclient import TestClient

from curriculum import web
from curriculum.models import RC12_TAG


class WriterObserver:
    def __init__(self):
        self.roles={"answer":SimpleNamespace(model=RC12_TAG)}
        self.last=None

    async def stream(self, messages, **options):
        self.last=messages
        yield "모의"
        yield " 출력"


@unittest.skipUnless(os.environ.get("V3_UNIVERSITY_GRAPH")=="1" and os.environ.get("V3_NEO4J_CONFIG"),
                     "Requires a private copy of the handbook graph")
class PersonalScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(web.app)
        cls.client.__enter__()
        cls.models=web.app.state.models
        cls.observer=WriterObserver()
        web.app.state.models=cls.observer
        cls.root=Path(__file__).resolve().parents[2]

    @classmethod
    def tearDownClass(cls):
        web.app.state.models=cls.models
        cls.client.__exit__(None,None,None)

    def upload(self,department):
        spec=json.loads((self.root/"evaluation/university/sheets.json").read_bytes())["UNI-X03"]
        with (self.root/spec["file"]).open("rb") as workbook:
            response=self.client.post("/api/audit",data={**spec["form"],"department":department},files={"workbook":("record.xlsx",workbook)})
        response.raise_for_status()
        return response.json()

    def ask(self,question,ticket=None,room=None):
        payload={"question":question,"conversation_id":room}
        if ticket:payload["audit_id"]=ticket
        self.observer.last=None
        response=self.client.post("/api/chat",json=payload)
        response.raise_for_status()
        events=[(a[7:],json.loads(b[6:])) for part in response.text.strip().split("\n\n") for a,b in [part.splitlines()]]
        self.assertEqual(events[-1][0],"done",str(events[-1])[:400])
        self.assertEqual("".join(v["text"] for tag,v in events if tag=="delta"),"모의 출력")
        self.assertEqual(events[-1][1]["trace"]["writer"]["source"],"model_stream")
        return events[-1][1]["trace"],self.observer.last[-1]["content"],dict(events)["conversation"]["id"]

    def test_all_departments_can_read_public_policy(self):
        options=self.client.get("/api/departments").json()
        self.assertIn("간호학과",options)
        self.assertIn("경영학과",options)
        r,text,_=self.ask("간호학과 단일전공의 졸업 총학점이 몇 학점인가요?")
        self.assertIn("university_tracks",r["routes"])
        self.assertTrue(r["executed_cypher"])
        self.assertIn("간호학과",text)

    def test_other_upload_never_calculates_and_mixed_question_still_reads_public_rows(self):
        obj=self.upload("경영학과")
        self.assertFalse(obj["supported"])
        self.assertFalse({"recognized","graduation_certification","coursework_status","audit_trace"} & obj.keys())
        trace,text,_=self.ask("제 성적표의 인정 총학점과 경영학과의 졸업 기준을 같이 알려 주세요.",obj["audit_id"])
        self.assertEqual(trace["routes"],["audit_scope"])
        self.assertTrue(trace["executed_cypher"])
        self.assertIn("졸업총학점",text)
        self.assertNotIn("제출한 파일의 판정",text)

    def test_stale_ticket_and_public_followup(self):
        ticket=web.app.state.audits.put({"department":"경영학과","source_document":"university-2026",
                "recognized":[{"name":"다른학생개인기록","credits":19}],"rules":[{"earned":19}],"profile":"개인정보"})
        tr,txt,room=self.ask("제 경영학과 엑셀에서 경영통계로 실제 인정된 학점은 얼마예요?",ticket)
        self.assertEqual(tr["routes"],["audit_scope"])
        tr,txt,_=self.ask("성적표 말고 편람 기준으로 그 수업 권장 편성 학년과 학기는요?",ticket,room)
        self.assertNotIn("audit_scope",tr["routes"])
        self.assertTrue(tr["executed_cypher"])
        self.assertIn("경영통계",txt)
        self.assertNotIn("다른학생개인기록",txt)

    def test_text_only_and_change_of_subject(self):
        tr,txt,room=self.ask("저는 경영학과 학생인데 130학점 들었어요. 이걸로 저 졸업 가능한가요?")
        self.assertEqual(tr["routes"],["audit_scope"])
        self.assertIn("경영학과",txt)
        self.assertNotIn("제출한 파일의 판정",txt)
        tr,txt,_=self.ask("새 질문이에요. 법학과 단일전공의 졸업 총학점은?",room=room)
        self.assertIn("university_tracks",tr["routes"])
        self.assertTrue(tr["evidence"])

    def test_ambiguous_student_and_major_reply(self):
        tr,_,room=self.ask("저 128학점 들었는데 이번에 졸업 가능한가요?")
        self.assertEqual(tr["conversation"]["missing"],"개인 판정 대상 학과")
        tr,txt,_=self.ask("간호학과요",room=room)
        self.assertEqual(tr["routes"],["audit_scope"])
        self.assertIn("간호학과",txt)

    def test_cse_file_still_computes_coursework_and_certification(self):
        obj=self.upload("컴퓨터공학과")
        self.assertTrue(obj["supported"])
        self.assertIn(obj["coursework_status"],("충족","미충족","확인 필요"))
        self.assertEqual(obj["graduation_certification"]["status"],"확인 필요")
        tr,txt,_=self.ask("제 성적표의 이수요건 판정과 졸업인증도 확정인지 알려 주세요.",obj["audit_id"])
        self.assertEqual(tr["routes"],["audit"])
        self.assertIn("졸업인증",txt)
        tr,_,_=self.ask("법학과 단일전공의 졸업 총학점은?",obj["audit_id"])
        self.assertIn("university_tracks",tr["routes"])

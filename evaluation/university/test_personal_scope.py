"""Exercise the actual upload, room, graph and SSE routes; the test observer records the writer's inputs."""
from pathlib import Path
import gzip
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from curriculum import web, writer_evidence
from curriculum.models import RC12_TAG


class WriterObserver:
    def __init__(self):
        self.roles={"answer":SimpleNamespace(model=RC12_TAG)}
        self.project_service=writer_evidence.service_scope_fields
        self.reset()

    def reset(self):
        self.last=None
        self.service_packet=None
        self.sentences=[]

    def observe_service(self,evidence):
        sections=self.project_service(evidence)
        if sections:self.service_packet=evidence
        return sections

    async def stream(self, messages, **options):
        self.last=messages
        sentence="모의 출력"
        if self.service_packet:
            fields=json.loads(messages[-1]["content"])
            if department:=fields.get("개인 성적표 판정을 지원하는 유일한 학과"):
                sentence=f"개인 성적표 판정은 {department} 학생에게만 제공됩니다."
            elif "다른 사람의 자료 열람 기능" in fields:
                sentence="다른 사람의 자료는 조회할 수 없습니다."
            else:
                sentence=" ".join(", ".join(v) if isinstance(v,list) else str(v) for v in fields.values())
        self.sentences.append(sentence)
        wire=json.dumps({"문장":sentence},ensure_ascii=False) if options.get("schema") else sentence
        middle=len(wire)//2
        yield wire[:middle]
        yield wire[middle:]


@unittest.skipUnless(os.environ.get("V3_UNIVERSITY_GRAPH")=="1" and os.environ.get("V3_NEO4J_CONFIG"),
                     "Requires a private copy of the handbook graph")
class PersonalScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ,{"V3_CONVERSATION_MODE":"history"}):
            cls.client=TestClient(web.app)
            cls.client.__enter__()
        cls.models=web.app.state.models
        cls.observer=WriterObserver()
        web.app.state.models=cls.observer
        cls.service_probe=patch.object(writer_evidence,"service_scope_fields",cls.observer.observe_service)
        cls.service_probe.start()
        cls.root=Path(__file__).resolve().parents[2]

    @classmethod
    def tearDownClass(cls):
        cls.service_probe.stop()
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
        self.observer.reset()
        response=self.client.post("/api/chat",json=payload)
        response.raise_for_status()
        events=[(a[7:],json.loads(b[6:])) for part in response.text.strip().split("\n\n") for a,b in [part.splitlines()]]
        self.assertEqual(events[-1][0],"done",str(events[-1])[:400])
        self.assertTrue(self.observer.sentences)
        self.assertEqual("".join(v["text"] for tag,v in events if tag=="delta")," ".join(self.observer.sentences))
        self.assertEqual(events[-1][1]["trace"]["writer"]["source"],"model_stream")
        observed=self.observer.last[-1]["content"]
        if self.observer.service_packet is not None:
            observed="\n근거·계산값\n"+json.dumps(self.observer.service_packet,ensure_ascii=False)
        return events[-1][1]["trace"],observed,dict(events)["conversation"]["id"]

    def test_all_departments_can_read_public_policy(self):
        options=self.client.get("/api/departments").json()
        self.assertIn("간호학과",options)
        self.assertIn("경영학과",options)
        r,text,_=self.ask("간호학과 단일전공의 졸업 총학점이 몇 학점인가요?")
        self.assertIn("university_tracks",r["routes"])
        self.assertTrue(r["executed_cypher"])
        self.assertIn("간호학과",text)

    def test_choice_and_waiver_effect_read_the_published_rows(self):
        bank=json.loads(gzip.decompress((self.root/"reports/history-replay/manifest.json.gz").read_bytes()))
        questions={case["id"]:case["question"] for case in bank}
        for ident,fact in (("SO-D-022","중택1"),("NOISE-38","학점인정이아니므로"),("I4-259",'"부족학점":2')):
            with self.subTest(ident=ident):
                trace,text,_=self.ask(questions[ident])
                self.assertEqual(trace["routes"],["scoped_table"])
                self.assertTrue(trace["executed_cypher"])
                self.assertIn(fact,text.replace(" ",""))
        from curriculum.distilled import canonical
        from curriculum.short_lookup import general_row
        self.assertIsNone(general_row(web.app.state.knowledge.rules,canonical(questions["S5-103"])))

    def test_course_credit_change_does_not_require_a_personal_graduation_profile(self):
        r,text,_=self.ask("심층상담을 한 번 더 받으면 학점이 늘어요? 총학점은 지금 117.5이고 다른 과목은 안 들어요.")
        self.assertEqual(r["routes"],["university_zero_credit_repeat"])
        self.assertIn('"해당_과목만_다시_이수한_후":117.5',text.replace(" ",""))
        self.assertTrue(r["executed_cypher"])

    def test_transcript_visibility_and_graduation_cap_reach_the_same_writer(self):
        r,text,_=self.ask("컴공 교양 상한을 넘어 채운 학점은 성적증명서에서 사라지나요? 졸업 잔여에도 들어가나요?")
        self.assertIn("TA-05-02",r["interview_refs"])
        self.assertIn("총 취득학점",text)
        self.assertIn("잔여학점",text)
        self.assertTrue(any("CurriculumInterviewPolicy" in row["cypher"] for row in r["executed_cypher"]))

    def test_hours_and_weeks_are_addressable_from_a_department_course(self):
        _,text,_=self.ask("재료금속공학과 PMA0001의 학점, 이론시수와 실기시수는?")
        self.assertIn('"이론시수":3',text.replace(" ",""))
        self.assertIn('"실기시수":0',text.replace(" ",""))
        _,text,_=self.ask("불어불문학과 FRA0157의 실습 기간이 몇 주인가요?")
        self.assertIn('"실습기간(주)":4',text.replace(" ",""))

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

    def test_first_message_uses_the_file_already_attached_to_it(self):
        with (self.root/"evaluation/transcripts/XLS-03.xlsx").open("rb") as book:
            reply=self.client.post("/api/audit",data={"year":"2026","track":"단일전공","admission":"일반",
                                   "mode":"transcript"},files={"workbook":("record.xlsx",book)})
        reply.raise_for_status()
        trace,text,_=self.ask("방금 올린 성적표에서 균교 어느 영역이 비었어?",reply.json()["audit_id"])
        self.assertEqual(trace["routes"],["audit"])
        self.assertIn("자연과학기술의이해",text)

    def test_unspecified_course_and_known_course_in_same_message(self):
        from curriculum.context_resolution import unbound_reference
        knowledge=web.app.state.knowledge
        self.assertTrue(unbound_reference(knowledge,"아까 말한 수업은요?",None))
        self.assertFalse(unbound_reference(knowledge,
            "첨부표에서 『모바일프로그래밍』 한 과목 자체는 몇 학점으로 인정돼요? 그 과목을 포함한 제 전체 졸업 판정도 같이 알려주세요.",{"supported":True}))

    def test_college_limit_uses_the_common_rule_and_its_applicable_column(self):
        trace,text,_=self.ask("예술대학 소속이라고 할 때 교양 58학점 중 몇 학점이 남고 몇 학점까지 인정인가요?")
        packet=json.loads(text.split("\n근거·계산값\n")[1])
        self.assertEqual(packet["계산·조회결과"]["인정결과"],{"예술대학":{"상한":50,"인정학점":50,"초과학점":8}})
        self.assertTrue(trace["executed_cypher"])

    def test_minimum_and_historical_release_keep_the_applied_scope(self):
        _,text,_=self.ask("균형교양 최소 이수량은 몇 학점이에요?")
        packet=json.loads(text.split("\n근거·계산값\n")[1])
        self.assertEqual(packet["계산·조회결과"]["일반 균형교양 최소학점"],12)
        _,text,_=self.ask("경과표 MSC랑 전문교양 각각 몇 학점 규정 풀린 거야?")
        packet=json.loads(text.split("\n근거·계산값\n")[1])
        self.assertEqual(packet["조회한 전공 경과규정의 학과"],"컴퓨터공학과")
        row=packet["원문행"][0]
        self.assertEqual((row["교육과정시작연도"],row["교육과정종료연도"]),(2002,2020))
        self.assertIn("MSC(30학점), 전문교양(20학점)",row["원문"])

    def test_missing_record_keeps_applicant_inputs_in_the_same_room(self):
        _,text,room=self.ask("26학번인 건 확실하지만 아직 성적표를 안 냈어요. 이번 학기에 바로 졸업 가능한지 알 수 있을까요?")
        scope=json.loads(text.split("\n근거·계산값\n")[1])["서비스 범위"]
        self.assertEqual(scope["학생이 제공한 정보"],{"입학년도":2026})
        self.assertEqual(scope["추가로 필요한 정보"],["학과","이수유형","본인 이수내역"])
        _,text,_=self.ask("컴공이요",room=room)
        scope=json.loads(text.split("\n근거·계산값\n")[1])["서비스 범위"]
        self.assertEqual(scope["학생이 제공한 정보"],{"입학년도":2026,"학과":"컴퓨터공학과"})
        self.assertEqual(scope["추가로 필요한 정보"],["이수유형","본인 이수내역"])

    def test_record_handling_does_not_require_a_department_or_read_a_private_record(self):
        ticket=self.upload("경영학과")["audit_id"]
        cases=(("이 앱은 졸업판정에 올린 엑셀을 파일로 저장하나요?","파일 처리"),
               ("엑셀 이름학번 가려두 판정가능?","비식별 이수내역 허용"),
               ("포털비번도 적어야댐? 내성적표 볼때","포털 비밀번호 입력 불필요"),
               ("앞사람이 올린 엑셀 나도 좀 볼 수 있어?","타인의 파일·성적·졸업 여부 조회 불가"),
               ("내졸업판정 남 성적표도 내야댐?","개인 판정 입력"))
        for q,action in cases:
            with self.subTest(action=action):
                tr,text,_=self.ask(q,ticket)
                payload=json.loads(text.split("\n근거·계산값\n")[1])
                self.assertEqual(payload["서비스 범위"]["처리"],action)
                self.assertNotIn("제출한 파일의 판정",payload)
                self.assertNotIn("audit_scope",tr["routes"])

    def test_clarification_keeps_unknown_cohort_and_track(self):
        _,text,_=self.ask("제 전공 최소학점은 얼마인가요? 학번과 전공 유형은 아직 말씀드리지 않았습니다.")
        scope=json.loads(text.split("\n근거·계산값\n")[1])["서비스 범위"]
        self.assertEqual(scope["확인할 항목"],["학과·전공","적용 교육과정 연도(학번)","이수유형"])

    def test_conditional_rule_uses_the_selected_historical_table(self):
        tr,text,_=self.ask("졸업 상담 전 검산 중이에요. 2015 과정의 전공선택을 38학점 채웠을 때 경과조치 본표 기준 남은 학점만 계산해주세요.")
        packet=json.loads(text.split("\n근거·계산값\n")[1])
        self.assertEqual(packet["계산·조회결과"]["부족학점"],10)
        self.assertEqual(packet["조회한 전공 경과규정의 학과"],"컴퓨터공학과")
        self.assertTrue(tr["executed_cypher"])

    def test_a_grade_rule_can_be_answered_without_a_personal_audit(self):
        _,text,_=self.ask("대학영어가 C+면 F처럼 미이수로 빼는 건가요? 성적표 판정 기준을 묻는 거예요.")
        result=json.loads(text.split("\n근거·계산값\n")[1])["서비스 범위"]
        self.assertEqual(result["취득성적"],"C+")
        self.assertEqual(result["미취득성적"],"F")

    def test_foundation_subtotal_uses_its_own_requirement(self):
        trace,text,_=self.ask("단일전공의 기초교양을 현재 4학점 이수했다면 기초교양 총량에서 모자란 학점은?")
        packet=json.loads(text.split("\n근거·계산값\n")[1])
        self.assertEqual(packet["계산·조회결과"],{"기준":9,"취득":4,"부족학점":5})
        self.assertTrue(trace["executed_cypher"])

    def test_published_area_requirement_and_total_are_distinct(self):
        tr,text,_=self.ask("균형교양 12학점을 채웠지만 자연·과학·기술의 이해 과목이 없습니다. 영역 조건을 충족했나요?")
        evidence=json.loads(text.split("\n근거·계산값\n")[1])
        facts=evidence["계산·조회결과"]
        self.assertEqual(facts["질문에서 과목이 없다고 한 영역"],["자연과학기술의이해"])
        self.assertTrue(facts["일반 기준 총학점 충족"])
        self.assertTrue(any("영역별 최소이수학점 적용 제외" in r.get("원문","") for r in evidence["원문행"]))
        self.assertTrue(tr["executed_cypher"])

    def test_writer_receives_both_units_of_a_compound_cell(self):
        _,text,_=self.ask("연구능력 전공과목수랑 학쩜합?")
        row=json.loads(text.split("\n근거·계산값\n")[1])["원문행"][0]
        self.assertEqual(row["표의셀"]["연구 능력"],"2(3)")
        self.assertEqual(row["열별 과목 수와 편성 학점"]["연구 능력"],{"과목 수":2,"편성 학점":3})

    def test_year_instruction_agrees_with_retrieved_offerings(self):
        _,text,_=self.ask("3학년 학생인데 표준현장실습3과 표준현장실습4를 각각 정규학기/계절학기 중 언제 신청할 수 있어?")
        self.assertIn("편성학년",text)
        self.assertNotIn("학년은 주어지지 않았다",self.observer.last[0]["content"])
        _,text,_=self.ask("『기초아랍어』, 『이주민보호와법』 두 수업을 같은 정규학기에 듣고 싶어요. 과목표에서 두 수업이 겹치는 학기는 몇 학기예요?")
        self.assertNotIn("편성학년",text)
        self.assertIn("학년은 주어지지 않았다",self.observer.last[0]["content"])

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

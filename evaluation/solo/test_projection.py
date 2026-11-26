import copy
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
import gzip

from curriculum.personal_courses import personal_course_answer
from curriculum.table_lookup import check_identifier
from curriculum.distilled import canonical
from curriculum.transcript import audit


class ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(__file__).resolve().parents[2]
        with gzip.open(root/"data/curriculum.json.gz","rt",encoding="utf8") as stream:
            nodes=[n["properties"] for n in json.load(stream)["nodes"]]
        cls.k=SimpleNamespace(courses=[r for r in nodes if r.get("kind")=="CourseOffering"],rules=[r for r in nodes if "kind" in r])
        cls.sheets=root/"evaluation/benchmark630/sheets"
        cls.cases={c["id"]:c for c in json.loads((cls.sheets/"cases.json").read_bytes())}

    def ledger(self, ident):
        case=self.cases[ident];args=dict(case["form"])
        args["year"]=int(args["year"])
        for k in ("complete","english_exempt","international"):args[k]=args[k]=="true"
        return audit(self.k,(self.sheets/case["file"]).read_bytes(),**args)

    def test_hypothetical_zero_credit_required_course_and_immutable_original(self):
        actual=self.ledger("XLS-02");original=copy.deepcopy(actual)
        question="내 파일에서 졸업논문을 이수한다고 가정하면 총학점과 졸업 판정이 어떻게 돼?"
        projected=personal_course_answer(self.k,question,actual)[0]
        self.assertEqual("충족",projected["가정후판정"])
        self.assertEqual(130,next(r for r in projected["가정후"] if r["key"]=="total")["earned"])
        self.assertEqual(original,actual)

    def test_excluded_retake_and_ambiguous_repeat(self):
        question="제 파일에서 알고리즘을 새로 이수한다고 가정하면?"
        projected=personal_course_answer(self.k,question,self.ledger("XLS-06"))[0]
        self.assertEqual("충족",projected["가정후판정"])
        self.assertEqual(130,next(r for r in projected["가정후"] if r["key"]=="total")["earned"])
        self.assertEqual("알고리즘",personal_course_answer(self.k,question,self.ledger("XLS-10"))[0]["확인할과목"])

    def test_previously_withdrawn_course_can_earn_credit_in_a_future_projection(self):
        ledger=self.ledger("XLS-13")
        question="제 성적표에서 철회했던 운영체제를 정상 이수해 다시 인정받는다면 전필이 충족돼요?"
        result=personal_course_answer(self.k,question,ledger)[0]
        self.assertEqual((127,130),(result["현재인정총학점"],result["예상인정총학점"]))
        self.assertTrue(result["과목별처리"][0]["가정에서새로산입"])
        after={row["key"]:row for row in result["가정후"]}
        self.assertEqual(0,after["major_required"]["missing"])
        remove=personal_course_answer(self.k,"제 파일에 있는 알고리즘의 이수를 철회한다고 가정하면?",ledger)[0]
        self.assertEqual(3,remove["과목별처리"][0]["철회 가정에서 제외한 인정학점"])

    def test_nonmatching_code_does_not_merge_courses(self):
        question="운영체제가 CDA0027이라고 적었는데 번호가 맞아?"
        reply=check_identifier(self.k,question,canonical(question))
        self.assertEqual({("운영체제","CDA0017"),("알고리즘","CDA0027")},
                         {(r["course_name"],r["course_code"]) for r in reply.rows})

    def test_partial_inventory_has_no_proof_of_absence(self):
        question="제 파일에서 빅데이터가 이수한 걸로 인정됐나요?"
        body=personal_course_answer(self.k,question,self.ledger("XLS-07"))[0]
        self.assertIs(False,body["전체내역"])
        self.assertIs(True,body["파일에행없음"])

    def test_repeated_shortfall_preserves_the_computed_answer(self):
        import asyncio
        from curriculum.distilled_rules import rules_answer
        from curriculum.writer_evidence import generate_body
        question="교양 33학점일 때 부족한 학점을 알려줘"
        result=rules_answer(self.k,question,{})
        self.assertEqual(1,result.facts["부족학점"])

        class Writer:
            roles={"answer":SimpleNamespace(model="test-writer")}
            async def stream(self,messages,**options):
                self.payload=messages[-1]["content"]
                yield "한 학점"
                yield " 더 필요해요."

        async def run():
            writer=Writer()
            transcript=[record async for record in generate_body(writer,question,result.facts,[16],{},{},lambda:0)]
            self.assertIn("부족학점",writer.payload)
            self.assertEqual([("delta",{"text":"한 학점"}),("delta",{"text":" 더 필요해요."})],transcript)
        asyncio.run(run())

    def test_incorrect_scalar_prefix_never_reaches_the_stream(self):
        import asyncio
        from curriculum.writer_evidence import generate_body
        question="자료구조는 몇 학점 과목인가요?"
        row=next(c for c in self.k.courses if c["course_name"]=="자료구조")
        trace={"routes":["distilled"],"fields":["credits"],"evidence":[{"id":row["id"],"page":row["excerpt_page"]}]}
        evidence={"원문행":[{"과목":row["course_name"],"학수번호":row["course_code"],"학점":row["credits"]}]}

        class Writer:
            roles={"answer":SimpleNamespace(model="main"),"lookup_answer":SimpleNamespace(model="lookup")}
            async def stream(self,messages,role="answer",**options):
                if role=="lookup_answer":
                    yield "13학점입니다."
                else:
                    yield "3학점"
                    yield "입니다."

        async def run():
            events=[event async for event in generate_body(Writer(),question,evidence,[17],trace,{},lambda:0)]
            self.assertEqual(["3학점","입니다."],[v["text"] for _,v in events])
            self.assertEqual(trace["writer"]["model"],"main")
            self.assertEqual(trace["writer"]["lookup_retry"]["model"],"lookup")
        asyncio.run(run())

    def test_course_credit_sum_distinguishes_unresolved_rows(self):
        actual=self.ledger("XLS-20")
        answer=personal_course_answer(self.k,"엑셀에서 컴퓨터구조랑 운영체제가 각각 몇 학점 인정됐고 둘만 더하면 얼마야?",actual)
        self.assertEqual(6,answer[0]["인정학점합계"])
        self.assertEqual([3,3],sorted(row["학점"] for row in answer[0]["과목별인정"].values()))
        ambiguous=self.ledger("XLS-10")
        body=personal_course_answer(self.k,"제 파일에서 알고리즘과 운영체제가 각각 몇 학점 이수됐고 두 과목 합계는?",ambiguous)[0]
        self.assertEqual("확인 필요",body["과목별인정"]["알고리즘"]["인정"])
        self.assertIsNone(body["인정학점합계"])

    def test_select_contact_hours_and_regular_term_intersection(self):
        from curriculum.course_planning import workload,timetable
        rows=[dict(course_name="첫 수업",theory_hours=3,practical_hours=1,offering_terms=["1","하계"]),
              dict(course_name="둘째 수업",theory_hours=0,practical_hours=2,offering_terms=["2","하계"])]
        self.assertEqual(["첫 수업"],workload(rows,"실기시간이적은쪽").facts["선택과목"])
        self.assertEqual([],timetable(rows,"같이들을수있는정규학기").facts["공통학기"])

    def test_implicit_reference_only_uses_an_active_ledger(self):
        question="데이타베이스개론이 수강중으로 표시됐어요. 현재 졸업 계산에서 제외되었나요?"
        self.assertIsNone(personal_course_answer(self.k,question,None))
        text=personal_course_answer(self.k,question,self.ledger("XLS-24"))[0]
        self.assertEqual(0,text["인정학점"])
        self.assertIs(False,text["이수인정"])

    def test_hearsay_about_public_courses_is_separate_from_a_private_record(self):
        from curriculum.distilled import other_record_request, service_answer
        public="친구는 졸업논문이 선택인 줄 알아요. 과목표의 이수구분이 뭐예요?"
        self.assertIsNone(service_answer(public,self.k))
        self.assertFalse(other_record_request(public))
        private="친구가 올린 성적표에서 졸업논문을 이수했는지 알려줘."
        self.assertTrue(other_record_request(private))
        self.assertIn("조회 불가",service_answer(private,self.k)["처리"])

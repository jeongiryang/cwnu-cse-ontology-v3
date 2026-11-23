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
        self.assertIn("가정 후 총 130학점·충족",projected)
        self.assertEqual(original,actual)

    def test_excluded_retake_and_ambiguous_repeat(self):
        question="제 파일에서 알고리즘을 새로 이수한다고 가정하면?"
        self.assertIn("가정 후 총 130학점·충족",personal_course_answer(self.k,question,self.ledger("XLS-06"))[0])
        self.assertIn("확인",personal_course_answer(self.k,question,self.ledger("XLS-10"))[0])

    def test_nonmatching_code_does_not_merge_courses(self):
        question="운영체제가 CDA0027이라고 적었는데 번호가 맞아?"
        reply=check_identifier(self.k,question,canonical(question))
        self.assertIn("운영체제의 학수번호는 CDA0017",reply.body)
        self.assertIn("알고리즘의 학수번호는 CDA0027",reply.body)

    def test_partial_inventory_has_no_proof_of_absence(self):
        question="제 파일에서 빅데이터가 이수한 걸로 인정됐나요?"
        body=personal_course_answer(self.k,question,self.ledger("XLS-07"))[0]
        self.assertIn("일부 이수목록",body)

    def test_repeated_shortfall_preserves_the_computed_answer(self):
        from curriculum.distilled import Answer
        from curriculum.conversation import alternate
        track=next(r for r in self.k.rules if r["kind"]=="CurriculumTrack" and r["degree_track"]=="단일전공")
        text="교양 33학점을 이수했으므로 최소 34학점까지 1학점 부족합니다."
        result=Answer(text,[track],["general_total_credits"],route="student_planning")
        for _ in range(5):
            self.assertIn("1학점",alternate("교양 33학점일 때 부족한 학점을 알려줘",text,result))

    def test_course_credit_sum_distinguishes_unresolved_rows(self):
        actual=self.ledger("XLS-20")
        answer=personal_course_answer(self.k,"엑셀에서 컴퓨터구조랑 운영체제가 각각 몇 학점 인정됐고 둘만 더하면 얼마야?",actual)
        self.assertIn("6학점",answer[0])
        self.assertEqual(2,answer[0].count("인정 3학점"))
        ambiguous=self.ledger("XLS-10")
        body=personal_course_answer(self.k,"제 파일에서 알고리즘과 운영체제가 각각 몇 학점 이수됐고 두 과목 합계는?",ambiguous)[0]
        self.assertIn("확인",body)
        self.assertNotIn("합계는",body)

    def test_select_contact_hours_and_regular_term_intersection(self):
        from curriculum.course_planning import workload,timetable
        rows=[dict(course_name="첫 수업",theory_hours=3,practical_hours=1,offering_terms=["1","하계"]),
              dict(course_name="둘째 수업",theory_hours=0,practical_hours=2,offering_terms=["2","하계"])]
        self.assertTrue(workload(rows,"실기시간이적은쪽").body.startswith("첫 수업."))
        self.assertIn("공통 편성 학기가 없습니다",timetable(rows,"같이들을수있는정규학기").body)

    def test_implicit_reference_only_uses_an_active_ledger(self):
        question="데이타베이스개론이 수강중으로 표시됐어요. 현재 졸업 계산에서 제외되었나요?"
        self.assertIsNone(personal_course_answer(self.k,question,None))
        text=personal_course_answer(self.k,question,self.ledger("XLS-24"))[0]
        self.assertIn("0학점",text)
        self.assertIn("제외",text)

    def test_hearsay_about_public_courses_is_separate_from_a_private_record(self):
        from curriculum.distilled import other_record_request, service_answer
        public="친구는 졸업논문이 선택인 줄 알아요. 과목표의 이수구분이 뭐예요?"
        self.assertIsNone(service_answer(public,self.k))
        self.assertFalse(other_record_request(public))
        private="친구가 올린 성적표에서 졸업논문을 이수했는지 알려줘."
        self.assertTrue(other_record_request(private))
        self.assertIn("다른 학생",service_answer(private,self.k))

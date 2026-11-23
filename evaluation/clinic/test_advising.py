from unittest import TestCase
from curriculum.course_constraints import course_constraints
from curriculum.distilled_rules import score_forecast
from curriculum.personal_courses import personal_course_answer
from types import SimpleNamespace


class AdvisingTests(TestCase):
    def setUp(self):
        self.rows=[dict(course_name=n,course_code=c,credits=v,theory_hours=t,practical_hours=p,offering_terms=terms,
                        excerpt_page=17,area="",competency="") for n,c,v,t,p,terms in
                   [("첫수업","CDA9001",2,1,2,["2"]),("둘째수업","CDA9002",3,3,0,["2"]),("상담기록","CDA9003",0,0,0,["1"])]]

    def test_multiple_constraints_and_empty_candidate_set(self):
        ans=course_constraints(self.rows,"첫수업, 둘째수업, 상담기록 중 2학기 편성과 2학점 이하를 동시에 만족하는 것?")
        self.assertTrue(ans.body.startswith("첫수업입니다"))
        self.assertIn("없습니다",course_constraints(self.rows,"첫수업, 둘째수업, 상담기록 중 2학기 편성과 1학점 이하를 동시에 만족하는 것?").body)

    def test_theory_ceiling_is_not_a_floor(self):
        self.assertIsNone(course_constraints(self.rows,"첫수업, 둘째수업 중 이론 2시수 이하이고 실기가 없는 걸 찾아줘"))

    def test_cancellation_binds_to_its_course(self):
        answer=course_constraints(self.rows,"첫수업, 둘째수업, 상담기록 중 둘째수업만 철회하면 남는 학점은?")
        self.assertIn("2학점",answer.body)

    def test_zero_credit_completion_counts_as_one_and_uncertain_rows_block_subtotal(self):
        k=SimpleNamespace(courses=self.rows)
        result=dict(recognized=[dict(code="CDA9003",name="상담기록",credits=0)],issues=[],excluded=[],rules=[{}],pages=[17])
        answer=personal_course_answer(k,"내 엑셀에서 첫수업과 상담기록 중 몇 개가 인정됐나요?",result)
        self.assertIn("1과목",answer[0])
        result["issues"]=[dict(code="CDA9001",name="첫수업",reason="중복")]
        self.assertNotIn("합계는",personal_course_answer(k,"내 파일에서 첫수업과 상담기록의 인정학점 소계는?",result)[0])

    def test_score_gain_is_a_separate_operand(self):
        self.assertEqual(score_forecast("TOEIC 현재 640점, 30점 더 받으면 기준까지 얼마죠?"),(640,30))
        self.assertIsNone(score_forecast("토익 640점과 토익스피킹 130점 중 어느 쪽이 충족인가요?"))

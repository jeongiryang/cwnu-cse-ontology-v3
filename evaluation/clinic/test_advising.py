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
        self.assertEqual(["첫수업"],ans.facts["선택과목"])
        self.assertEqual([],course_constraints(self.rows,"첫수업, 둘째수업, 상담기록 중 2학기 편성과 1학점 이하를 동시에 만족하는 것?").facts["선택과목"])

    def test_theory_ceiling_is_not_a_floor(self):
        self.assertIsNone(course_constraints(self.rows,"첫수업, 둘째수업 중 이론 2시수 이하이고 실기가 없는 걸 찾아줘"))

    def test_cancellation_binds_to_its_course(self):
        answer=course_constraints(self.rows,"첫수업, 둘째수업, 상담기록 중 둘째수업만 철회하면 남는 학점은?")
        self.assertEqual(2,answer.facts["취소후학점"])

    def test_zero_credit_completion_counts_as_one_and_uncertain_rows_block_subtotal(self):
        k=SimpleNamespace(courses=self.rows)
        result=dict(recognized=[dict(code="CDA9003",name="상담기록",credits=0)],issues=[],excluded=[],rules=[{}],pages=[17])
        answer=personal_course_answer(k,"내 엑셀에서 첫수업과 상담기록 중 몇 개가 인정됐나요?",result)
        self.assertEqual(1,answer[0]["인정과목수"])
        result["issues"]=[dict(code="CDA9001",name="첫수업",reason="중복")]
        self.assertIsNone(personal_course_answer(k,"내 파일에서 첫수업과 상담기록의 인정학점 소계는?",result)[0]["인정학점합계"])

    def test_overall_130_credit_check_is_not_a_zero_credit_course_query(self):
        from curriculum.audit_context import select_audit
        result=dict(profile="2026",rules=[dict(key="total",label="총학점",earned=130,required=130,missing=0,status="충족",pages=[16])],
                    issues=[],recognized=[],excluded=[],status="충족",record_complete=True,pages=[16])
        text,_,keys=select_audit("엑셀에서 130학점이 인정되고 충족으로 판정됐는지 확인해 줘요",result)
        self.assertEqual("충족",text["전체판정"])
        self.assertEqual(keys,["total"])

    def test_partial_file_is_not_a_final_failure(self):
        from curriculum.audit_context import select_audit
        result=dict(rules=[dict(key="total",earned=6)],record_complete=False,issues=[],recognized=[],excluded=[],pages=[16])
        text,_,_=select_audit("일부 과목만 써서 냈는데 이 목록으로 졸업 불가 확정인가요?",result)
        self.assertIs(False,text["전체졸업확정가능"])
        self.assertEqual(6,text["확인된총학점"])

    def test_score_gain_is_a_separate_operand(self):
        self.assertEqual(score_forecast("TOEIC 현재 640점, 30점 더 받으면 기준까지 얼마죠?"),(640,30))
        self.assertIsNone(score_forecast("토익 640점과 토익스피킹 130점 중 어느 쪽이 충족인가요?"))

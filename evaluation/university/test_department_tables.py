import json
import os
import unittest

from curriculum.degree_courses import credit_filtered_required, required_credit_condition, waiver_context
from curriculum.department_tables import count_cells, semester_request, table_packet, term_columns
from curriculum.retrieval import Knowledge
from curriculum.store import connection
from curriculum.university_query import UniversityKnowledge


class PrintedCells(unittest.TestCase):
    def test_exemption_in_bounded_history_needs_a_student_statement(self):
        self.assertEqual(waiver_context(["대영 면재받앗고", "졸업 필수 과목은?"]),"면제 적용")
        self.assertEqual(waiver_context(["대영 면제 받았는데", "대영 면제가 취소됐어요"]),"면제 미적용")
        self.assertEqual(waiver_context(["대학영어 면제받으려면 몇 점?"]),"해당 시 적용")
        self.assertEqual(waiver_context(["친구가 대영 면제 받았어요"]),"해당 시 적용")

    def test_combined_and_single_semester_are_separate(self):
        headings = ["1학기", "2학기", "1,2학기", "계절수업", "합계"]
        self.assertEqual(term_columns("양학기 칸은 빼고 2학기와 1학기", headings), ["2학기", "1학기"])
        self.assertEqual(term_columns("계절수업과 1,2학기", headings), ["계절수업", "1,2학기"])
        self.assertEqual(count_cells([("1학기", "2"), ("계절수업", "-"), ("합계", "3")]), {"1학기": 2, "합계": 3})
        self.assertEqual(count_cells([("1학기", "3"), ("계절수업", "-"), ("합계", "3")])["계절수업"], 0)

    def test_printed_legend_is_needed_to_interpret_blank(self):
        plan = {"subjects": ["시험학과"], "table_kind": "핵심역량 연계성", "columns": ["나", "가"], "arithmetic": ""}
        values = json.dumps([["대학 핵심역량", "창의 역량"], ["가", ""], ["나", "◉"]], ensure_ascii=False)
        row = {"kind": "표행", "values": values, "caption": "학과별 편성표"}
        values = table_packet(plan, [row])["조회한 학과 통계표"]["해당 열"]
        self.assertEqual(values["가"], {"원표 기재": "공란"})
        legend = {"kind": "본문", "text": "◉: 연계성 높음, 공란: 연계성 없음"}
        values = table_packet(plan, [row, legend])["조회한 학과 통계표"]["해당 열"]
        self.assertEqual(list(values), ["나", "가"])
        self.assertEqual([v["연계성"] for v in values.values()], ["높음", "없음"])

    def test_counts_are_computed_from_distinct_printed_columns(self):
        headings=["1학기","2학기","1,2학기","계절수업","합계"]
        pairs=[("구분","개설 과목수"),*zip(headings,["8","7","2","3","20"])]
        row={"kind":"표행","values":json.dumps(pairs),"caption":""}
        cases=[
            ("1학기 전용과 2학기 전용 합계",["1학기","2학기"],"선택한 두 열의 합계",{"개설 과목 수":15}),
            ("계절수업을 제외하면 몇 과목?",["합계","계절수업"],"계절 제외 개설 과목 수",17),
            ("1,2학기를 두 번 세나요?",["1,2학기","합계"],"합계와 대조한 각 열의 반영 횟수",1)]
        for question,expected,key,total in cases:
            cols,op=semester_request(question,headings)
            self.assertEqual(cols,expected)
            packet=table_packet({"subjects":["예시"],"columns":cols,"arithmetic":op,"table_kind":"개설현황"},[row])
            self.assertEqual(packet["조회한 학과 통계표"][key],total)

    def test_credit_threshold_uses_each_offering_and_keeps_unknowns(self):
        self.assertEqual(required_credit_condition("전공필수 중 학점이 0인 과목"), ("같음", 0))
        self.assertEqual(required_credit_condition("컴공 전필인데 학점 안 붙는 거 이름 두 개 뭐였지?"), ("같음", 0))
        self.assertEqual(required_credit_condition("컴공0학점 전필 과목명이 머엿죠"), ("같음", 0))
        self.assertEqual(required_credit_condition("2.5학점 이하 전필 과목"), ("이하", 2.5))
        self.assertIsNone(required_credit_condition("성적표에서 2학점 이하 전필 과목이 부족해요?"))
        course = lambda k, value: {"code": k, "name": k, "credits": value}
        rows = [course("A", 0), course("A", 0), course("B", 3), course("C", None), course("D", 0), course("D", 1)]
        plan = {"credit_condition": ("같음", 0), "subjects": ["시험학과"]}
        packet, _ = credit_filtered_required(plan, rows)
        result = packet["조건으로 조회한 전공필수"]
        self.assertEqual(result["해당 과목"], [{"과목": "A", "학점": 0}])
        self.assertEqual(set(result["편성학점 미확인 과목"]), {"C", "D"})


@unittest.skipUnless(os.getenv("V3_NEO4J_CONFIG") and os.getenv("V3_UNIVERSITY_GRAPH") == "1",
                     "Requires the installed private handbook graph")
class DepartmentSourceLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver, database = connection()
        cls.addClassCleanup(driver.close)
        knowledge = Knowledge(driver, database)
        cls.uni = knowledge.university = UniversityKnowledge(knowledge)

    def test_semesters_and_printed_total(self):
        plan = self.uni.select("간호학과 개설현황에서 1학기와 2학기 과목 수 차이와 전체 합계는?")
        packet, rows = self.uni.retrieve(plan)
        statistics = packet["조회한 학과 통계표"]
        self.assertEqual(statistics["선택한 두 열의 차이"]["개설 과목 수"], 6)
        self.assertEqual(statistics["해당 열"]["합계"]["개설 과목 수"], 59)
        self.assertEqual({r["page"] for r in rows}, {218})

    def test_contents_reads_the_same_department_start_and_printed_page(self):
        plan=self.uni.department_location("아까 말한 학과 목차에 219쪽이라고 적혀 있던데 PDF에서는 몇 면으로 가죠?",["스마트오션모빌리티공학과"])
        packet,rows=self.uni.retrieve(plan)
        self.assertEqual(packet["교육과정 시작 위치"]["PDF 뷰어의 첫 면"],227)
        self.assertEqual(packet["교육과정 시작 위치"]["편람에 인쇄된 첫 쪽"],219)
        self.assertIn(227,[r["page"] for r in rows])

    def test_track_specific_course_counts_keep_both_tracks(self):
        plan=self.uni.select("글로벌비즈니스학부 편성 현황의 합계를 낼 때 ‘1,2학기’ 수업을 두 번 더하는 방식인지 궁금해요. 그 칸의 과목 수와 표의 전체를 알려 주세요.")
        packet,_=self.uni.retrieve(plan)
        groups=packet["조회한 학과 통계표"]["트랙별 개설현황"]
        self.assertEqual({g["학과"]:g["해당 열"]["합계"]["개설 과목 수"] for g in groups},{"경제학트랙":30,"금융보험트랙":28})

    def test_requesting_the_total_by_name_uses_the_track_count_rows(self):
        from curriculum.department_tables import OFFERING_COUNT
        self.assertIsNone(OFFERING_COUNT.search("개설과목수강방법"))
        plan=self.uni.select("글로벌비즈니스학부 경제학트랙과 금융보험트랙의 개설 총과목 수를 각각 알려주세요.")
        self.assertEqual(plan["columns"],["합계"])
        packet,rows=self.uni.retrieve(plan)
        groups=packet["조회한 학과 통계표"]["트랙별 개설현황"]
        self.assertEqual({g["학과"]:g["해당 열"]["합계"]["개설 과목 수"] for g in groups},{"경제학트랙":30,"금융보험트랙":28})
        self.assertEqual({r["page"] for r in rows},{170,171})

    def test_day_and_night_without_shift_include_both(self):
        plan = self.uni.select("행정학과(주/야) 개설현황에서 1학기와 2학기 차이랑 전체 합계는?")
        packet, rows = self.uni.retrieve(plan)
        options = packet["조회한 학과 통계표"]["주·야간별 개설현황"]
        self.assertEqual({r["학과"]: r["해당 열"]["합계"]["개설 과목 수"] for r in options},
                         {"행정학과(주간)": 36, "행정학과(야간)": 32})
        self.assertEqual({r["page"] for r in rows}, {132, 133})

    def test_zero_credit_required_courses_use_complete_department_offerings(self):
        packet, rows = self.uni.retrieve(self.uni.select("컴공 전필에서 0학점짜리 과목들 알려줘요"))
        result = packet["조건으로 조회한 전공필수"]
        self.assertEqual({x["과목"] for x in result["해당 과목"]}, {"심층상담", "졸업논문"})
        self.assertTrue(rows)

    def test_prior_cohort_headers_and_distinct_subtotals(self):
        q="그때 적용 표에서 전공 106학점은 전체 졸업학점인가요, 전공 소계인가요? 생명보건학부 교양 소계도 따로 알려줘요."
        plan=self.uni.historical_credits.plan(q,"2020학번 생명보건학부의 졸업학점이 궁금해요.")
        packet,rows=self.uni.retrieve(plan)
        data=packet["입학연도별 이수학점 원표"]["표의 항목"]
        self.assertEqual((data["교양이수학점 소계"],data["전공이수학점 소계"],data["졸업학점"]),(26,106,133))
        self.assertEqual({r["page"] for r in rows},{600})
        self.assertIsNone(self.uni.historical_credits.plan("2022학번 회계 학생인데 제 졸업여부를 성적표로 계산해 주세요"))

    def test_certification_includes_limit_printed_below_category_table(self):
        plan=self.uni.select("산학협력 인증에서 같은 분야를 두 과목 들으면 되나요?")
        packet,rows=self.uni.retrieve(plan)
        self.assertEqual(packet["산학협력 인증 교과목 인정기준"]["같은 교과목 구분에서 인정 가능한 최대 과목 수"],1)
        self.assertEqual({r["page"] for r in rows},{570,575})
        plan=self.uni.select("산학협력 인증에 다른 학과의 캡스톤을 한 과목씩 내면 두 분야인가요?")
        fields=self.uni.retrieve(plan)[0]["산학협력 인증 교과목 인정기준"]
        self.assertEqual(list(fields["학생이 제시한 교과목 구분"]),["캡스톤디자인"])

import json
from pathlib import Path
import unittest

from curriculum.answer_claims import labelled_credits_match, teaching_hours_match, zero_credit_titles_match
from curriculum.audit_evidence import cited_audit_sources, missing_title_offerings
from curriculum.conversation import asks_capabilities
from curriculum.catalogue_writer import source_statement_matches
from curriculum.writer_evidence import service_scope_fields
from curriculum.list_writer import CatalogueSection, stream_catalogue_sections
from evaluation.student_monitor import blocked_cases, evaluate


def example(answer, pages=()):
    return {"error":None,"answer":answer,"trace":{"evidence":[]},"sources":{"pages":list(pages)}}


class GroundedGrades(unittest.TestCase):
    def test_track_name_is_not_a_second_credit_field(self):
        target={"교양":26,"전공":114,"총학점":140}
        self.assertTrue(labelled_credits_match(target,"간호학과 단일전공은 졸업총학점 140학점(전공합계 114학점, 교양합계 26학점)을 이수해야 합니다."))
        self.assertFalse(labelled_credits_match(target,"간호학과 단일전공은 졸업총학점 140학점, 교양합계 26학점을 이수해야 합니다."))

    def test_separate_gaps_and_spoken_equivalents(self):
        expected={"교양":2,"총학점":2}
        for answer in (
            "교양 2학점, 총학점 0학점 부족합니다.",
            "총학점은 충족하지만 교양은 2학점 부족합니다.",
            "교양과 총학점은 32학점과 128학점을 들었고, 영어 2학점은 면제됩니다.",
            "교양과 총학점이 모두 2학점 부족합니다. 그러나 총학점 부족분은 없습니다.",
            "교양이 2학점 부족합니다. 총학점은 확인이 필요합니다.",
        ):
            with self.subTest(answer=answer):
                self.assertFalse(labelled_credits_match(expected,answer,shortfall=True))
        for answer in (
            "교양은 2학점, 졸업 총학점은 2학점 부족합니다.",
            "총학점과 교양학점의 부족분은 각각 2, 2학점입니다.",
            "교양과 총학점이 둘 다 2학점씩 모자라요.",
            "졸업 총학점이 두 학점 모자라고 교양도 두 학점 더 필요해요.",
            "교양은 32/34라 2학점, 총학점은 128/130이라 2학점 부족합니다.",
            "2학점씩 부족한 것은 교양과 총학점입니다.",
        ):
            with self.subTest(answer=answer):
                self.assertTrue(labelled_credits_match(expected,answer,shortfall=True))
        self.assertFalse(labelled_credits_match({"교양":1,"총학점":3},"총학점과 교양이 각각 1학점, 3학점 부족합니다.",shortfall=True))
        self.assertTrue(labelled_credits_match({"교양":1,"총학점":3},"총학점과 교양이 각각 3학점, 1학점 부족합니다.",shortfall=True))

    def test_shortfall_at_the_end_of_a_credit_field(self):
        expected = {"교양": 2, "총학점": 2}
        heading = "교양 인정학점 32 / 필요학점 34 (부족 2), 졸업 총학점 인정 128 / 필요 130"
        self.assertTrue(labelled_credits_match(expected, heading + " (부족 2)", shortfall=True))
        for suffix in ("", " (부족 0)", " (부족 2과목)", " (부족 2/4)", " (부족 2) (부족 0학점)"):
            with self.subTest(suffix=suffix):
                self.assertFalse(labelled_credits_match(expected, heading + suffix, shortfall=True))
        ordered = "총학점 125/130 [부족 5] | 전공 77/78 (부족분 1)"
        self.assertTrue(labelled_credits_match({"전공": 1, "총학점": 5}, ordered, shortfall=True))
        self.assertFalse(labelled_credits_match({"전공": 5, "총학점": 1}, ordered, shortfall=True))

    def test_wrong_label_or_unsupported_source_fails_promotion(self):
        case={"id":"x","expect":{"credit_gaps":{"교양":{"required":34,"earned":32},"총학점":{"required":130,"earned":128}},
                                "critical":True,"document":"excerpt","source_rows":[{"id":"row","page":16}],
                                "pages":[16],"only_pages":True}}
        r=example("교양은 2학점, 총학점은 0학점 부족합니다.",[16])
        r['id']="x"
        r["sources"]["document"]="excerpt"
        r['trace']['evidence']=[{"id":"row","page":16}]
        r['grade'],diff,_=evaluate(case,r)
        self.assertTrue(diff)
        self.assertEqual(blocked_cases([case],[r]),["x"])
        r["answer"]="교양과 총학점 모두 2학점씩 부족합니다."
        self.assertEqual(evaluate(case,r)[0],"pass")
        r["sources"]["pages"]=[16,99]
        self.assertNotEqual(evaluate(case,r)[0],"pass")
        r["sources"]["pages"]=[16]
        r["trace"]["evidence"]=[{"id":"other","page":16}]
        self.assertNotEqual(evaluate(case,r)[0],"pass")
        self.assertEqual(blocked_cases([{"id":"x"}],[dict(r,previous_grade="pass")]),["x"])
        self.assertEqual(blocked_cases([{"id":"x"}],[dict(r,previous_grade="review")]),[])

    def test_equivalent_course_credit_and_opposed_ledger_decisions(self):
        self.assertEqual(evaluate({"expect":{"terms":["3학점"]}}, example("수업 단위(학점): 3.0"))[0],"pass")
        self.assertNotEqual(evaluate({"expect":{"terms":["3학점"]}}, example("수업 단위(학점): 13.0"))[0],"pass")
        case={"expect":{"answer_decisions":{"학점·과목 이수요건":"충족","졸업인증":"확인 필요"}}}
        self.assertEqual(evaluate(case,example("학점·과목 이수요건은 충족이고 졸업인증은 확인 필요합니다."))[0],"pass")
        self.assertNotEqual(evaluate(case,example("졸업인증은 충족이고 학점·과목 이수요건은 확인 필요합니다."))[0],"pass")
        self.assertFalse(zero_credit_titles_match(["과목A","과목B"],"과목A만 0학점이고 과목B는 3학점입니다."))
        self.assertTrue(zero_credit_titles_match(["과목A","과목B"],"과목A와 과목B는 모두 0학점 과목입니다."))

    def test_track_selection_distinguishes_an_excluded_option_from_an_explicit_selection(self):
        from curriculum.graduation_overview import requested_tracks
        offered=("단일전공","복수전공","부전공")
        self.assertEqual(requested_tracks("복수전공 계획이 없는 학생입니다.",offered),["단일전공"])
        self.assertEqual(requested_tracks("복수전공 말고 부전공으로 공부해요.",offered),["부전공"])
        self.assertEqual(requested_tracks("단일전공과 복수전공 둘 다 비교",offered),["단일전공","복수전공"])

    def test_hour_columns_exclude_numbers_in_the_course_name_and_other_units(self):
        expected={"이론시수":0,"실기시수":2}
        title="현장실습4(실기)"
        self.assertTrue(teaching_hours_match(expected,title+"의 이론은 0시간이고 실기는 2시간이며 1학점입니다.",title))
        self.assertFalse(teaching_hours_match(expected,title+"의 이론은 2시간이고 실기는 0시간이며 1학점입니다.",title))

    def test_two_teaching_hour_columns_are_ordered_in_a_ratio_or_prose(self):
        pair={"이론시수":3,"실기시수":0}
        for text in ("이론 수업은 3.0시수, 실습 수업은 0.0시수입니다.","실기는 없고 이론은 주당 3시간입니다.",
                     "강의와 실기의 비율은 3:0입니다.","실습과 이론 시수는 각각 0, 3시간입니다."):
            self.assertTrue(teaching_hours_match(pair,text),text)
        for text in ("이론과 실습 비중은 각각 3.0시수입니다.","이론 0시간, 실습 3시간입니다.",
                     "이론은 3시수이고 실습은 0시수입니다. 실습이 실제로 3시수입니다."):
            self.assertFalse(teaching_hours_match(pair,text),text)

    def test_zero_credit_contradictions(self):
        pair=["졸업논문","심층상담"]
        self.assertTrue(zero_credit_titles_match(pair,"졸업논문, 심층상담 2개 0학점 과목을 반드시 이수한다."))
        self.assertTrue(zero_credit_titles_match(pair,"0학점인 두 과목은 졸업논문과 심층상담입니다."))
        self.assertFalse(zero_credit_titles_match(pair,"졸업논문, 심층상담 중 한 과목만 0학점입니다."))
        self.assertFalse(zero_credit_titles_match(["과목A"],"과목A는 0학점이 아닙니다."))
        self.assertFalse(zero_credit_titles_match(["과목A"],"0학점 과목은 과목A입니다. 과목A는 3학점입니다."))

    def test_coursework_and_certification_sources_follow_actual_claims(self):
        sources=[{"id":"course","page":10,"role":"coursework"},{"id":"both","page":20,"role":"coursework"},
                 {"id":"both","page":20,"role":"certification"},{"id":"cert","page":30,"role":"certification"}]
        self.assertEqual([r["id"] for r in cited_audit_sources(sources,"학점·과목 이수요건은 미충족입니다.")],["course","both"])
        self.assertEqual([r["id"] for r in cited_audit_sources(sources,"학점은 충족했고 졸업인증은 별도 확인이 필요합니다.")],["course","both","cert"])

    def test_policy_names_the_course_and_scope_keeps_personal_limit(self):
        data={"수강신청이 의무인 교과목":"졸업논문"}
        self.assertFalse(source_statement_matches(data,"졸업논문은 대체 규정이 있어도 원문에 명시된 과목을 신청해야 합니다."))
        self.assertTrue(source_statement_matches(data,"최종학기에 졸업논문을 수강신청해야 합니다."))
        scope={"처리":"교육과정 범위 안내","조회 가능한 과목 항목":["과목명","코드","학점"],"성적표 판정 지원 학과":"해당학과"}
        _,_,anchors=service_scope_fields({"서비스 범위":scope})[0]
        self.assertIn("해당학과",anchors)
        self.assertIn(("코드","학점"),anchors)

    def test_capability_request_after_a_course_complaint(self):
        self.assertTrue(asks_capabilities("과목 정보가 없나요? 어디까지가 너의 답변범위고 확인가능한거야?"))
        self.assertTrue(asks_capabilities("여기서 답변 범위가 어디까지인가요?"))
        self.assertFalse(asks_capabilities("네 답변 범위 안에서 컴공 졸업 기준 알려줘."))
        self.assertFalse(asks_capabilities("답변 범위가 어디까지야? 그건 됐고 기초교양이 몇 학점이야?"))

    def test_narrow_only_a_complete_files_name_lookup(self):
        r={"course_name":"자료구조","category":"전공필수"}
        ledger={"record_complete":True,"rules":[{"key":"required_courses","missing_items":["자료구조"]}]}
        q="전체 학점과 별개로 빠진 필수는 어떤 과목인가요?"
        self.assertEqual(missing_title_offerings(q,ledger,[r]),[r])
        self.assertFalse(missing_title_offerings(q+" 총학점은 몇 학점인가요?",ledger,[r]))
        self.assertFalse(missing_title_offerings(q,dict(ledger,record_complete=False),[r]))
        self.assertFalse(missing_title_offerings(q,ledger,[]))


class CheckedList(unittest.IsolatedAsyncioTestCase):
    def test_course_area_each_and_the_correct_number_stay_bound(self):
        from curriculum.list_writer import ONE_EACH
        section=CatalogueSection("영역",{},checks=[ONE_EACH],pairs={"언어":2,"쓰기":3})
        self.assertTrue(section.accepts("영역: 언어 영역에서 2.0학점, 쓰기 영역에서 3학점을 한 과목씩 선택한다."))
        self.assertTrue(section.accepts("영역: '언어' 2학점, 『쓰기』 3학점을 각 1과목씩 선택한다."))
        self.assertFalse(section.accepts("영역: 언어 3학점, 쓰기 2학점에서 한 과목씩 선택한다."))
        self.assertFalse(section.accepts("영역: 언어 2학점, 쓰기 3학점 중에서 한 과목만 선택한다."))

    async def test_keeps_accepted_sections_and_never_releases_an_invalid_section(self):
        class Writer:
            calls=0
            async def stream(self,messages,budget,schema):
                self.calls+=1
                if self.calls==1:
                    yield '{"가":'
                    yield '"자료구조를 선택합니다.","나":"표에 없는 과목입니다."}'
                else:
                    yield '{"나":"윤리를 선택합니다."}'
        writer=Writer()
        sections=[CatalogueSection("가",{},["자료구조"]),CatalogueSection("나",{},["윤리"])]
        info={}
        pieces=[t async for t in stream_catalogue_sections(writer,sections,info)]
        self.assertEqual(pieces[0],"가:")
        self.assertEqual("".join(pieces),"가: 자료구조를 선택합니다.\n\n나: 윤리를 선택합니다.")
        self.assertEqual(info["catalogue_stream"]["verified_sections"],2)
        self.assertEqual(writer.calls,2)

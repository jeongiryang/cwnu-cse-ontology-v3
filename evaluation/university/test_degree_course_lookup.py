import asyncio
import json
import os
import unittest

from curriculum.context_resolution import resolve
from curriculum.context_evidence import contextual_packet
from curriculum.audit_scope import personal_request
from curriculum.catalogue_writer import (competency_fields, course_identity_fields, course_threshold_fields, generated_section,
                                        identity_numbers_match, offering_scope_fields, ordered_fields, recommendation_area_fields,
                                        recommendation_row_fields, source_statement_matches, stream_source_fields)
from curriculum.conversation import asks_capabilities
from curriculum.degree_courses import catalogue_categories, checklist_question
from curriculum.policy_calculations import campus_general_credit_bounds, policy_math, stated_balances
from curriculum.retrieval import Knowledge
from curriculum.offering_scope import scope_columns, scoped_writer_values, student_scope_values, year_placement
from curriculum.offering_answers import offering_answer_fields
from curriculum.store import connection
from curriculum.university_query import UniversityKnowledge
from curriculum.writer_evidence import eligibility_fields, verified_course_names, writer_input


class FoundationAreaNames(unittest.TestCase):
    def test_title_language_is_bound_to_each_requested_code(self):
        from curriculum.university_query import titles_requested_by_code
        rows=[{"학수번호":"AAA1234","영문명":"First","과목명":"가"},
              {"학수번호":"BBB4321","영문명":"Second","과목명":"나"}]
        self.assertEqual(titles_requested_by_code("BBB4321은 국문명, AAA1234는 영문 과목명으로 써 주세요.",rows),
                         {"BBB4321":{"과목명":"나"},"AAA1234":{"영문명":"First"}})
        self.assertFalse(titles_requested_by_code("AAA1234와 BBB4321은 영문명과 개설 학기도 알려줘",rows))

    def test_a_restricted_option_keeps_the_audience_condition(self):
        from curriculum.list_writer import choice_sections
        row={"한 묶음에서 택1":["작문"],"편성표 과목명":["작문"],"대상자만 선택 가능":{"통합실습":"유학생"}}
        group,=choice_sections({"글쓰기":row})
        self.assertTrue(group.accepts("글쓰기: 작문을 선택하며, 통합실습은 유학생 전용 과목입니다."))
        self.assertFalse(group.accepts("글쓰기: 작문을 선택하며, 유학생은 통합실습을 이수합니다."))

    def test_uses_catalogue_names_for_single_and_joined_misspellings(self):
        from curriculum.university_query import foundation_area_names
        areas = ["ai융합기초", "글로벌의사소통", "열린사고와표현", "미래설계"]
        for question in ("열린사고화표현에서 어떤 수업을 골라요?", "열린 사고화표현 과목명"):
            self.assertEqual(foundation_area_names(question, areas), ["열린사고와표현"])
        self.assertEqual(foundation_area_names("AI융합기초·글로벌의사소통·열린사고화표현", areas), areas[:3])
        self.assertEqual(foundation_area_names("열린사고란 무엇입니까?", areas), [])
        self.assertEqual(foundation_area_names("기초교양화표현", ["기초교양과표현", "기초교양의표현"]), [])


class StatedCredits(unittest.TestCase):
    def test_simple_selection_and_applicability_send_only_the_queried_result(self):
        q="화법과토론 / 행정학의이해 / 정보보안 중 봄에 못 들으면 가을로 옮겨도 되는 과목만 표에서 추려주세요. 양 학기 편성 기준이에요."
        selection={"선택과목":["화법과토론","행정학의이해"],"조건":"1·2학기 모두 편성"}
        packet={"원문행":[{"과목":n} for n in [*selection["선택과목"],"정보보안"]],"계산·조회결과":selection}
        self.assertEqual(json.loads(writer_input(q,packet,[])[1]["content"]),
                         {"조회 조건":selection["조건"],"해당 과목":selection["선택과목"]})
        q="[연도별 경과조치] 기존 학번의 교양·전공 학점을 2026 기준으로 소급할 수 있는가?"
        rule="이전 학번의 요건을 새 기준으로 일괄 소급하지 않습니다."
        packet={"조회한 전공 경과규정의 학과":"컴퓨터공학과","원문행":[{"학점":26}],
                "계산·조회결과":{"조교 규정":[rule]}}
        self.assertEqual(json.loads(writer_input(q,packet,[])[1]["content"].split("\n",1)[1]),
                         {"학과":"컴퓨터공학과","질문한 소급 적용 규정":[rule]})

    def test_absent_thesis_alternative_is_a_status_not_an_exam_name(self):
        facts={"원본 표에서 학과별로 조회한 규정":[{"졸업 논문 대체 요건":"해당사항 없음"}],
               "학과별 졸업논문 대체 요건":{"가학과":"해당사항 없음","나학과":"학과 시험"}}
        data=json.loads(writer_input("졸업논문 대체시험 이름을 알려주세요",facts,[])[1]["content"].split("\n",1)[1])
        self.assertEqual(data,{"별도 대체 요건을 지정하지 않은 학과":["가학과"],
                              "별도 대체 요건을 지정한 학과와 요건":{"나학과":"학과 시험"}})

    def test_aliases_in_registration_notes_do_not_duplicate_the_same_condition(self):
        notes=[{"학과":"가학과","원문":"‘현장실습4’, ‘표준현장실습4’는 2,3,4학년-1,2학기 신청 가능"},
               {"학과":"나전공학과","원문":"‘(표준)현장실습4’는 2,3,4학년-1,2학기 신청 가능"}]
        _,data,anchors=eligibility_fields("3학년인데 표준현장실습4는 언제 신청해?",
            {"과목별 신청 가능 학년·학기 주석":notes,"학생의 소속 학과 확인 필요":True})
        self.assertEqual(anchors[0],"가학과")
        self.assertIn("2,3,4학년",anchors[1])
        self.assertIn("1,2학기",anchors[2])
        self.assertEqual(data["학과별 원문 신청조건 예시"],notes[:1])
        self.assertTrue(data["학생의 소속 학과 확인 필요"])

    def test_merged_code_cell_requires_a_single_consistent_schedule(self):
        from curriculum.offering_scope import merged_offering_fields
        def strip(ident,year,term,credits):
            return {"kind":"교과목","code":"STA0147","id":ident,"credits":credits,
                    "cells":json.dumps([["개설학년",year],["개설학기",term]])}
        rows=[strip("a","3","",""),strip("b","3","1,2",0)]
        filled=merged_offering_fields([{"code":"STA0147","strips":rows}])
        self.assertEqual(filled["a"],{"term":("1,2",("b",)),"credits":(0,("b",))})
        rows.append(strip("c","4","2",3))
        self.assertEqual(merged_offering_fields([{"code":"STA0147","strips":rows}]),{})

    def test_distributed_credits_keep_course_count_and_area_count_separate(self):
        from curriculum.distilled_rules import balanced_distribution
        result=balanced_distribution("3개영역에서각각1.5학점짜리과목을2과목씩이수",{"가","나","다","라"},11)
        self.assertEqual((result["총학점"],result["부족학점"],result["미이수영역수"]),(9,2,1))

    def test_mixed_offerings_keep_empty_columns_and_year_specific_eligibility(self):
        rows = [{"id":"a","department":"공과","year":"1","term":"1,2"},
                {"id":"b","department":"사회과","year":"4","term":"2"}]
        placement = year_placement(rows,1)
        summary = {"질문한 항목":{"학년":{},"편성학기":{}},"질문한 학년의 편성 여부":placement}
        eligibility, terms = offering_answer_fields({"동명과목의 요청 열 대조":summary},"어느 학과에서 편성하나요?")
        self.assertCountEqual(eligibility[2], ["1학년","공과","사회과"])
        self.assertEqual(terms[1]["학기별 해당 편성"],
                         [{"해당 행의 편성학기":"1학기·2학기","개설 구분 수":1,"유일한 개설 구분":"공과"}])
        self.assertIn("1,2학기",terms[2][0])
        unknown,when=offering_answer_fields({"동명과목의 요청 열 대조":summary},"몇 학기에 신청할 수 있나요?")
        self.assertEqual(unknown[2],["1학년"])
        self.assertEqual(when[1]["학기별 해당 편성"],[{"해당 행의 편성학기":"1학기·2학기"}])
        summary = {"질문한 항목":{"관련학과":{"서로 다른 기재값 수":1,
                   "기재값과 개설 구분 예시":[{"편성값":"체육","개설 구분 예시":"공통 교양","해당 값의 개설 구분 수":1}],
                   "미기재인 개설 구분 예시":"체육학과","미기재인 개설 구분 수":1}},"학생의 개설 구분 확인 필요":True}
        printed, blank = offering_answer_fields({"동명과목의 요청 열 대조":summary})
        self.assertEqual(printed[2],["공통 교양","체육"])
        self.assertEqual(blank[1]["개설 구분"],"체육학과")
        self.assertIn("공란",blank[2][-1])

    def test_year_terms_and_missing_weekly_hours_stay_in_their_own_rows(self):
        rows = [{"id":"a","department":"가학과","year":"1","term":"1,2"},
                {"id":"b","department":"나학과","year":"전","term":"1,2"},
                {"id":"c","department":"나학과","year":"전","term":""},
                {"id":"d","department":"다학과","year":"4","term":"하계"}]
        place = year_placement(rows,1)
        summary = {"질문한 항목":{"학년":{},"편성학기":{}},"질문한 학년의 편성 여부":place}
        eligibility, terms = offering_answer_fields({"동명과목의 요청 열 대조":summary})
        self.assertEqual(eligibility[1]["이 학년을 편성"],{"학과·전공 수":2})
        self.assertCountEqual(terms[1]["학기별 해당 편성"],[
            {"해당 행의 편성학기":"1학기·2학기","개설 구분 수":2},
            {"해당 행의 편성학기":"학기 미기재","개설 구분 수":1,"유일한 개설 구분":"나학과"}])
        summary = {"질문한 항목":{"학점":{"모든 해당 편성행의 값":4},
                  "실습기간(주)":{"모든 해당 편성행의 값":4},"실기시수":{"이 항목을 명시한 편성행 수":0}},
                  "학생의 개설 구분 확인 필요":False}
        values, blank = offering_answer_fields({"동명과목의 요청 열 대조":summary})
        self.assertCountEqual(values[2],["4학점","4주"])
        self.assertEqual(blank[1]["모든 해당 표에서 기재가 없는 열"],["실기시수"])
        printed = scope_columns([{"id":"a","practical_weeks":4,"practical_hours":None}],
                                {"실기시수":"practical_hours"},["practical_hours"],{})
        self.assertEqual(printed["질문한 항목"]["실기시수"]["실기 칸에 기간 단위로 적힌 값"],["4주"])
        section, = offering_answer_fields({"동명과목의 요청 열 대조":printed})
        self.assertEqual(section[1]["실기 칸에 적힌 전체 실습기간"],["4주"])
        self.assertFalse(section[1]["주당 실기시간으로 환산 가능"])

    def test_compares_all_reported_practicum_durations_in_season(self):
        def durations(weeks):
            values = [{"편성값":v,"개설 구분 예시":str(i),"해당 값의 개설 구분 수":1} for i,v in enumerate(weeks)]
            return {"질문한 항목":{"실습기간(주)":{"서로 다른 기재값 수":len(weeks),"기재값과 개설 구분 예시":values}}}
        facts = {"과목별 실습 기간 비교":{"교과A":durations([4]),"교과B":durations([6,8])},"비교 결과 과목":"교과B",
                 "지정한 계절":"동계","비교 기준":"가장 긴 실습기간"}
        winner, other = offering_answer_fields(facts)
        self.assertEqual(winner[2],["교과B","6주","8주"])
        self.assertEqual(winner[1]["이 과목이 해당하는 비교 결과"], "가장 긴 실습기간")
        self.assertEqual(other[2],["교과A","4주"])
        self.assertNotIn("이 과목이 해당하는 비교 결과",other[1])
        self.assertEqual(offering_answer_fields({**facts,"비교 결과 과목":None}),[])

    def test_blank_contact_cell_does_not_make_a_department_the_only_provider(self):
        data={"개설 구분":"음악학과","공란인 열":"관련학과"}
        self.assertFalse(source_statement_matches(data,"음악학과에서만 개설되며 관련학과 칸은 공란입니다."))
        self.assertTrue(source_statement_matches(data,"음악학과 편성에서만 관련학과 칸이 공란입니다."))

    def test_recommendation_keeps_individual_terms_and_validates_named_course(self):
        facts = {"원문행":[{"과목명":"물리학","영역":"4영역"},{"과목명":"공업수학","영역":"4영역"}],
                 "계산·조회결과":{"서로다른영역수":1,"권장이수시기":{
                     "물리학":{"학년":1,"학기":1},"공업수학":{"학년":2,"학기":1}}}}
        sections = recommendation_area_fields("이수 시기는 다른데 영역도 달라요?",facts)
        self.assertEqual(sections[1][1]["과목별 권장 시기"],{"물리학":"1학년 1학기","공업수학":"2학년 1학기"})
        source = {"교과목명":"물리학1","조회한 원표의 학수번호":"GXA1234"}
        self.assertTrue(identity_numbers_match(source,"물리학1은 2학점입니다."))
        self.assertFalse(identity_numbers_match(source,"물리학11은 2학점입니다."))
        self.assertFalse(identity_numbers_match(source,"물리학1(GXA1235)은 2학점입니다."))
        class Writer:
            async def stream(self,*args,**kwargs):
                for piece in ("물리학", "1", "은 ", "2학점", "입니다."):yield piece
        async def collect():
            return [p async for p in stream_source_fields(Writer(),"이름과 학점을 쓴다.",source,["물리학1","2학점"],{})]
        self.assertEqual(asyncio.run(collect()),["물리학1","은 2학점","입니다."])

    def test_graph_verified_leading_code_streams_before_a_checked_course_name(self):
        class Model:
            def __init__(self,parts):self.parts=parts
            async def stream(self,messages,**options):
                for part in self.parts:yield part
        async def render(parts):
            data={"그 과목의 편람 학수번호":"ABC1234","학생이 입력한 번호":"ABC1234"}
            return [token async for token in stream_source_fields(Model(parts),"과목을 확인한다.",data,
                    ["예시과목","ABC1234"],{})]
        self.assertEqual(asyncio.run(render(["ABC12","34","가 ","예시과목의 번호입니다."])),
                         ["ABC1234","가 예시과목의 번호입니다."])
        info={}
        async def retry():
            class Incorrect(Model):
                async def stream(self,messages,**options):
                    if options.get("schema"):
                        yield '{"문장":"ABC1234가 예시과목의 번호입니다."}'
                    else:
                        for part in self.parts:yield part
            return [token async for token in stream_source_fields(Incorrect(["ABC1234","5가 예시과목의 번호입니다."]),
                    "과목을 확인한다.",{"그 과목의 편람 학수번호":"ABC1234","학생이 입력한 번호":"ABC1234"},
                    ["예시과목","ABC1234"],info)]
        self.assertEqual(asyncio.run(retry()),["ABC1234가 예시과목의 번호입니다."])
        self.assertNotIn("verified_first_code",info)

    def test_course_combination_uses_the_verdict_and_allows_equivalent_korean(self):
        true={"제시 조합의 과목수 요건 충족":True,"학생이 고른 과목의 구분":["교육","실습"]}
        false={**true,"제시 조합의 과목수 요건 충족":False,"학생이 고른 과목의 구분":["실습"]}
        for text in ("교육과 실습을 한 과목씩 이수하면 함께 인정받을 수 있습니다.","서로 다른 구분인 교육과 실습은 조합할 수 있어요. 같은 구분은 한 과목만 인정됩니다."):
            self.assertTrue(source_statement_matches(true,text))
        self.assertFalse(source_statement_matches(true,"교육과 실습을 조합해도 인정받을 수 없습니다."))
        self.assertTrue(source_statement_matches(false,"같은 구분의 실습은 한 과목만 인정되므로 두 과목을 합산할 수 없습니다."))
        self.assertFalse(source_statement_matches(false,"실습 두 과목도 함께 인정됩니다."))

    def test_competency_writer_can_only_attribute_a_level_to_its_printed_columns(self):
        table={"표":"핵심역량 연계성","행":"의사소통 역량","해당 열":{
            "전기/전자분야의 문제해결능력":{"연계성":"적음"},"전문기술 역량 향상 능력":{"연계성":"높음"}}}
        [(_,data,anchors)]=competency_fields("둘 중 더 강하게 연결된 쪽은?",table)
        high,low=anchors
        self.assertEqual(data["비교 결과"],{"가장 강한 항목":["전문기술 역량 향상 능력"]})
        self.assertTrue(source_statement_matches(data,f"{high}은 연계성이 높고 {low}은 낮습니다."))
        self.assertFalse(source_statement_matches(data,f"{high}은 낮고 {low}은 높습니다."))
        self.assertFalse(source_statement_matches(data,f"요구사항: {high}은 높고 {low}은 낮습니다."))
        self.assertFalse(source_statement_matches(data,f"{high}은 높고 {low}은 낮습니다. 가장 강한 항목은 없습니다."))
        self.assertFalse(source_statement_matches(data,f"{high}은 높고 {low}은 낮습니다. {low}가 더 강합니다."))

    def test_competency_comparison_matches_the_relation_between_the_printed_cells(self):
        from curriculum.catalogue_writer import source_statement_matches
        values={"전공능력별 연계성":{"시스템 분석":"없음"},"해당 열의 원표 기호":{"시스템 분석":"공란"},"등급 비교":"서로 다름"}
        self.assertTrue(source_statement_matches(values,"시스템 분석은 공란으로 연계성이 없으며 앞의 항목과 등급이 다릅니다."))
        self.assertFalse(source_statement_matches(values,"시스템 분석은 공란으로 연계성이 없으며 두 열의 등급은 같습니다."))

    def test_empty_competency_cell_allows_inflected_absence_and_rejects_negation(self):
        data={"전공능력별 연계성":{"사료해석":"높음","자료비평":"없음"}}
        self.assertTrue(source_statement_matches(data,"사료해석은 연계성이 높으며 자료비평은 연결되지 않습니다."))
        self.assertTrue(source_statement_matches(data,"사료해석은 높고 자료비평은 연계성이 없습니다."))
        self.assertFalse(source_statement_matches(data,"사료해석은 높지 않으며 자료비평은 없습니다."))
        self.assertFalse(source_statement_matches(data,"자료비평은 높고 사료해석은 없습니다."))

    def test_empty_language_substitution_is_checked_with_the_threshold(self):
        data={"유학생 언어 인증":{"최소 등급":5,"다른 인증으로 대체 가능":False},"대체 여부 질문":True}
        self.assertTrue(source_statement_matches(data,"TOPIK 5급 이상이 필요하며 선택인증으로 대체할 수 없습니다."))
        self.assertTrue(source_statement_matches(data,"TOPIK 3급은 공통 최소 기준인 5급에 미달하며 다른 인증으로 보충할 수 없습니다."))
        self.assertFalse(source_statement_matches(data,"TOPIK 5급 이상이 필요하지만 선택인증으로 대체할 수 있습니다."))
        self.assertFalse(source_statement_matches(data,"TOPIK 4급 이상이 필요하며 대체할 수 없습니다."))

    def test_prohibited_substitution_is_rejected_when_not_explicitly_asked(self):
        self.assertFalse(source_statement_matches(
            {"유학생 언어 인증":{"최소 등급":5,"다른 인증으로 대체 가능":False},"대체 여부 질문":False},
            "공통 최소 기준인 5급을 충족해야 하며, 이를 대체할 선택인증이 없는 한 미달입니다."))
        self.assertTrue(source_statement_matches(
            {"유학생 언어 인증":{"최소 등급":5,"다른 인증으로 대체 가능":False},"대체 여부 질문":False},
            "공통 최소 기준인 5급 이상을 충족해야 합니다."))

    def test_workbook_verdict_binds_each_label_to_a_result_in_natural_korean(self):
        data={"판정 항목별 결과":{"학점·과목 이수요건":"미충족","졸업인증":"확인 필요"}}
        self.assertTrue(source_statement_matches(data,"이수요건은 충족하지 못했으며 졸업인증 충족 여부는 별도로 확인해야 합니다."))
        self.assertFalse(source_statement_matches(data,"이수요건은 충족했고 졸업인증은 확인이 필요합니다."))
        self.assertFalse(source_statement_matches(data,"이수요건은 미충족이 아니며 졸업인증은 확인이 필요합니다."))

    def test_writer_releases_the_bound_fields_before_the_model_finishes(self):
        class Writer:
            async def stream(self,*args,**kwargs):
                for part in ("BB22의 영문명은 ", "Beta", "입니다", "."):
                    yield part
        async def collect():
            return [p async for p in stream_source_fields(Writer(),"명칭을 알려준다.",{"과목":"Beta"},["BB22","Beta"],{})]
        self.assertEqual(asyncio.run(collect()),["BB22의 영문명은 Beta","입니다","."])

    def test_exact_workbook_area_count_can_stream_before_missing_area_names(self):
        data={"제출한 파일에서 확인한 영역 수":"2개"}
        self.assertFalse(identity_numbers_match(data,"12개이고 다른 영역은 없습니다."))
        class Writer:
            async def stream(self,*args,**kwargs):
                for part in ("2","개","입니다. ", "미확인 영역은 문예", " 및 과학", "입니다."):
                    yield part
        async def collect():
            return [part async for part in stream_source_fields(Writer(),"영역을 알려준다.",data,
                                                                ["2개","문예","과학"],{})]
        self.assertEqual(asyncio.run(collect()),["2개","입니다. 미확인 영역은 문예 및 과학","입니다."])

    def test_ordinal_writer_keeps_requested_translation_and_separates_year_and_term(self):
        rows=[{"학수번호":"AA11","과목명":"가","영문명":"Alpha","학년":"1","편성학기":"1","이수구분":"전공선택"},
              {"학수번호":"BB22","과목명":"나","영문명":"Beta","학년":"3","편성학기":"1","이수구분":"전공선택"}]
        _,facts,anchors=ordered_fields("처음 과목 말고 두 번째의 국문명과 영문명은?",rows)[0]
        self.assertEqual(facts,{"영문명":"Beta","과목명":"나"})
        self.assertCountEqual(anchors,["Beta","나"])
        results=ordered_fields("두 수업이 같은 학년 같은 학기인가요?",rows)
        self.assertEqual(results[0][2],[("가","AA11"),"1학년","1학기"])
        self.assertFalse(results[1][1]["두 과목의 전체 편성 시점이 같음"])
        both=ordered_fields("두 수업은 같은 학년 같은 학기인가요?",[rows[0],dict(rows[1],학년="1")])
        self.assertEqual(both[0][2],["1학년","1학기"])
        parts=ordered_fields("뒤쪽을 전필이라고 썼는데 앞쪽 구분도 봐줘",rows)
        self.assertEqual(parts[0][2],["AA11","BB22","전공선택"])

    def test_list_without_a_department_and_course_eligibility_are_distinct(self):
        self.assertTrue(checklist_question("들어야 하는 과목 목록"))
        self.assertTrue(checklist_question("졸업하려고 들어야 하는 거"))
        self.assertFalse(checklist_question("교양 2학점을 더 채우려면 어떤 과목 들어야 해요?"))
        self.assertFalse(checklist_question("경영학과 전공필수 과목명 목록"))
        self.assertTrue(asks_capabilities("질문 뭐 해볼까요?"))
        self.assertFalse(asks_capabilities("이 과목은 실습 때 뭐 해요?"))
    def test_split_pdf_categories_join_only_adjacent_rows_of_one_offering(self):
        def row(code,category):return {"kind":"교과목","chapter":"전공 교육과정","code":code,"category":category}
        rows={"p1:t1:r3":row("ONE","전공"),"p1:t1:r4":row("ONE","선택"),
              "p1:t1:r5":row("TWO","전공"),"p1:t1:r7":row("TWO","필수")}
        self.assertEqual(set(catalogue_categories(rows)),{"p1:t1:r3","p1:t1:r4"})
        short={**row("THS1","필수"),"department":"예시학과","text":"이수 구분=필수 | 학수번호=THS1"}
        examples={"t9:r1":short,"t2:r6":{**short,"chapter":"교양 교육과정"}}
        self.assertEqual(catalogue_categories(examples),{"t9:r1":("전공필수",("t9:r1",))})
        self.assertFalse(personal_request("24학번 국어국문학과인데 26학번 졸업 필수과목 목록이 저한테도 그대로 적용되나요?"))

    def test_label_order_fraction_and_waived_course_value(self):
        self.assertEqual(stated_balances("총 이수학점은 129.5. 교양이 35학점이고 영어 2학점을 면제받았어요."),
                         {"graduation_total_credits":129.5,"general_total_credits":35})
        self.assertEqual(stated_balances("교양 총취득학점 31. 총학점은 몇 점 더 필요해요?"),
                         {"general_total_credits":31})


class CourseListVerification(unittest.IsolatedAsyncioTestCase):
    async def test_retry_receives_the_missing_printed_source_value(self):
        class Writer:
            async def stream(self,messages,budget,schema):
                if "Human Design" in messages[0]["content"]:
                    yield '{"문장":"영문명은 Human Design입니다."}'
                else:
                    yield '{"문장":"편람에 과목이 있습니다."}'
        info={}
        answer=await generated_section(Writer(),"편람의 영문명을 안내한다.",{"영문명":"Human Design"},["Human Design"],info)
        self.assertEqual(answer,"영문명은 Human Design입니다.")
        self.assertEqual(info["missing_source_fields"],[["Human Design"]])

    async def test_wrong_inferred_year_is_removed_before_display(self):
        class Writer:
            attempts=0
            async def stream(self,messages,budget,schema):
                self.attempts+=1
                yield '{"문장":"2024년에 개편된 교육과정이에요."}' if self.attempts==1 else '{"문장":"개편된 교육과정이 적용됩니다."}'
        info={}
        result=await generated_section(Writer(),"",{},["개편된 교육과정"],info,allow_years=False)
        self.assertEqual(result,"개편된 교육과정이 적용됩니다.")
        self.assertEqual(info["verified_sections"][0]["generations"],2)
    async def test_missing_shorter_title_is_not_rendered_as_complete(self):
        class Writer:
            attempts=0
            async def stream(self,messages,budget):
                self.attempts+=1
                if self.attempts==1:yield "심화실습 하나만 있습니다."
                else:yield "심화실습과 실습을 이수합니다."
        info={}
        output="".join([s async for s in verified_course_names(Writer(),["실습","심화실습"],[],[],4,info)])
        self.assertEqual(output,"심화실습과 실습을 이수합니다.")
        self.assertEqual(info["catalogue_list_generations"],2)


@unittest.skipUnless(os.getenv("V3_NEO4J_CONFIG") and os.getenv("V3_UNIVERSITY_GRAPH")=="1",
                     "Requires the installed private handbook graph")
class DegreeCourseLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver,database=connection()
        cls.addClassCleanup(driver.close)
        cls.knowledge=Knowledge(driver,database)
        cls.uni=cls.knowledge.university=UniversityKnowledge(cls.knowledge)

    def test_offering_attribute_projection_reaches_rows_without_a_department(self):
        for question,title,fields in (
                ("세라믹개론의 주간 실기 시수가 궁금해요", "세라믹개론", {"practical_hours"}),
                ("상권분석및부동산재테크는 매주 이론을 몇 시간 들어요?", "상권분석및부동산재테크", {"theory_hours"}),
                ("경영전략론의 공식 영어 제목을 알려주세요", "경영전략론", {"english"})):
            with self.subTest(title=title):
                plan=self.uni.select(question)
                self.assertEqual(plan["op"],"courses")
                self.assertTrue(fields.issubset(plan["fields"]))
                key,=plan["ids"]
                self.assertEqual(self.uni.units[key]["name"],title)
                self.assertTrue(all(self.uni.units[key].get(f) not in (None,"") for f in fields))

    def test_single_course_does_not_answer_recognition_and_current_availability(self):
        for question in ("세라믹개론이 타 학과 부전공 필수로 인정되나요?",
                         "세라믹개론 강의실 호수가 어디예요?", "졸업연주를 재이수하면 학점이 중복인가요?"):
            self.assertIsNone(self.uni.single_course_attributes(question))

    def test_campus_graduation_and_minor_policy_can_be_read_without_selecting_a_department(self):
        for question,terms in (
                ("편람의 졸업 요건에서 학점 외에 통과하는 조건은?",("졸업논문","졸업인증제")),
                ("부전공 필수 지정 학점 상한과 이수 학점의 공통 규정은?",("9학점","21학점"))):
            plan=self.uni.campus_degree_policy(question)
            packet,rows=self.uni.retrieve(plan)
            combined=json.dumps(packet,ensure_ascii=False).replace(" ","")
            self.assertTrue(all(term in combined for term in terms), (question, combined[:400]))
            self.assertTrue(any(row.get("page") for row in rows))
        self.assertIsNone(self.uni.campus_degree_policy("컴공과 26학번 졸업요건이 뭐예요?"))

    def test_campus_rule_comparisons_select_the_named_rows(self):
        cases=(
            ("나노소재화학과 직업환경보건 마이크로디그리는 학점 차이가 얼마예요?",{508,509},("15","12")),
            ("표준현장실습과 일반 현장실습 산학협력인증 인정 시점이 같아요?",{575},("2021-2학기","2022학년도")),
            ("외국인 TOPIK 학과 자체 기준의 공통 하한이 몇 급인가요?",{570},("4급","학과")))
        for question,pages,values in cases:
            with self.subTest(question=question):
                plan=self.uni.campus_degree_policy(question) or self.uni.select(question)
                packet,rows=self.uni.retrieve(plan)
                body=json.dumps(packet,ensure_ascii=False).replace(" ","")
                self.assertTrue(all(value in body for value in values))
                self.assertTrue(pages.issubset({row["page"] for row in rows}))

    def test_public_graduation_overview_uses_canonical_department_and_same_track(self):
        for question,school,track,total,major,general,page in (
                ("26학번 졸업요건 알려줘 컴공과","컴퓨터공학과","단일전공",130,78,34,261),
                ("졸업 조건 알려줘, 2026학번 컴퓨터공학과 복수전공","컴퓨터공학과","복수전공",130,45,34,261),
                ("경영학과 26학번 졸업 기준이 뭐죠?","경영학과","단일전공",130,75,34,178),
                ("26학번 간호학과 졸업요건","간호학과","단일전공",140,114,26,215)):
            with self.subTest(question=question):
                plan=self.uni.select(question)
                self.assertEqual(plan["op"],"graduation_overview")
                self.assertTrue(plan["scope_ids"])
                packet,rows,_=self.uni.retrieve_checked(plan,question)
                row,=packet["학과 이수유형별 졸업학점"]["공개 학점 기준"]
                self.assertEqual(tuple(row[k] for k in ("학과","이수유형","졸업총학점","전공합계","교양합계")),
                                 (school,track,total,major,general))
                self.assertEqual({r["page"] for r in rows},{page,565})
                self.assertTrue(any("졸업인증" in r["text"] for r in rows))
        older=self.uni.select("25학번 컴공과 졸업요건 알려줘")
        if older["op"]=="graduation_overview":
            self.assertFalse(self.uni.retrieve(older)[1])
        unavailable=self.uni.select("간호학과 26학번 복수전공 졸업요건")
        facts,rows=self.uni.retrieve(unavailable)
        self.assertFalse(rows)
        self.assertIn("같은 학과와 유형의 표에서 확인되지 않은 항목",facts["학과 이수유형별 졸업학점"])

    def test_canonical_scope_filters_even_generated_track_ids(self):
        from curriculum.citations import relevant_candidates
        facts=[{"id":str(i),"kind":"CurriculumTrack","department":d,"track":t,"text":"학점구조"}
               for i,(d,t) in enumerate((("컴퓨터공학과","단일전공"),("컴퓨터공학과","복수전공"),("경영학과","단일전공")))]
        self.assertEqual(relevant_candidates("컴공 졸업조건",facts,{"2"},track_subjects=["컴퓨터공학과"],tracks=["단일전공"]),facts[:1])

    def test_compound_general_rules_retrieve_fresh_rows_after_a_major_course(self):
        q="졸업하려면 들어야하는 기초교양이랑 대학영어 면제 조건 알려줘."
        prior=[{"n":1,"q":"컴공과 졸업하려면 들어야하는 과목 이름 알려줘","a":"전공필수 안내","subjects":["컴퓨터공학과"]},
               {"n":2,"q":"컴퓨터구조 학점은?","a":"3학점입니다.","subjects":["컴퓨터공학과"]}]
        for history,expected in (([],[]),(prior,["컴퓨터공학과"])):
            decision=asyncio.run(resolve(self.knowledge,None,q,history))
            self.assertEqual((decision["action"],decision["course_subjects"]),("lookup",expected))
            self.assertEqual(decision["turns"],[2] if history else [])
            p=self.uni.catalog_lookup(q,decision["course_subjects"])
            self.assertEqual(p["op"],"foundation_waiver")
            packet,rows=self.uni.retrieve(p)
            facts=packet["기초교양 과목 및 공인영어 면제 조건"]
            self.assertEqual(sorted(v["이수학점"] for v in facts["영역별 이수법"].values()),[1,2,3,3])
            self.assertEqual((facts["기초교양 합계"],facts["다른 교양으로 이수할 학점"]),(9,2))
            self.assertEqual(facts["면제 시험별 원표 기준"]["TOEIC"],["700점"])
            self.assertEqual(len(facts["면제 시험별 원표 기준"]),7)
            self.assertEqual(len(set(p["score_ids"]) & {r["id"] for r in rows}),8)
            if expected:self.assertEqual(facts["적용 범위"],expected[0])
        self.assertIsNone(self.uni.foundation_waiver_plan("편입생인데 "+q))

    def test_exam_thresholds_are_attached_to_the_correct_test(self):
        data={"선택 가능한 시험별 면제 기준":{"TOEIC":["700점"],"TOEIC Speaking":["Level 130점"],
                  "TEPS":["494(New TEPS: 264)"],"G-TELP":["Level 2: 65","Level 3: 85"]}}
        correct="TOEIC 700, TOEIC Speaking 130, TEPS 494(New TEPS 264), G-TELP Level 2 65 또는 Level 3 85 중 하나의 기준 이상입니다."
        self.assertTrue(source_statement_matches(data,correct))
        self.assertFalse(source_statement_matches(data,correct.replace("700","130",1)))
        self.assertFalse(source_statement_matches(data,correct.replace("2 65","2 85")))
        self.assertFalse(source_statement_matches(data,correct.replace("중 하나","모두")))

    def test_conjoined_course_name_does_not_select_a_department(self):
        from curriculum.context_resolution import departments
        first="이산수학과 자료구조 두 과목의 영문명은?"
        self.assertEqual(departments(self.knowledge,first),[])
        self.assertEqual(departments(self.knowledge,first+" 수학과 기준"),["수학과"])
        self.assertEqual(set(self.uni.named_courses(first)),{"이산수학","자료구조"})

    def test_profile_fields_include_label_value_tables_and_only_the_named_paragraph(self):
        for q,label,page,terms in [
            ("대학 인재상 세 가지를 장학금 지원서에 쓰고 싶은데 편람 표현이 어떻게 되나요?",
             "인재상",11,("주체적 창조인","실용적 전문인","소통적 감성인")),
            ("전체 편람의 교양 교육목적에서 어떤 인재를 양성한다고 적었나요?",
             "교육목적",31,("보편적인 지식","창의적인 사고","공동체","미래지향적 인재"))]:
            with self.subTest(question=q):
                packet,rows=self.uni.retrieve(self.uni.select(q))
                fact,=packet["질문한 교육 항목"]
                self.assertEqual((fact["항목"],{r["page"] for r in rows}),(label,{page}))
                for term in terms:self.assertIn(term,fact["원문"])
                self.assertNotIn("▪ 교육목표",fact["원문"])

    def test_course_label_aliases_keep_both_requested_columns(self):
        for q,fields in [
            ("한국의문화유산 관련해서 수강 신청에 입력할 번호하고 교양영역만 한 줄로 부탁해.",{"code","area"}),
            ("편성표 기준으로 GEA8821은(는) 몇 학기에 열리는지하고 어떤 수업인지가 어떻게 나오나요?",{"term","name"})]:
            with self.subTest(question=q):
                plan=self.uni.select(q)
                self.assertTrue(fields.issubset(plan["fields"]))
                self.assertTrue(plan["ids"])
        question="편성표 기준으로 GEA8661은(는) 실기 시간하고 어떤 수업인지가 어떻게 나오나요?"
        packet,_,_=self.uni.retrieve_checked(self.uni.select(question),question)
        system,user=writer_input(question,packet,[])
        self.assertNotIn("학점",system["content"])
        row=json.loads(user["content"].split("\n",1)[1])["과목별 편성값"][0]
        self.assertEqual(row["실기시수"],0)
        self.assertIn("창의적공학설계",row["과목명"])

    def test_certificate_reads_paired_score_cells_and_resolves_the_test_scale(self):
        for named,points,limits in [("구 TEPS",471,[370,494]), ("New TEPS",211,[195,264]),
                                    ("TOEFL iBT",60,[56,79]), ("G-TELP Level 3",58,[55,85])]:
            with self.subTest(named=named):
                q=f"졸업인증으로 {named} {points}점이면 컴공하고 영어영문학과 둘 다 충족해요?"
                packet,rows=self.uni.retrieve(self.uni.select(q))
                facts=packet["외국어 인증 원표의 학과별 점수 판정"]
                self.assertIn(facts["근거 행"],{row["id"] for row in rows})
                by_major={r["적용 대상"]:r for r in facts["점수 비교"]}
                self.assertEqual(set(by_major),{"컴퓨터공학과","영어영문학과"})
                for major,minimum in zip(("컴퓨터공학과","영어영문학과"),limits):
                    self.assertEqual(by_major[major]["최소 점수"],minimum)
                    self.assertEqual(by_major[major]["부족 점수"],max(0,minimum-points))
        q="졸업인증에 버전 모르는 TEPS 239점이면 영어영문학과에서 인정해요?"
        packet,_=self.uni.retrieve(self.uni.select(q))
        self.assertNotIn("외국어 인증 원표의 학과별 점수 판정",packet)
        q="공인영어에서 자학과 열과 타학과 열을 어떻게 골라요?"
        packet,rows=self.uni.retrieve(self.uni.select(q))
        self.assertTrue(any("전공외의 외국어" in r["text"] for r in rows))
        self.assertTrue(packet["외국어 전공과 인증 열 선택에 관한 단서"])
        q="컴공 졸업인증 TOEIC Speaking의 최저 점수가 어떻게 돼요?"
        packet,_=self.uni.retrieve(self.uni.select(q))
        fact,=packet["외국어 인증 원표의 학과별 점수 판정"]["점수 비교"]
        self.assertEqual((fact["적용 대상"],fact["최소 점수"]),("컴퓨터공학과",80))
        self.assertNotIn("기준 충족",fact)

    def test_followup_asks_for_a_new_column_of_the_graph_verified_course(self):
        previous={"n":1,"q":"표준현장실습4의 학수번호는요?","resolved":"표준현장실습4의 학수번호는요?",
                  "a":"표준현장실습4의 학수번호는 CDA0173입니다.","subjects":[]}
        plan=asyncio.run(resolve(self.knowledge,None,"그건 실습기간이 몇 주인가요?",[previous]))
        self.assertEqual(plan["action"],"lookup")
        self.assertIn("CDA0173",plan["lookup"])
        packet,rows=self.uni.retrieve(self.uni.catalog_lookup(plan["lookup"],plan["course_subjects"]))
        self.assertTrue(any(r.get("code")=="CDA0173" for r in rows))
        self.assertIn("실습기간",json.dumps(packet,ensure_ascii=False))
        previous["a"]="학수번호는 XYZ1234입니다."
        other=asyncio.run(resolve(self.knowledge,None,"그건 실습기간이 몇 주인가요?",[previous]))
        self.assertNotIn("XYZ1234",other["lookup"])
        pending={**previous,"a":"과목명이 같은 학과가 여러 곳이에요. 어느 학과인가요?","pending":"동명 교과목의 개설 구분"}
        follow=asyncio.run(resolve(self.knowledge,None,"그건 실습 기간 기준으로 몇 주인가요?",[pending]))
        self.assertEqual(follow["action"],"lookup")
        shared,_=self.uni.retrieve(self.uni.catalog_lookup(follow["lookup"],follow["course_subjects"]))
        self.assertEqual(shared["동명과목의 요청 열 대조"]["질문한 항목"]["실습기간(주)"]["모든 해당 편성행의 값"],12)
        thesis={"n":1,"q":"졸업논문은 전필인가요?","resolved":"졸업논문은 전필인가요?",
                "a":"졸업논문(CDA0034)은 전필입니다.","subjects":[]}
        hours=asyncio.run(resolve(self.knowledge,None,"그거 몇 학점이죠?",[thesis]))
        self.assertEqual(hours["action"],"lookup")
        self.assertIn("CDA0034",hours["lookup"])
        first=asyncio.run(resolve(self.knowledge,None,"그걸 우리 학과에서 인정해 준대요? 이름을 써 주세요.",[]))
        self.assertEqual(first["action"],"clarify")
        self.assertEqual(len(first["missing_fields"]),2)

    def test_major_application_context_keeps_same_course_retake_policy(self):
        q="복수전공 신청 뒤 같은 과목을 다시 이수하면 2학점과 이번 2학점이 총 취득학점에 두 번 들어가나요?"
        plan=self.uni.select(q)
        packet,rows=self.uni.retrieve(plan)
        result=packet["같은 과목을 다시 이수한 경우"]
        self.assertEqual(result["동일과목 재이수 후 최종 취득학점"],2)
        self.assertFalse(result["동일과목 학점 이중 산입"])
        self.assertTrue(any("재수강으로 간주" in r["text"] and "삭제" in r["text"] for r in rows))
        different=self.uni.policy_section("두 전공에서 각각 이수하는 동일과목을 복수전공 학점으로 중복인정할 수 있나요?")
        self.assertNotIn("repeat_rule_ids",different)

    def test_number_verification_reads_both_sides_of_a_mismatched_pair(self):
        question="과목명은 영양과건강으로 확정했어요. 메모에 쓴 GEA8837이 이 수업 번호인지 확인해 주세요."
        packet,rows=self.uni.retrieve(self.uni.select(question))
        facts=packet["과목명과 기입한 학수번호 대조"]
        self.assertEqual({r["학수번호"] for r in facts["과목명으로 조회"]},{"GEA7283"})
        self.assertEqual({r["과목명"] for r in facts["번호로 조회"]},{"노동의과거와현재이해"})
        self.assertEqual({r["code"] for r in rows},{"GEA7283","GEA8837"})
        _,_,anchors=course_identity_fields(facts)[0]
        self.assertEqual(set(anchors),{"영양과건강","GEA7283","GEA8837","노동의과거와현재이해"})
        matched,_=self.uni.retrieve(self.uni.select(question.replace("GEA8837","GEA7283")))
        self.assertTrue(course_identity_fields(matched["과목명과 기입한 학수번호 대조"])[0][1]["두 번호가 같음"])

    def test_general_education_area_category_and_competency_are_distinct(self):
        for question,expected in (
                ("GEA8649 이거 어느 교양 영역 과목이고 핵심역량은 뭘로 잡혀요?",{"영역":"인문예술","핵심역량":"실용적융복합"}),
                ("GEA5051은 균형교양이야 확대교양이야? 어느 영역인지도 알려줘.",{"이수구분":"확대교양","영역":"언어의세계"}),
                ("GEA8602 교양구분이랑 영역명 머에여",{"이수구분":"확대교양","영역":"소양교육"})):
            packet,_=self.uni.retrieve(self.uni.select(question))
            row=packet["2026창원캠퍼스편람"][0]
            self.assertEqual({k:"".join(row[k].split()) for k in expected},expected)

    def test_programme_classification_uses_the_programmes_own_course_cells(self):
        question="마이크로디그리 14번 첨단 반도체 및 전자소재 이수표의 MSA0023하고 MSA0016가 필수인지 선택인지 서로 헷갈려요."
        plan=self.uni.select(question)
        packet,rows=self.uni.retrieve(plan)
        actual={r["학수번호"]:r["이수구분"] for r in packet["과정 교육과정표의 과목별 행"]}
        self.assertEqual(actual,{"MSA0023":"필수","MSA0016":"필수"})
        self.assertEqual({r["page"] for r in rows},{515})

    def test_course_content_comparison_reads_printed_descriptions_and_catalogue(self):
        question="사림아너스디딤돌이랑 탐방실습 모두 합숙이라는데, 신입생 진로설계와 산업체 방문은 어느 과목 쪽인가요?"
        packet,rows=self.uni.retrieve(self.uni.select(question))
        descriptions={r["과목"]:r["내용"] for r in packet["교과목 개요"]}
        self.assertIn("진로 설계",descriptions["사림아너스디딤돌"])
        self.assertIn("기업을 방문",descriptions["탐방실습"])
        self.assertEqual({r["page"] for r in rows},{51,52})

    def test_specialization_column_does_not_replace_status_or_shift_semesters(self):
        query="기초과학부 수리과학전공 MAA2005의 학년, 학기와 이수구분을 확인하려고요."
        packet,_=self.uni.retrieve(self.uni.select(query))
        course=packet["2026창원캠퍼스편람"][0]
        self.assertEqual((course["학년"],course["편성학기"],course["이수구분"].replace(" ","")),("2","1","전공선택"))

    def test_course_inside_department_name_is_not_a_third_summand(self):
        self.assertEqual(self.uni.named_courses("표준현장실습1과 현장실습1의 학점은요?"),["표준현장실습1","현장실습1"])
        self.assertEqual(self.uni.named_courses("표준현장실습1의 학점은요?"),["표준현장실습1"])
        q="정보통신공학과에서 ICA0161와 ICA0158을 둘 다 이수하면 두 과목 학점 합계는 얼마가 되나요?"
        packet,_=self.uni.retrieve(self.uni.select(q))
        self.assertEqual(packet["서로다른과목의학점합계"],15)
        self.assertEqual({r["학수번호"] for r in packet["2026창원캠퍼스편람"]},{"ICA0161","ICA0158"})
        self.assertIn("통신공학",self.uni.named_courses("정보통신공학과의 통신공학 수업도 궁금해요"))

    def test_required_course_completion_and_its_credit_value_are_independent(self):
        question="전공필수 21학점을 채웠는데 0학점짜리 심층상담을 생략해도 전필이 끝난 거야?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        roles={r["이수구분"].replace(" ",""):r for r in packet["개설 구분에 따른 편성값"]}
        self.assertTrue(roles["전공필수"]["해당 편성에서 이 과목 자체가 필수"])
        self.assertFalse(roles["전공필수"]["학점 합계만으로 이 과목 이수를 대체할 수 있음"])
        self.assertFalse(roles["전공선택"]["해당 편성에서 이 과목 자체가 필수"])
        parts=offering_scope_fields(packet)
        self.assertEqual([p[1]["이 과목 미이수 허용"] for p in parts],[False,True])
        self.assertFalse(parts[0][1]["전공필수 합계학점 충족으로 이 지정과목 이수를 대체할 수 있음"])
        self.assertEqual(parts[0][1]["해당 과목의 편성학점"],"0학점")
        self.assertEqual(parts[-1][1]["확인할 학생 정보"],"소속 학과")
        for _,data,anchors in parts:
            self.assertIn(data["편성표에서 확인한 예시 학과"],anchors)
            role=roles[data["그 학과에서의 이수구분"].replace(" ","")]
            self.assertIn(data["편성표에서 확인한 예시 학과"],role["개설 구분 예시"])
        self.assertIn("0학점",parts[0][2])
        self.assertNotIn("0학점",offering_scope_fields(packet,question)[0][2])
        self.assertIn("0학점",offering_scope_fields(packet,"10학점짜리라고 들었는데 생략해도 돼요?")[0][2])

    def test_course_credit_does_not_require_a_department_to_explain_fixed_targets(self):
        question="대학영어Ⅰ이 2학점인 건 아는데 이것 때문에 졸업 총학점 목표 자체가 내려가진 않죠? 단일전공 26학번이에요."
        self.assertNotEqual(asyncio.run(resolve(self.knowledge,None,question,[]))["action"],"clarify")
        packet,_=self.uni.retrieve(self.uni.select(question))
        data=packet["과목 취득학점과 교육과정 졸업 기준"]
        self.assertTrue(any("졸업학점" in rule for rule in data["적용 근거"]))
        self.assertIn(2,[r["편성학점"] for r in data["교과목"]])
        self.assertNotIn("질문에 명시한 학과의 기준",data)
        _,facts,anchors=course_threshold_fields(data)[0]
        self.assertEqual(facts["졸업 기준의 적용 시점"],"입학 시 교육과정")
        self.assertFalse(facts["개별 수강이 졸업 기준을 변경함"])
        self.assertIn("2학점",anchors)
        self.assertFalse(course_threshold_fields({**data,"적용 근거":[]}))

    def test_course_column_value_can_contain_a_campus_program_name(self):
        q="『응용수학』, 『현대사회와마음건강』 중에서 교과목표에 관련학과가 ‘교양교육원 (사림아너스)’로 적힌 수업을 골라야 해요. 어느 쪽이에요?"
        packet,rows=self.uni.retrieve(self.uni.select(q))
        self.assertEqual(packet["후보 과목의 열 대조"],{"편성표 열":"관련학과","일치한 표기":"교양교육원 (사림아너스)","해당 과목명":["현대사회와마음건강"]})
        self.assertTrue(any(r.get("name")=="현대사회와마음건강" for r in rows))

    def test_counted_teaching_rule_preserves_its_own_exceptions(self):
        cases=[
            ("교직 적성·인성검사 횟수만 비교하고 싶어요. 2011학번과 2026학번이 모두 한 번 적격 통과했다면 누가 더 받아야 해요?",
             ("2012 이전 입학자는 1회","적격통과 필수","2회 실시")),
            ("유아교육과 친구와 일반 교직 학생인 저는 26학번이고 성인지 교육을 각각 두 번 들었어요. 횟수 기준을 누가 채웠나요?",
             ("2021 입학자부터","교직 및 교육대학원 2회","유아교육과 특수교육과 4회"))]
        for question,clauses in cases:
            with self.subTest(question=question):
                plan=self.uni.select(question)
                packet,rows=self.uni.retrieve(plan)
                provision,=packet["횟수와 이수 결과를 명시한 조항"]
                self.assertEqual([row["page"] for row in rows],[550])
                for clause in clauses:self.assertIn(clause,provision["원문"])
        q="26학번 복학생이 교직 적성·인성검사에 한 번 응시했는데 ‘응시’만 확인됐어요. 졸업 전 확인할 결과와 횟수는요?"
        actual,_=self.uni.retrieve(self.uni.select(q))
        status=actual["응시·결과 확인 상태와 총 횟수"]
        self.assertEqual(status["총 실시 횟수"],"2회")
        self.assertTrue(source_statement_matches(status,"재학 중 총 2회 실시하며, 기존 회차의 적격통과 결과를 확인해야 합니다."))
        self.assertFalse(source_statement_matches(status,"응시 기록만 있어 추가로 2회 적격통과를 받아야 합니다."))

    def test_required_language_score_and_degree_thesis_are_distinct_sources(self):
        plan=self.uni.select("졸업인증 서류에 영어 FLEX 629점을 적었어요. 컴공 학생과 영어영문학과의 점수 기준이 각각 얼마인가요?")
        packet,rows=self.uni.retrieve(plan)
        text=" ".join(r["근거"] for r in packet["해당 장의 원문과 규정 표"])
        self.assertIn("FLEX: 530",text)
        self.assertIn("FLEX: 630",text)
        self.assertIn(570,[r["page"] for r in rows])
        question="사학과에서 졸업논문 대체시험 이름을 적어 달래요. 옆 행 철학과에도 같은 시험이 지정돼 있나요?"
        packet,rows=self.uni.retrieve(self.uni.select(question))
        self.assertEqual(packet["학과별 졸업논문 대체 요건"],{"사학과":"해당사항 없음","철학과":"해당사항 없음"})

    def test_foreign_language_certification_keeps_department_exception(self):
        question="외국인 유학생으로 한국어능력시험 4급을 땄는데, 내국인처럼 선택인증도 두 영역 챙겨야 하나요?"
        packet,rows=self.uni.retrieve(self.uni.select(question))
        facts=packet["유학생 인증 판정 조항"]
        self.assertIn("만 적용",facts["적용 인증"])
        self.assertEqual(facts["최소 등급"],4)
        self.assertIn("해당 학과 기준을 따름",facts["학과별 적용 조건"])
        self.assertIn(570,[r["page"] for r in rows])

    def test_foreign_only_question_projects_the_matching_rule(self):
        question="외국인 학생이 TOPIK 3급인데 다른 선택인증으로 대체할 수 있나요?"
        packet,rows=self.uni.retrieve(self.uni.select(question))
        criteria=packet["유학생 인증 판정 조항"]
        self.assertFalse(criteria["다른 인증으로 대체 가능"])
        self.assertFalse(criteria["제시한 등급의 공통 최소 기준 충족"])
        self.assertEqual({570},{r["page"] for r in rows})

    def test_checking_a_students_stated_category_reads_the_named_course(self):
        question="이수계획서에서 지구화시대의종교 옆에 전공필수, 4학점이라고 적었어요. 표에 있는 이수구분과 학점으로 바로 써주실래요?"
        context=asyncio.run(resolve(self.knowledge,None,question,[]))
        self.assertNotEqual(context["action"],"clarify")
        packet,_=self.uni.retrieve(self.uni.select(question))
        row=packet["요청 과목의 편성표 값"][0]
        self.assertEqual((row["이수구분"].replace(" ",""),row["편성학점"]),("균형교양",3))
        question="심층상담에 전공필수 / 0학점이라고 입력했습니다. 잘 옮겼나요?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        groups=packet["개설 구분에 따른 편성값"]
        self.assertEqual({r["이수구분"].replace(" ","") for r in groups},{"전공필수","전공선택"})

    def test_known_department_unknown_track_can_show_the_credit_table(self):
        q="2026 컴공 학생인데 이수유형을 모릅니다. 제 졸업 잔여학점은 얼마인가요?"
        context=asyncio.run(resolve(self.knowledge,None,q,[]))
        packet,rows=self.uni.retrieve(context["track_options_plan"])
        by_track={r["이수유형"]:r["졸업잔여학점"] for r in packet["적용할 이수유형 확인"]["원표의 이수유형별 학점"]}
        self.assertEqual((by_track["단일전공"],by_track["복수전공"]),(18,51))
        self.assertTrue(all(row["page"]==261 for row in rows))

    def test_historic_table_compares_students_figures_with_official_cells(self):
        q="2023학번 건설시스템공학전공 학생인데 졸업잔여 칸에 22, 졸업학점에 130을 썼는데 어디를 고쳐야 하나요?"
        packet,rows=self.uni.retrieve(self.uni.select(q))
        facts=packet["입학연도별 이수학점 원표"]
        fields=facts["학생이 적은 값과 원표 대조"]
        self.assertEqual(fields["졸업잔여학점"],{"학생 기입":22,"편람 기준":19,"수정 필요":True})
        self.assertEqual(fields["졸업학점"],{"학생 기입":130,"편람 기준":130,"수정 필요":False})
        self.assertEqual(facts["단위"],"학점")
        self.assertIn(601,[r["page"] for r in rows])

    def test_explicit_page_binds_requested_columns_to_named_department(self):
        q="편람 원본 547쪽에서 국어국문학과 교직과정의 입학정원과 선발인원, 표시과목을 알려 주세요."
        packet,rows=self.uni.retrieve(self.uni.select(q))
        result=packet["지정한 면에서 확인한 표의 행과 열"]
        self.assertEqual(len(result),1)
        self.assertEqual({k:v.replace(" ","") for k,v in result[0]["요청한 열"].items()},
                         {"표시과목":"국어","입학정원":"31","선발인원":"3"})
        self.assertIn(":t1:r1",[r["id"].split(":p547")[1] for r in rows])

    def test_page_number_preserves_the_requested_capability_matrix_columns(self):
        q="경영학과 편람 원본 178쪽에서 '창의적사고 역량'과 '인사조직 관리능력', '마케팅 관리능력'의 연계성을 비교해 주세요."
        packet,rows=self.uni.retrieve(self.uni.select(q))
        self.assertEqual({r["page"] for r in rows},{178})
        self.assertIn("조회한 학과 통계표",packet)
        self.assertEqual(self.uni.select(q.replace("178쪽","547쪽"))["op"],"page")

    def test_course_switch_computes_both_hour_columns_including_zero(self):
        department="사학과"
        previous=department+" MHA0090 수업을 먼저 찾아 줘요."
        now="비교 대상은 MHA0096예요. 앞 수업이랑 이 수업을 하나씩 신청하는 안의 이론 시수와 실기 시수 합을 따로 적어 줄래요?"
        ids=self.uni.course_evidence("MHA0090",[department])
        history=[{"n":1,"q":previous,"resolved":previous,"a":"","subjects":[department],"evidence":ids,"pages":[104]}]
        packet,_,_=contextual_packet(self.knowledge,now,history,None)
        result=packet["편성표에서 비교한 시수"]
        self.assertEqual((result["직전_조회_과목"],result["이번_조회_과목"]),("MHA0090","MHA0096"))
        self.assertEqual(result["합계"],{"이론시수":6,"실기시수":0})
        self.assertEqual((result["주당 전체시수 합계"],result["두 과목 편성학점 합계"]),(6,6))

    def test_ordered_followup_keeps_both_course_codes_and_collapses_matching_printed_rows(self):
        subject="스마트오션모빌리티공학과"
        previous=subject+" 편람에서 SBA0160랑 SBA0144 두 과목명을 순서대로 찾아 줄래요?"
        current=subject+"에서 SBA0160부터 얘기했던 계획서요. 뒤쪽 수업을 전필로 써 놨는데 그 분류가 맞나? 앞쪽 수업의 구분도 옆에 써 줘요."
        decision=asyncio.run(resolve(self.knowledge,None,current,[{"n":1,"q":previous,"resolved":previous,"a":"", "subjects":[subject]}]))
        packet,rows=self.uni.retrieve(decision["ordered_course_plan"])
        ordered=packet["대화에서 학생이 지정한 순서의 과목"]
        self.assertEqual([r["학수번호"] for r in ordered],["SBA0160","SBA0144"])
        self.assertEqual([r["이수구분"].replace(" ","") for r in ordered],["전공선택","전공선택"])
        self.assertEqual({r["page"] for r in rows},{231,232})

    def test_course_name_across_word_boundary_does_not_select_a_different_subject(self):
        q="교직 국어 표시과목 준비 중이에요. 교과교육영역 표에 실린 세 과목 중 국어논리및논술만 남았는데, 몇 학년 몇 학기에 몇 학점인가요?"
        packet,rows=self.uni.retrieve(self.uni.select(q))
        courses=packet["과정 교육과정표의 과목별 행"]
        self.assertEqual([(r["과목"],r["개설학기"],r["편성학점"]) for r in courses],[("국어논리및논술","3학년 2학기","2")])

    def test_degree_course_names_and_choice_requirements_read_from_original_rows(self):
        plan=self.uni.select("컴공 졸업하려면 필수로 들어야 하는 과목 이름을 전부 알려줘")
        packet,rows=self.uni.retrieve(plan)
        required=packet["과목별 전공필수 전체"]
        self.assertEqual((len(required),packet["전공필수 이수학점"]),(9,21))
        self.assertEqual(set(packet["이수해야 하는 0학점 전공필수"]),{"졸업논문","심층상담"})
        self.assertEqual(packet["전공선택 편성 과목 수"],34)
        self.assertEqual(packet["학점배분표상 전공선택 합계"],57)
        areas=packet["기초교양 영역별 이수법"]
        self.assertIn("대학생활의설계",areas["미래설계"]["지정 과목"])
        self.assertEqual(areas["AI융합기초"]["이수학점"],3)
        self.assertIn("한 묶음에서 택1",areas["AI융합기초"])
        self.assertFalse(any("인문사회계열" in name for name in areas["AI융합기초"]["편성표 과목명"]))
        self.assertTrue(any("자연공학계열" in name for name in areas["AI융합기초"]["편성표 과목명"]))
        self.assertTrue(areas["열린사고와표현"]["대상자만 선택 가능"])
        self.assertIn("대학영어Ⅱ",areas["글로벌의사소통"]["편성표 과목명"])
        self.assertEqual(packet["대학영어 이수면제 규정"],{"면제로 취득하는 학점":0,"따로 이수할 교양학점":2})
        self.assertEqual(packet["교양잔여 선택학점"],13)
        self.assertFalse(packet["확대교양 별도 필수학점"])
        self.assertTrue(any("각 1과목" in v for v in packet["균형교양"]["방법"]))
        self.assertEqual({33,34,49,261,262,263},{r["page"] for r in rows})

    def test_stated_credit_does_not_hide_the_question_about_mandatory_attendance(self):
        for question,department,category in (("졸업논문은 0학점인데도 꼭 이수해야 해요?","컴퓨터공학과","전공필수"),
                                             ("체육학과 구급법은 안 들어도 돼요?","체육학과","전공선택")):
            plan=self.uni.catalog_lookup(question,[department])
            packet,_=self.uni.retrieve(plan)
            course=packet["교과목 개별 이수 의무"]["과목 편성표"][0]
            self.assertEqual(course["이수구분"].replace(" ",""),category)
            self.assertNotIn("지정한 과목표 열",packet)
        for name,method in (("대학생활의설계","대학생활의설계"),("인공지능과디지털사회","택1")):
            packet,rows=self.uni.retrieve(self.uni.select(name+" 과목을 꼭 들어야 해요?"))
            evidence=packet["교과목 개별 이수 의무"]["교양 영역의 이수방법과 적용 예외"]
            self.assertTrue(any("이수방법="+method in rule.replace(" ","") for rule in evidence))
        question="GEA7260 컴퓨터개론은 졸업을 위해 반드시 이수해야 하나요?"
        packet,rows,_=self.uni.retrieve_checked(self.uni.select(question),question)
        _,user=writer_input(question,packet,[])
        recommendations=json.loads(user["content"].split("\n",1)[1])["확인한 학과 권장표의 등재 행"]
        self.assertEqual([(r["학수번호"],r["표의 학과"]) for r in recommendations],[("GEA7260",["컴퓨터공학과"])])
        self.assertIn(261,[r["page"] for r in rows])

    def test_new_named_course_is_resolved_in_a_fresh_and_an_existing_room(self):
        question="대학생활의설계 몇 학점이야?"
        history=[{"n":1,"q":"컴공 졸업 과목","a":"이전 답","resolved":"컴퓨터공학과 졸업 과목",
                  "subjects":["컴퓨터공학과"],"evidence":["irrelevant"],"pages":[261]}]
        context=asyncio.run(resolve(self.knowledge,None,question,history))
        for plan in (self.uni.select(question),self.uni.catalog_lookup(question,context["course_subjects"])):
            _,rows=self.uni.retrieve(plan)
            self.assertEqual([(r["code"],r["credits"],r["page"]) for r in rows],[("GEA8001",1,34)])
        self.assertEqual(context["action"],"lookup")

    def test_cross_page_allocation_and_split_offerings(self):
        plan=self.uni.select("경영학과 단일전공 졸업 때 꼭 들어야 하는 과목 이름이 궁금해요.")
        data,rows=self.uni.retrieve(plan)
        self.assertEqual((data["전공필수 이수학점"],data["전공선택 편성 과목 수"],data["학점배분표상 전공선택 합계"]),(15,30,60))
        self.assertTrue({178,179,180,181}<={r["page"] for r in rows})
        degree=self.uni.select("24학번 국어국문학과에 26학번 필수 수업이 그대로 적용되나요?")
        packet,rows=self.uni.retrieve(degree)
        self.assertIn("학번별 적용 원칙",packet)
        self.assertEqual(packet["학번별 적용 원칙"],{"졸업학점 및 영역별 이수학점":"입학 시 교육과정","실제 이수할 교과목":"개편된 교육과정"})
        self.assertTrue({13,81}<={r["page"] for r in rows})

    def test_waiver_leaves_each_threshold_intact(self):
        for general,total,expected in [(32,128,(2,2)),(35,129,(0,1)),(33,132,(1,0))]:
            q=f"26학번 컴공 단일전공이고 대학영어 면제인데 교양 {general}, 총학점 {total}. 각각 몇 점 부족해요?"
            answer=policy_math(self.knowledge,q)
            values=answer.facts["항목별 이수·부족 학점"]
            self.assertEqual((values["교양"]["부족학점"],values["졸업 총학점"]["부족학점"]),expected)
            self.assertIn("graduation_total_credits",answer.fields)

    def test_campus_general_credit_bounds_include_the_applicable_footnotes(self):
        answer = policy_math(self.knowledge, "교양은 최소 몇 학점이고 졸업학점에는 최대 몇 학점까지 인정되나요?")
        bounds = answer.facts["교양 학점 기준과 적용 대상"]
        self.assertEqual(bounds["최소 이수학점"]["일반"], 34)
        self.assertEqual(bounds["졸업에 인정되는 교양학점 상한"], {"일반": 42, "예술대학": 50})
        notes = bounds["최소 이수학점"]["대상별 예외 원문"]
        self.assertTrue(any("26학점" in note and "간호학과" in note for note in notes))
        self.assertTrue(any("편입생" in note for note in notes))
        self.assertEqual({row["kind"] for row in answer.rows}, {"CreditThreshold", "CreditRecognitionCap"})
        cap = campus_general_credit_bounds(self.knowledge, "교양과목인정상한은")
        self.assertEqual(set(cap.facts["교양 학점 기준과 적용 대상"]), {"졸업에 인정되는 교양학점 상한"})
        self.assertIsNone(campus_general_credit_bounds(self.knowledge, "컴공교양최소와상한"))
        self.assertIsNone(campus_general_credit_bounds(self.knowledge, "교양상한초과학점도성적표에남나요"))

    def test_course_with_different_department_credits_requires_a_scope(self):
        plan=self.uni.select("운동재활트레이닝이 몇 학점이에요?")
        self.assertEqual(plan["op"],"course_scope")
        packet,_=self.uni.retrieve(plan)
        self.assertEqual({v["개설 구분"] for v in packet["같은 이름의 편성 과목"]},{"체육학과","스마트헬스케어학과"})
        prior=[{"n":1,"q":"운동재활트레이닝이 몇 학점이에요?","resolved":"운동재활트레이닝이 몇 학점이에요?",
                "a":"어느 학과인가요?","pending":"동명 교과목의 개설 구분","subjects":[]}]
        context=asyncio.run(resolve(self.knowledge,None,"체육학과 과목이에요.",prior))
        selected=self.uni.catalog_lookup(context["lookup"],context["course_subjects"])
        _,rows=self.uni.retrieve(selected)
        self.assertEqual([(r["code"],r["credits"]) for r in rows],[("PEA0181",2)])

    def test_recommended_course_aliases_restrict_homonyms_to_the_printed_table(self):
        packets=[]
        for label in ("학과지정교과목","학과 권장 교과목"):
            plan=self.uni.select(f"공업수학이 {label}인 건 알겠는데 거기 적힌 학수번호랑 학점은요?")
            packet,source=self.uni.retrieve(plan)
            rows=packet["학과 권장 교과목에서 조회한 값"]["조회한 행"]
            self.assertEqual([(r["학수번호"],r["학점"]) for r in rows],[("GEA7301","3")])
            self.assertIn("컴퓨터공학과",rows[0]["표의 학과"])
            self.assertTrue(all(r["code"]=="GEA7301" for r in source))
            packets.append(rows)
        self.assertEqual(packets[0],packets[1])
        plan=self.uni.catalog_lookup("공업수학의 학과 지정 교과목 표 이수학기를 알려주세요.",["신소재공학부"])
        rows=self.uni.retrieve(plan)[0]["학과 권장 교과목에서 조회한 값"]["조회한 행"]
        self.assertEqual([(r["표의 학과"],r["이수학기"]) for r in rows],[(["신소재공학부"],"2학기")])
        plan=self.uni.select("컴퓨터개론은 학과에서 권장하는 학기랑 꼭 이수해야 하는지가 궁금해요.")
        answer=self.uni.retrieve(plan)[0]["학과 권장 교과목에서 조회한 값"]
        self.assertEqual(answer["조회한 행"][0]["이수학기"],"1-1")
        self.assertFalse(answer["이 권장표가 개별 과목의 필수 이수를 지정함"])

    def test_recommendation_writer_keeps_year_and_term_distinct(self):
        question="공업수학의 학과 권장 이수 시기는 언제죠?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        source=packet["학과 권장 교과목에서 조회한 값"]["조회한 행"]
        values=json.loads(writer_input(question,packet,[])[-1]["content"].split("\n",1)[1])
        self.assertEqual({r["이수학기"] for r in source},{"2-1","2학기"})
        self.assertEqual({r["이수학기"] for r in values["조회한 행"]},{"2학년 1학기","2학기"})

    def test_recommendation_code_survives_projection_with_both_printed_columns(self):
        question="원본 390쪽 학과권장교과목 표의 GEA7301를 옮겨 적는데, 학점 말고 시수까지 필요해요. 과목명과 두 값을 알려 주세요."
        packet,source=self.uni.retrieve(self.uni.select(question))
        table=packet["학과 권장 교과목에서 조회한 값"]
        _,values,anchors=recommendation_row_fields(question,table)[0]
        self.assertEqual(values,{"교과목명":"공업수학","조회한 원표의 학수번호":"GEA7301","학점":"3학점","시수":"3시간"})
        self.assertTrue(any("3학점" in group for group in anchors))
        self.assertTrue(any("3시간" in group for group in anchors))
        self.assertEqual({r["page"] for r in source},{390})

    def test_programmes_and_departments_share_a_title_but_not_always_a_code(self):
        for title,extra,pg in (("캡스톤디자인","MFA9018",493),("현장실습1","MFA9019",494)):
            q=f"{title} 학수번호를 알려주세요."
            plan=self.uni.select(q)
            self.assertEqual(plan["op"],"program_course_identity")
            packet,rows=self.uni.retrieve(plan)
            facts=packet["학과와 별도 과정의 편성 조회"]
            self.assertTrue(facts["학과·교양 표에서 확인한 편성"])
            self.assertIn(extra,[r["학수번호"] for r in facts["별도 과정 표에서 확인한 편성"]])
            self.assertIn(pg,[r["page"] for r in rows])
        for title,code in (("머신러닝이해","OSA0702"),("현장실습4","OSA0206")):
            plan=self.uni.select(f"{code}의 과목명은 뭐예요?")
            packet,rows=self.uni.retrieve(plan)
            facts=packet["학과와 별도 과정의 편성 조회"]
            self.assertTrue(any(r["과목"]==title and r["학수번호"]==code for r in facts["별도 과정 표에서 확인한 편성"]))
            self.assertTrue(rows)

    def test_goal_attribute_lookup_returns_the_asserted_pair_and_source(self):
        q="대학 교육목표 표에서 현장 적응이랑 봉사정신을 각각 어느 인재상에 연결해야 해요?"
        packet,rows=self.uni.retrieve(self.uni.select(q))
        self.assertEqual(packet["대학 교육목표 표의 세부 특성과 인재상"],{"현장적응 능력":"실용적 전문인","실천적 봉사정신":"소통적 감성인"})
        self.assertTrue(all(r["kind"]=="표행" for r in rows))
        q="교양 계획서에 문해력과 의사소통 능력을 기르고 싶다고 썼어요. 이 취지에 해당하는 교양 구분은?"
        packet,rows=self.uni.retrieve(self.uni.select(q))
        self.assertEqual(packet["교양 영역별 개념과 목표"]["해당 교양 구분"],"기초교양")
        self.assertEqual({r["page"] for r in rows},{31})

    def test_public_policy_uses_the_relevant_clause_even_when_the_course_table_has_credits(self):
        probes=(("과목번호를 숫자 네 자리로만 써도 되나요?","학수번호 구성",15),
                ("강좌 이름 끝의 단계는 로마자로만 표시하나요?","강좌 단계 표기",15),
                ("교직 복수전공 50학점을 일반 졸업소요학점으로 봐도 되나요?","교원자격과 졸업소요학점",550),
                ("교양 면제 대상인 편입생도 일반 복수전공을 신청할 수 있나요?","복수전공 지원 자격",476),
                ("경영학과에서 교과학점과 논문 외에 필요한 요건은?","졸업의 공통 요건",565),
                ("무용학과 학생의 교양 45학점에 예술대와 일반 학과 상한 차이는?","교양 인정 상한",33),
                ("이학융합학부에서 전공을 고를 때 다른 단과대도 선택되나요?","학부에서 전공 배정",63),
                ("전적대 과목이 전필과 동일하다면 학과가 다른 수업을 지정할 수 있나요?","전적대 동일과목과 전공필수",17),
                ("경영계열 자율전공학부가 국제무역학과 야간을 지망할 때 배정 제한은?","학부 배정 제한",58))
        for q,topic,page in probes:
            with self.subTest(question=q):
                ctx=asyncio.run(resolve(self.knowledge,None,q,[]))
                plan=ctx.get("published_rule_plan") or self.uni.select(q)
                packet,rows=self.uni.retrieve(plan)
                data=packet["질문의 대상과 일치한 편람 조항"]
                self.assertEqual(data["질문한 규정"],topic)
                self.assertTrue(data["편람에서 확인한 조항"])
                self.assertIn(page,[r["page"] for r in rows])

    def test_allocation_rounding_uses_the_year_and_rounding_direction_of_the_applicable_faculty(self):
        for faculty,year,rounding,amount in (("사회계열",2026,"절상",15),("인문계열",2025,"절사",14)):
            question=f"{faculty} 자율전공 학생의 희망학과 {year} 정원이 29명이라면 배정 인원은 몇 명인가요?"
            with self.subTest(faculty=faculty):
                packet,rows=self.uni.retrieve(self.uni.select(question))
                provision=packet["질문의 대상과 일치한 편람 조항"]
                result=provision["질문에서 가정한 정원에 적용한 계산"]
                self.assertEqual(result["소수점 처리"],rounding)
                self.assertEqual(result["규정의 기준 연도"],f"{year}학년도")
                self.assertEqual(result["반올림 전 인원"],"14.5")
                self.assertEqual(result["이 기준 연도의 정원을 가정한 배정 가능 인원"],f"{amount}명")
                self.assertTrue(all(faculty in row["department"] for row in rows))

    def test_activity_duration_rounds_at_the_boundary_from_the_same_graph_row(self):
        q="다른 날의 독립된 교육형 활동에 2시간 29분, 2시간 30분 참여했어요. 각 활동 환산점수는요?"
        packet,rows=self.uni.retrieve(self.uni.select(q))
        scoring=packet["활동별 마일리지 환산"]
        self.assertEqual([v["환산점수"] for v in scoring["각각 이수 조건을 충족할 때"]],["2점","3점"])
        self.assertEqual({r["page"] for r in rows},{574})
        self.assertIsNone(self.uni.handbook.activity_score_plan(q.replace("다른 날의 독립된","같은 날의")))
        minutes=q.replace("2시간 29분, 2시간 30분","29분, 30분, 1시간 반")
        packet,_=self.uni.retrieve(self.uni.select(minutes))
        self.assertEqual([r["환산점수"] for r in packet["활동별 마일리지 환산"]["각각 이수 조건을 충족할 때"]],["0점","1점","2점"])

    def test_program_regulation_and_catalogue_name_are_recovered_from_the_printed_page(self):
        question="평생교육사 법령과목 ‘노인교육론’으로 묶인 우리 학교 과목명과 번호는요?"
        packet,rows=self.uni.retrieve(self.uni.select(question))
        text=" ".join(r["원문"] for r in packet["조회한 쪽의 본문 단락과 표 주석"])
        self.assertIn("노인과사회",text)
        self.assertIn("GEA3025",text)
        self.assertTrue(any(r["id"]=="cwnu:changwon:2026:p541" for r in rows))
        question="인문계열과 사회계열은 학과 배정 인원을 계산할 때 어느 연도 정원을 써요?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        passages=packet["조회한 쪽의 본문 단락과 표 주석"]
        self.assertTrue(any(r["PDF면"]==53 and "2025학년도 입학정원" in r["원문"] for r in passages))
        self.assertTrue(any(r["PDF면"]==56 and "2026학년도 입학정원" in r["원문"] for r in passages))
        question="비학점 창업 특강을 산학협력 인증의 창업교육 교과목으로 인정받을 수 있나요?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        continuation=[v["원문"] for v in packet["조회한 쪽의 본문 단락과 표 주석"] if v["PDF면"]==575]
        self.assertTrue(any("학점이 부여되는 정규 교육과정" in t for t in continuation))
        self.assertFalse(any("교육과정 적용자 경과조치" in t for t in continuation))

    def test_partial_department_examples_do_not_become_the_only_eligible_departments(self):
        question="2학년이고 표준현장실습3을 신청하려 해요. 정규학기와 계절학기 중 언제 가능한가요?"
        packet,source=self.uni.retrieve(self.uni.select(question))
        result=student_scope_values(packet["동명과목의 요청 열 대조"])
        self.assertGreater(result["검색한 개설 구분 전체의 수"],3)
        self.assertIn("학생에게 확인할 범위",result)
        self.assertIn("그 학년을 포함하는 행의 편성학기",result["학생이 제시한 학년의 편성 여부"])
        self.assertNotIn("기재값별 해당 개설 구분",result["학년"])
        question="1학년이 표준현장실습4 신청 대상 학년인가요?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        result=student_scope_values(packet["동명과목의 요청 열 대조"])
        self.assertEqual(set(result),{"전체 학과의 편성행 대조 결과"})

    def test_bare_required_and_major_required_share_the_individual_course_obligation(self):
        question="졸업논문은 왜 학점이 0인데도 들어야 해요?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        groups=packet["개설 구분에 따른 편성값"]
        self.assertEqual({g["이수구분"].replace(" ","") for g in groups},{"필수","전공필수"})
        self.assertTrue(all(g["해당 편성에서 이 과목 자체가 필수"] for g in groups))
        sections=offering_scope_fields(packet,question)
        self.assertEqual(len(sections),1)
        self.assertEqual(sections[0][1]["공통 편성학점"],"0학점")
        self.assertFalse(sections[0][1]["학점 합계로 개별 이수 대체 가능"])

    def test_teaching_subject_selects_the_matching_rows_of_shared_course_titles(self):
        for subject,code,term in (("전기","ESA1137","3학년 1학기"),("재료","MSA0059","3학년 1,2학기")):
            with self.subTest(subject=subject):
                question=f"교직 표시과목 {subject} 기준으로 공업교육론과 공업교과교재및연구법은 같은 학기인가요?"
                packet,source=self.uni.retrieve(self.uni.select(question))
                courses=packet["과정 교육과정표의 과목별 행"]
                self.assertEqual(len(courses),2)
                self.assertEqual({r["표시과목"].replace(" ","") for r in courses},{subject})
                self.assertIn((code,term),[(r["학수번호"],r["개설학기"]) for r in courses])
                self.assertEqual(len(source),1)
        question="음악 교직 교과교육영역에서 MUA0644랑 MUA0645를 더하면 몇 학점이에요?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        self.assertEqual(packet["편성학점 합계"],5)
        question="교직 표시과목 중국어의 중국어교육론(어드벤쳐디자인)과 중국어교과교재및연구법은 같은 학기인가요?"
        packet,_=self.uni.retrieve(self.uni.select(question))
        self.assertEqual({r["개설학기"] for r in packet["과정 교육과정표의 과목별 행"]},{"2학년 1학기","3학년 2학기"})

    def test_recommendation_table_continues_across_pages_and_keeps_target_columns(self):
        plan=self.uni.select("원본 358쪽 학과권장교과목 표에서 GEA8565는 몇 학점이고 시수가 얼마예요?")
        packet,source=self.uni.retrieve(plan)
        rows=packet["학과 권장 교과목에서 조회한 값"]["조회한 행"]
        self.assertEqual([(r["교과목명"],r["학점"],r["시수"]) for r in rows],[("공업수학2","3","3")])
        self.assertEqual({r["page"] for r in source},{358})
        plan=self.uni.select("지능로봇융합공학과 학과 권장 교과목을 모두 알려 주세요.")
        _,source=self.uni.retrieve(plan)
        self.assertEqual({r["page"] for r in source},{357,358})
        plan=self.uni.select("정보통신공학과 학과지정교과목인 공업수학의 코드는요?")
        packet,_=self.uni.retrieve(plan)
        self.assertIn("공업수학",packet["학과 권장 교과목에서 조회한 값"]["이 학과의 권장표에서 찾지 못한 과목"])

    def test_term_is_bound_to_its_unit_and_blank_cells_stay_in_their_column(self):
        plan=self.uni.select("모바일프로그래밍의 편성 학기는 언제인가요?")
        compared=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]
        self.assertEqual(scoped_writer_values(compared)["모든 해당 행에 공통인 값"],{"편성학기":"2학기"})
        plan=self.uni.select("이산수학의 편성 학기는 언제인가요?")
        compared=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]
        entries=scoped_writer_values(compared)["편람의 개설 구분과 해당 열의 기재 예시"]["편성학기"]
        self.assertIn({"표의 개설 구분":"컴퓨터공학과","편성학기":"2학기"},entries)
        self.assertIn({"표의 개설 구분":"정보통신공학과","편성학기":"1학기"},entries)
        plan=self.uni.select("관련학과가 어디예요? 『일반화학』 문의하려고요.")
        compared=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]
        entries=scoped_writer_values(compared)["편람의 개설 구분과 해당 열의 기재 예시"]["관련학과"]
        self.assertIn({"표의 개설 구분":"공통 교양","관련학과":"공학융합학부"},entries)
        self.assertIn({"표의 개설 구분":"생명보건학부","관련학과":"이 열은 공란"},entries)

    def test_seasonal_term_comparison_uses_each_course_across_applicable_departments(self):
        question="표준현장실습3과 4 중 여름·겨울 표기인 쪽과 1·2학기 표기인 쪽을 나눠 적고 싶어요."
        packet,rows=self.uni.retrieve(self.uni.select(question))
        both=packet["질문한 과목별 편성학기 표기"]
        self.assertEqual([v["과목"] for v in both],["표준현장실습3","표준현장실습4"])
        self.assertGreater(len({r["department"] for r in rows}),2)
        seasons=both[0]["편람의 개설 구분과 해당 열의 기재 예시"]["편성학기"]
        self.assertEqual({r["편성학기"] for r in seasons},{"계절","하계·동계"})
        self.assertEqual(both[1]["모든 해당 행에 공통인 값"]["편성학기"],"1학기·2학기")
        plan=self.uni.catalog_lookup(question,["컴퓨터공학과"])
        both=self.uni.retrieve(plan)[0]["질문한 과목별 편성학기 표기"]
        self.assertEqual([r["모든 해당 행에 공통인 값"]["편성학기"] for r in both],["하계·동계","1학기·2학기"])
        plan=self.uni.select("표준현장실습3을 6주짜리라고 적었는데 학점과 실습 주 수를 뒤집었나요?")
        compared=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]["학생이 적은 수치의 대조"]
        self.assertIn("인공지능화학공학과",compared["편람에서 일치하는 개설 구분 예시"])
        self.assertIn("법학과",compared["다른 기간을 명시한 개설 구분 예시"])

    def test_homonymous_courses_can_answer_shared_columns(self):
        plan=self.uni.select("표준현장실습4는 몇 주이고 몇 학점인가요?")
        packet,_=self.uni.retrieve(plan)
        fields=packet["동명과목의 요청 열 대조"]
        self.assertFalse(fields["학생의 개설 구분 확인 필요"])
        self.assertEqual(fields["질문한 항목"]["학점"]["모든 해당 편성행의 값"],12)
        self.assertEqual(fields["질문한 항목"]["실습기간(주)"]["모든 해당 편성행의 값"],12)
        plan=self.uni.select("현대사회와회계의 영문 교과목명은?")
        fields=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]
        self.assertTrue(fields["학생의 개설 구분 확인 필요"])
        en=fields["질문한 항목"]["영문명"]["기재값과 개설 구분 예시"]
        self.assertIn(("공통 교양","Accounting in Modern Life"),{(v["개설 구분 예시"],v["편성값"]) for v in en})

    def test_coordinated_practicum_suffixes_use_both_courses(self):
        plan=self.uni.select("표준현장실습1과 3 중 겨울방학에 더 오래 실습하는 쪽은 어느 쪽이고 몇 주예요?")
        fields,_=self.uni.retrieve(plan)
        self.assertEqual(set(fields["과목별 실습 기간 비교"]),{"표준현장실습1","표준현장실습3"})
        self.assertEqual(fields["지정한 계절"],"동계")
        self.assertEqual(fields.get("비교 결과 과목"),"표준현장실습3")

    def test_campus_columns_follow_printed_cells_even_when_shading_splits_rows(self):
        key="cwnu:changwon:2026:p285:t1:r63"
        self.assertEqual((self.uni.units[key]["year"],self.uni.units[key]["term"]),("4","1,2"))
        plan=self.uni.select("『심층상담』 학수번호랑 핵심역량을 알려 주세요.")
        packet,sources=self.uni.retrieve(plan)
        values=packet["동명과목의 요청 열 대조"]["질문한 항목"]["핵심역량"]
        self.assertEqual(values["서로 다른 기재값 수"],2)
        self.assertEqual({v["편성값"] for v in values["기재값과 개설 구분 예시"]},{"의사소통","창의적사고"})
        self.assertTrue({"cwnu:changwon:2026:p349:t1:r62","cwnu:changwon:2026:p349:t1:r63"}.issubset(
                        {row["id"] for row in sources}))

    def test_line_breaks_do_not_create_additional_years_or_terms(self):
        plan=self.uni.select("심층상담을 신청할 수 있는 학년·학기를 확인해 주세요.")
        fields=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]["질문한 항목"]["학년"]
        self.assertEqual(fields["서로 다른 기재값 수"],3)
        self.assertEqual({v["편성값"] for v in fields["기재값과 개설 구분 예시"]},{"전 학년","1","4"})
        plan=self.uni.select("졸업논문 편성표에는 몇 학년 몇 학기예요?")
        terms=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]["질문한 항목"]["편성학기"]
        self.assertEqual(terms["서로 다른 기재값 수"],3)

    def test_roadmap_placements_keep_department_and_ability_together(self):
        plan=self.uni.select("로드맵에서 『모바일프로그래밍』의 학년·학기와 전공능력 세 칸을 함께 확인해줘.")
        packet,sources=self.uni.retrieve(plan)
        rows=packet["교육과정 로드맵의 과목 위치"]["원본 로드맵에서 확인한 배치"]
        self.assertEqual({(r["학과"],r["학년"],r["학기"],r["로드맵의 전공능력 열"]) for r in rows},
                         {("컴퓨터공학과",2,2,"문제해결 능력"),("인공지능공학과",2,2,"시스템 설계 및 개발 능력")})
        self.assertTrue({260,370}.issubset({r["page"] for r in sources}))
        plan=self.uni.catalog_lookup("이산수학은 로드맵에서 몇 학년 몇 학기에요?",["기초과학부 수리과학전공"])
        rows=self.uni.retrieve(plan)[0]["교육과정 로드맵의 과목 위치"]["원본 로드맵에서 확인한 배치"]
        self.assertEqual([(r["학년"],r["학기"],r["로드맵의 전공능력 열"]) for r in rows],[(2,1,"전공기초이해능력")])
        plan=self.uni.select("에너지기계공학과 수강 로드맵에 EHA0021을 넣으려고요. 편성된 학년과 학기는 각각 어떻게 돼요?")
        self.assertNotEqual(plan["op"],"roadmap_cells")

    def test_course_field_typo_and_student_year_use_the_complete_matching_schedule(self):
        plan=self.uni.select("『표준현장실습1』 이수구분이 뭐고 몇 학쩜인지도 궁금해요.")
        fields=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]["질문한 항목"]
        self.assertEqual(fields["학점"]["모든 해당 편성행의 값"],3)
        plan=self.uni.select("나 1학년인데 계절 현장실습1 신청 돼?")
        fields=self.uni.retrieve(plan)[0]["동명과목의 요청 열 대조"]
        self.assertEqual(fields["질문한 학년의 편성 여부"]["해당 연도 교육과정의 배치"],"모든 편성행의 대상 학년에 미포함")
        self.assertIn("편성학기",fields["질문한 항목"])


    def test_required_credit_and_count_use_catalogue_and_track_together(self):
        plan=self.uni.select("컴퓨터공학과 단일전공 전공필수는 지정된 과목을 모두 이수해야 하나요?")
        result,sources=self.uni.retrieve(plan)
        group=result["편성표 전공필수와 이수유형의 의무 대조"]
        self.assertEqual((group["편성표 전공필수 수"],group["편성표 전공필수의 학점 합"],
                          group["이수유형의 전공필수 기준학점"]),(9,21,21))
        self.assertCountEqual(group["0학점이어도 필수인 과목"],["졸업논문","심층상담"])
        self.assertTrue({"학점구조","교과목"}<={r["kind"] for r in sources})
        plan=self.uni.select("전공필수 목록 CDA0034, CDA0173을 모두 이수해야 하나요?")
        group=self.uni.retrieve(plan)[0]["편성표 전공필수와 이수유형의 의무 대조"]
        self.assertEqual(group["제시된 번호 중 전공필수로 확인되지 않음"],["CDA0173"])
        self.assertFalse(group["제시된 번호와 전체 전공필수 집합 일치"])

    def test_minor_courses_use_the_department_legend_instead_of_the_major_category(self):
        plan=self.uni.select("컴퓨터공학 부전공 필수 표시 과목 CDA0008과 CDA0034를 모두 이수해야 하나요?")
        group=self.uni.retrieve(plan)[0]["부전공 편성표 표시 대조"]
        given={e["학수번호"]:e["부전공 필수 표시"] for e in group["질문에 지정된 과목"]}
        self.assertEqual(given,{"CDA0008":True,"CDA0034":False})
        self.assertEqual({e["학수번호"] for e in group["표시된 전체 과목"]},{"CDA0008","CDA0016","CDA0017"})
        plan=self.uni.select("법학과 부전공 필수 과목을 모두 알려줘")
        result,sources=self.uni.retrieve(plan)
        names={e["과목명"] for e in result["부전공 편성표 표시 대조"]["표시된 전체 과목"]}
        self.assertTrue({"민법총칙","헌법1","형법총론"}<=names)
        self.assertTrue(any(r["kind"]=="본문" and "부전공" in r["text"] for r in sources))

    def test_two_program_obligations_use_the_exact_course_and_its_legend(self):
        from curriculum.context_resolution import missing_scope
        for title, single, marked in (("컴퓨터그래픽스","전공선택",False),("컴퓨터구조","전공필수",True)):
            question=f"{title}가 단일전공과 부전공에서 각각 필수인가요?"
            if marked:question="컴퓨터공학과 "+question
            self.assertEqual(missing_scope(self.uni.knowledge,question,None),("",[]))
            plan=self.uni.select(question)
            packet,sources=self.uni.retrieve(plan)
            row,=packet["부전공 편성표 표시 대조"]["질문에 지정된 과목"]
            self.assertEqual(("".join(row["주전공 편성표 이수구분"].split()),row["부전공 필수 표시"]),(single,marked))
            self.assertTrue(any(r["kind"]=="본문" for r in sources))
            self.assertTrue(all(r["name"].rstrip(" ※")==title for r in sources if r["kind"]=="교과목"))

    def test_semester_in_one_strip_of_a_merged_course_is_present_in_the_offering(self):
        plan=self.uni.select("표준현장실습4는 3학년에 몇 학기에 신청할 수 있나요?")
        packet,sources=self.uni.retrieve(plan)
        cols=packet["동명과목의 요청 열 대조"]
        self.assertEqual(cols["질문한 항목"]["편성학기"]["모든 해당 편성행의 값"],"1, 2")
        self.assertTrue(any(r["page"]==380 and r.get("term")=="1,2" for r in sources))


if __name__=="__main__":
    unittest.main()

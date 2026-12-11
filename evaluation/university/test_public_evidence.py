import unittest
from types import SimpleNamespace
from unittest.mock import patch

from curriculum.citations import answer_sources
from curriculum.conversation import asks_capabilities, ungrounded_turn
from curriculum import registration


class PublicEvidence(unittest.TestCase):
    def test_numbered_exceptions_recover_the_governing_graph_paragraph(self):
        from curriculum.handbook_sections import HandbookSections
        table=SimpleNamespace(units={"p2:b4":{"text":"다음 ①과 ②는 제외한다."},
                                     "p2:b5":{"text":"① A와 B 사이의 전공"},
                                     "p2:b6":{"text":"② C와 D 사이의 전공\n• 신청 자격\n추천을 받은 자"},
                                     "p3:b4":{"text":"일반 안내"},"p3:b5":{"text":"① 같은 번호의 다른 목록"}})
        self.assertEqual(HandbookSections.include_exception_headings(table,["p2:b6","p3:b5"]),
                         ["p2:b4","p2:b6","p3:b5"])

    def test_missing_record_gate_recognizes_the_object_and_request(self):
        from evaluation.student_monitor import asks_for_missing_student_input
        self.assertTrue(asks_for_missing_student_input("판정을 위해 학과, 입학년도, 이수유형, 본인 이수내역 정보를 제공해 주세요."))
        self.assertTrue(asks_for_missing_student_input("어느 학과에 소속되어 있으신가요?"))
        self.assertTrue(asks_for_missing_student_input("졸업요건을 충족했는지 판단하려면 이수내역을 제공해 주세요."))
        self.assertFalse(asks_for_missing_student_input("학생께서 제공한 이수내역으로 졸업요건을 충족했습니다."))
        self.assertFalse(asks_for_missing_student_input("성적표 제출할 필요가 없습니다. 졸업이 가능합니다."))
        self.assertFalse(asks_for_missing_student_input("성적표에 학과가 나옵니다."))

    def test_identifier_alphabet_and_number_are_a_single_source_column(self):
        from curriculum.university_query import catalogue_columns
        self.assertEqual(catalogue_columns("영문 접두사와 일련번호", "영문접두사와일련번호", []),["code"])
        self.assertEqual(set(catalogue_columns("영문명과 알파벳·숫자 조합","영문명과알파벳숫자조합",[])),{"english","code"})

    def test_course_titles_cannot_share_the_same_characters_as_a_requested_column(self):
        from curriculum.retrieval import explicit_title_spans
        titles={"재료공학","공학영어"}
        self.assertEqual(list(explicit_title_spans("재료공학영어수업명",titles)),["재료공학"])
        self.assertEqual(list(explicit_title_spans("재료공학과공학영어비교",titles)),["재료공학","공학영어"])

    def test_an_exemption_cites_its_rule_but_an_absent_document_claim_does_not(self):
        rows=[{"id":"r","text":"제2 표시과목의 교육봉사활동은 중복 이수할 필요가 없음."}]
        self.assertEqual(answer_sources("제2 표시과목의 교육봉사활동은 중복 이수할 필요가 없습니다.",rows),rows)
        self.assertEqual(answer_sources("표시과목의 교육봉사활동에 관한 자료가 없습니다.",rows),[])

    def test_ranked_points_cite_the_matching_row_even_in_a_short_answer(self):
        from curriculum.citations import answer_sources
        rows=[{"id":"a","text":"구분=2등 | 상한점수=15점"},{"id":"b","text":"구분=3등이하 | 상한점수=10점"}]
        self.assertEqual(answer_sources("2등은 15점, 3등은 10점입니다.",rows),rows)
        self.assertFalse(answer_sources("2등은 10점, 3등은 15점입니다.",rows))

    def test_eligibility_year_and_exam_level_keep_both_direct_sources(self):
        rows=[{"id":"year","text":"외국인 유학생은 2029 입학자부터 글로벌의사소통인증 적용"},
              {"id":"level","text":"한국어능력시험(TOPIK) 5급 이상 취득"},
              {"id":"unrelated","text":"보조 자격증 목록"}]
        answer="2029학년도부터 글로벌의사소통인증이 적용되며 TOPIK 5급을 취득해야 합니다."
        self.assertEqual(answer_sources(answer,rows),rows[:2])
        self.assertNotIn(rows[1],answer_sources("2029학년도부터 글로벌의사소통인증이 적용됩니다.",rows))

    def test_course_date_uses_the_named_course_and_its_own_boundary(self):
        from curriculum.catalogue_writer import source_statement_matches
        from curriculum.handbook_sections import course_date_decisions
        names="실습A 표준실습B"
        rule="2030-1학기까지 이수한 교과목에 한하여 인증함. 2031학년도부터 표준실습B 이수 교과목에 한하여 인증함."
        check=lambda q:course_date_decisions(q,names,rule)
        ordinary,standard=check("2031년에 들은 실습A와 2031년에 들은 표준실습B는요?")
        self.assertFalse(ordinary["시기 기준 충족"])
        self.assertTrue(standard["시기 기준 충족"])
        self.assertFalse(source_statement_matches(ordinary,"실습A도 시기 기준을 충족합니다."))
        self.assertTrue(source_statement_matches(ordinary,"실습A는 인증 대상에서 제외됩니다."))
        self.assertFalse(source_statement_matches(standard,"표준실습B는 인정되지 않습니다."))
        self.assertTrue(source_statement_matches(standard,"표준실습B는 인증 대상입니다."))
        self.assertEqual(check("2030년에 들은 두 실습은요?"),[])
        self.assertTrue(check("2030년 1학기에 들은 실습은요?")[0]["시기 기준 충족"])
        self.assertFalse(check("2030-2학기에 들은 실습은요?")[0]["시기 기준 충족"])

    def test_uncertain_exam_and_attachments_require_the_missing_input(self):
        from curriculum.distilled import record_service
        self.assertIn("기준 확인",record_service("영어 시험 종류를 모르는데 제 610점이 통과인가요?")["처리"])
        self.assertIsNone(record_service("컴공 TOEIC 720점이면 대학영어 면제 점수를 충족하나요?"))
        self.assertIn("현재 대화",record_service("다른 대화방에 제출한 성적표에서 과목명 불러주세요.")["확인 범위"])
        self.assertIsNone(record_service("이전 방에서 썼던 엑셀을 지금 다시 올렸어요. 이 파일 상태 알려줘요."))
        self.assertIn("승인",record_service("편입 전에 들은 과목이 새 과 전공필수로 승인됐는지요?")["확인할 자료"])

    def test_spoken_course_fields_preserve_placement_credit_and_title(self):
        from curriculum.university_query import catalogue_columns
        for raw,expected in (
            ("보통듣는시점하고쌓이는학점",{"year","term","credits"}),
            ("한국말로뭐라고읽나요",{"name"}),
            ("시수칸에서강의로배정된시간",{"theory_hours"})):
            self.assertTrue(expected<=set(catalogue_columns(raw,raw,set())))

    def test_source_for_a_negative_eligibility_decision(self):
        from curriculum.citations import answer_sources,missing_evidence_claim
        row={"id":"exam-minimum","page":1,"text":"한국어능력시험(TOPIK) 4급 이상 취득"}
        claim="TOPIK 3급은 최소 4급에 못 미치므로 이를 근거로 기준을 채웠다고 볼 수 없습니다."
        self.assertFalse(missing_evidence_claim(claim))
        self.assertEqual(answer_sources(claim,[row]),[row])
        self.assertTrue(missing_evidence_claim("원문에 근거가 없으므로 해당 수치를 확인할 수 없습니다."))
        self.assertEqual(answer_sources("조회된 근거가 없습니다.",[row]),[])

    def test_form_entry_must_match_the_printed_title(self):
        from curriculum.list_writer import CatalogueSection
        section=CatalogueSection("ABC1234",{},names=["언어학습법"],title_entry=True)
        self.assertTrue(section.accepts("ABC1234: 언어학습법"))
        self.assertFalse(section.accepts("ABC1234: 언어학습법은 수업에서 실습 위주로 진행됩니다."))

    def test_missing_personal_course_list_is_distinct_from_public_area_options(self):
        from curriculum.audit_scope import personal_request
        self.assertTrue(personal_request("제가 무슨 수업을 추가로 수강해야 해요?"))
        self.assertFalse(personal_request("글로벌의사소통 영역에서 어떤 과목을 더 들어야 해요?"))

    def test_track_totals_and_shared_semester_counts_use_distinct_measurements(self):
        from curriculum.catalogue_writer import shared_track_columns,source_statement_matches
        def row(name,total):
            return {"학과":name,"해당 열":{"1,2학기":{"개설 과목 수":2},"합계":{"개설 과목 수":total}},
                    "합계와 대조한 각 열의 반영 횟수":1}
        semester,totals=shared_track_columns([row("경제트랙",17),row("금융트랙",19)])
        self.assertEqual(semester[1]["트랙마다 이 열의 과목 수"],"2과목")
        self.assertTrue(source_statement_matches(semester[1],"1,2학기 열의 개설 과목은 트랙당 2과목씩이며 각 합계에 한 번 반영합니다."))
        self.assertFalse(source_statement_matches(semester[1],"1,2학기 트랙의 성적 2과목을 합계에 한 번 반영합니다."))
        self.assertTrue(source_statement_matches(totals[1],"경제트랙은 17과목, 금융트랙은 19과목입니다."))
        self.assertFalse(source_statement_matches(totals[1],"경제트랙은 19과목, 금융트랙은 17과목입니다."))

    def test_total_only_rows_keep_each_track_with_its_course_count(self):
        from curriculum.catalogue_writer import shared_track_columns,source_statement_matches
        rows=[{"학과":name,"해당 열":{"합계":{"개설 과목 수":total}},"합계와 대조한 각 열의 반영 횟수":1}
              for name,total in [("가트랙",12),("나트랙",19)]]
        section,=shared_track_columns(rows)
        self.assertEqual(section[1],{"트랙별 전체 과목 수":{"가트랙":"12과목","나트랙":"19과목"}})
        self.assertTrue(source_statement_matches(section[1],"가트랙은 12개 과목, 나트랙은 19과목입니다."))
        self.assertFalse(source_statement_matches(section[1],"가트랙은 12과목입니다."))
        self.assertFalse(source_statement_matches(section[1],"가트랙은 19과목, 나트랙은 12과목입니다."))

    def test_named_zero_credit_group_and_printed_credit_values(self):
        from curriculum.list_writer import CatalogueSection
        section=CatalogueSection("전공필수",{},names=["설계","논문","상담"],zero=["논문","상담"],allowed_credits={0,3})
        self.assertTrue(section.accepts("전공필수로 설계 3학점과 논문과 상담이라는 0학점 과목을 이수한다."))
        self.assertTrue(section.accepts("전공필수 설계는 3학점, 0학점 영역에는 논문, 상담이 포함된다."))
        self.assertFalse(section.accepts("전공필수 설계는 3학점, 0학점 묶음에는 논문과 상담이 포함되지 않는다."))
        self.assertFalse(section.accepts("전공필수로 설계 6학점과 논문과 상담이라는 0학점 과목을 이수한다."))
        self.assertFalse(section.accepts("전공필수로 설계 0학점과 논문과 상담이라는 3학점 과목을 이수한다."))

    def test_a_printed_symbol_needs_the_actual_relevancy_grade_when_the_student_asks_for_both(self):
        from curriculum.catalogue_writer import source_statement_matches
        data={"전공능력별 연계성":{"연구실무":"적음"},"해당 열의 원표 기호":{"연구실무":"〇"},
              "비교에 포함된 공란":False,"등급 비교":"서로 다름"}
        self.assertTrue(source_statement_matches(data,"연구실무는 〇(적음)으로 두 항목의 등급은 다릅니다."))
        self.assertFalse(source_statement_matches(data,"연구실무의 기호는 〇로 앞선 공란과 다릅니다."))
        self.assertFalse(source_statement_matches(data,"연구실무는 〇이므로 두 등급은 다릅니다."))

    def test_shared_curriculum_credits_are_not_exam_points_or_a_single_compulsory_area(self):
        from curriculum.catalogue_writer import source_statement_matches
        data={"합산 가능한 교양 구분":["기초교양","균형교양"],"공유하는 이수학점":"8학점"}
        self.assertTrue(source_statement_matches(data,"기초교양 및 균형교양에서 공통으로 8학점을 채울 수 있습니다."))
        self.assertFalse(source_statement_matches(data,"기초교양과 균형교양 중 반드시 하나만 골라 8학점을 이수합니다."))
        self.assertFalse(source_statement_matches(data,"교양의 합계 8점은 균형교양으로 채울 수 있습니다."))

    def test_offering_credit_and_recognition_by_a_different_home_major_are_separate(self):
        from curriculum.university_query import other_major_recognition
        from curriculum.catalogue_writer import source_statement_matches
        question="타 학과에서 개설한 수업의 학점은 알겠는데 우리 학과 전필로 자동 인정되나요?"
        self.assertTrue(other_major_recognition(question))
        self.assertFalse(other_major_recognition("우리 학과에서 들을 수 있는 전필 목록이 궁금해요."))
        fields={"주전공에서의 자동 전필 인정":"개설 학과 편성표만으로 확인 불가"}
        self.assertTrue(source_statement_matches(fields,"편성학점은 2학점이며 주전공의 전공필수 인정 여부는 이 표만으로 판단하기 어렵습니다."))
        self.assertFalse(source_statement_matches(fields,"편성학점은 2학점이므로 주전공 전필로 인정됩니다."))

    def test_substitution_of_submission_method_does_not_add_an_enrollable_course(self):
        from curriculum.catalogue_writer import source_statement_matches
        evidence={"수강신청이 의무인 교과목":"졸업논문"}
        self.assertTrue(source_statement_matches(evidence,"제출 방법을 대체해도 졸업논문을 반드시 수강신청해야 합니다."))
        self.assertFalse(source_statement_matches(evidence,"졸업논문 또는 학과가 정한 대체 과목을 수강신청해야 합니다."))

    def test_duplicate_credit_review_needs_both_sheet_rows_and_an_unresolved_decision(self):
        from curriculum.catalogue_writer import source_statement_matches
        data={"중복 이수행 위치":[{"시트":"성적","행":12},{"시트":"성적","행":18}]}
        self.assertTrue(source_statement_matches(data,"성적 12행과 18행 중 어느 기록이 최종적으로 인정되는지 확인하세요."))
        self.assertFalse(source_statement_matches(data,"성적 12행과 118행 중 어느 기록이 최종 인정되는지 확인하세요."))
        self.assertFalse(source_statement_matches(data,"성적 12행과 18행 모두 인정됩니다. 최종 인정 기록을 확인하세요."))

    def test_filtered_timetable_hours_keep_the_actual_value_and_empty_result(self):
        from curriculum.catalogue_writer import source_statement_matches
        facts={"모든 비교 과목의 시수":"3시수","학생이 지정한 시수":"0시수","조건에 맞는 과목 수":0}
        self.assertTrue(source_statement_matches(facts,"두 강좌는 주당 3시간이므로 0시수 조건에 해당하는 과목이 없습니다."))
        self.assertTrue(source_statement_matches(facts,"대상이 없습니다. 두 과목 모두 3시수로 편성됩니다."))
        self.assertFalse(source_statement_matches(facts,"모두 0시수이므로 3시수인 수업은 없습니다."))
        self.assertFalse(source_statement_matches(facts,"두 강좌 모두 3시수입니다."))

    def test_compared_capacities_keep_their_grade_in_both_word_orders(self):
        from curriculum.catalogue_writer import competency_statement_matches
        source = {"자료분석능력":"높음", "의사소통능력":"적음"}
        levels = "자료분석능력은 높음, 의사소통능력은 적음입니다. "
        for sentence in ("자료분석능력의 연계성이 의사소통능력보다 높습니다.",
                         "의사소통능력보다 자료분석능력의 연계성이 높습니다."):
            self.assertTrue(competency_statement_matches(source, levels+sentence))
        self.assertFalse(competency_statement_matches(source, levels+"자료분석능력이 의사소통능력보다 낮습니다."))
        self.assertFalse(competency_statement_matches(source, "자료분석능력은 적음이고 의사소통능력은 높음입니다."))

    def test_department_counts_attach_to_their_column_even_without_ordinal_decoration(self):
        from curriculum.catalogue_writer import column_quantities_match
        source = {"② 실무 설계 역량 능력":"4과목","③ 자료 분석 역량 능력":"15학점"}
        self.assertTrue(column_quantities_match(source, "자료 분석은 15학점, 실무 설계는 4개 과목입니다."))
        self.assertTrue(column_quantities_match(source, "실무 설계와 자료 분석은 각각 4과목과 15학점입니다."))
        self.assertFalse(column_quantities_match(source, "실무 설계는 15학점이고 자료 분석은 4과목입니다."))
        self.assertFalse(column_quantities_match(source, "실무 설계는 4학점이고 자료 분석은 15과목입니다."))

    def test_course_choice_carries_the_computed_difference_in_either_number_order(self):
        from curriculum.course_planning import credit_plan
        from curriculum.catalogue_writer import source_statement_matches
        rows = [{"course_name":"교과 A","credits":1.5}, {"course_name":"교과 B","credits":3}]
        for ask in ("현재 11학점, 목표는 12.5학점일 때 딱 맞게 한 과목", "목표가 12.5학점이고 현재 11학점일 때 한 과목"):
            result = credit_plan(rows, ask, ask.replace(" ",""))
            self.assertEqual(result.facts["선택과목"], ["교과 A"])
            self.assertEqual(result.facts["목표까지 추가할 학점"], 1.5)
        data = {"목표까지 추가할 학점":"1.5학점"}
        self.assertTrue(source_statement_matches(data, "교과 A의 1.5학점을 더하면 돼요."))
        self.assertFalse(source_statement_matches(data, "1학점이 부족하므로 교과 A의 1.5학점을 선택해요."))

    def test_incomplete_student_input_does_not_identify_students_or_unseen_values(self):
        from curriculum.conversation import incomplete_submission
        from curriculum.distilled import canonical
        k=SimpleNamespace()
        cases = ["생년으로 입학연도를 추정해 개인 요건을 계산해 주세요.",
                 "학과명 대신 [학과명]만 있는데 개인 판정이 돼요?",
                 "사진에 총합만 있어 전공인지 총학점인지 안 써 있어요.",
                 "과목 코드가 절반만 보이는데 과목을 확정해도 될까요?",
                 "점수가 공란인데 A로 간주해서 취득을 확정해 주세요."]
        for question in cases:
            self.assertTrue(incomplete_submission(k,question,canonical(question)),question)
        self.assertIsNone(incomplete_submission(k,"일반 졸업요건","일반졸업요건"))

    def test_personal_decisions_and_general_rules_about_certification_are_distinct(self):
        from curriculum.distilled import record_service
        self.assertIsNotNone(record_service("동기의 졸업인증 승인일을 조회할 수 있나요?"))
        self.assertIsNotNone(record_service("졸업인증 처리가 끝났는지 제 접수 기록 없이 알 수 있어요?"))
        self.assertIsNone(record_service("동기에게 설명하려고 해요. 졸업인증 승인 절차나 일반 기준이 뭐예요?"))

    def test_obligation_can_be_stated_as_a_duty_for_each_course(self):
        from curriculum.catalogue_writer import source_statement_matches
        facts={"이수구분":"전공필수","이 과목 개별 이수 필수":True}
        self.assertTrue(source_statement_matches(facts,"두 수업은 전공필수로 각각 0학점이며 개별 이수 의무가 있습니다."))
        self.assertFalse(source_statement_matches(facts,"전공필수 0학점이며 개별 이수 의무가 없습니다."))
        self.assertFalse(source_statement_matches(facts,"전공필수가 아니지만 이수 의무가 있습니다."))

    def test_printed_people_counts_match_each_label_after_the_model_reorders_them(self):
        from curriculum.catalogue_writer import source_statement_matches, table_headcount_fields
        row={"행":["교과 교육과"],"요청한 열":{"입학정원":"31","선발인원":"3","표시과목":"국 어"}}
        _,fields,_=table_headcount_fields({"지정한 면에서 확인한 표의 행과 열":[row]})[0]
        self.assertTrue(source_statement_matches(fields,"선발인원은 세 명이고 입학정원은 31명이며 표시과목은 국어입니다."))
        self.assertTrue(source_statement_matches(fields,"입학정원과 선발인원은 각각 31명, 3명이고 표시과목은 국어입니다."))
        self.assertFalse(source_statement_matches(fields,"입학정원은 3명이고 선발인원은 31명이며 표시과목은 국어입니다."))
        self.assertFalse(source_statement_matches(fields,"입학정원은 31명이고 선발인원은 열세 명입니다."))
        self.assertFalse(source_statement_matches(fields,"국어교육은 입학정원 31명, 선발인원 3명이며 표시과목은 영어입니다."))
        self.assertTrue(source_statement_matches(fields,"입학정원 31명, 선발인원 3명이며 국어를 표시과목으로 합니다."))

    def test_known_record_scope_keeps_the_public_minimum_separate_from_personal_credits(self):
        from curriculum.writer_evidence import service_scope_fields
        from curriculum.catalogue_writer import source_statement_matches
        evidence={"서비스 범위":{"처리":"개인 판정 지원 학과","신청 학과":"철학과","개인 판정 지원":"컴퓨터공학과"},
                  "2026창원캠퍼스편람":[{"학과":"철학과","이수유형":"단일전공","졸업총학점":130}]}
        scope,published=service_scope_fields(evidence)
        self.assertTrue(source_statement_matches(scope[1],"개인 판정은 컴퓨터공학과 학생에게만 제공됩니다."))
        self.assertTrue(source_statement_matches(scope[1],"개인 성적표 판정의 지원 대상은 컴퓨터공학과입니다."))
        self.assertFalse(source_statement_matches(scope[1],"컴퓨터공학과는 지원 대상이 아니며 다른 학과만 가능합니다."))
        self.assertTrue(source_statement_matches(scope[1],"컴퓨터공학과 이외에는 개인 성적표 판정을 지원하지 않습니다."))
        self.assertNotIn("철학과",str(scope[1]))
        self.assertFalse(source_statement_matches(scope[1],"학생의 소속 학과가 무엇인지 알려 주실래요?"))
        self.assertEqual(published[1]["졸업 기준 총학점"],"130학점")
        self.assertNotIn("개인 인정학점",published[1])

    def test_missing_workbook_row_and_positive_shortfall_preserve_the_calculated_relation(self):
        from curriculum.catalogue_writer import confirmed_ledger_sections, source_statement_matches
        facts={"과목":"통계입문","파일에행없음":True,"파일에서인정학점":0,"전체내역":False}
        credit=confirmed_ledger_sections("통계입문의 인정학점은 몇 학점이에요?",facts)[0]
        self.assertEqual(credit[1]["이 파일에서 산입한 학점"],"0학점")
        self.assertEqual(credit[1]["제출 파일의 이수행"],"미기재")
        self.assertTrue(source_statement_matches({"계산된 부족학점":"3학점"},"기준에 도달하려면 3학점을 더 이수해야 합니다."))
        self.assertFalse(source_statement_matches({"계산된 부족학점":"3학점"},"3학점이 부족하지 않습니다."))

    def test_unsettled_transfer_has_separate_confirmed_credit_and_certification_results(self):
        from curriculum.catalogue_writer import confirmed_ledger_sections
        fields=["원래 과목명","학교의 공식 인정구분"]
        facts={"미확정 행을 제외하고 현재 확정된 총학점":117,
               "확인사항":[{"과목":"교류 과목","미확정근거":{"외부이수시확인항목":fields}}],
               "현재인정학점":{"전공필수 학점":18},"확인할항목":fields,
               "학점·과목 이수요건":"미충족","졸업인증":"확인 필요"}
        row,credit,decisions=confirmed_ledger_sections("교류 과목을 확인하려면 어떤 자료가 필요하고 전체 판정은요?",facts)
        self.assertEqual(row[1]["현재까지 합계에 넣지 않은 외부 과목"],"교류 과목")
        self.assertEqual(credit[1],{"미확정 행 제외 후 인정 총학점":"117학점","전공필수 학점":"18학점"})
        self.assertEqual(decisions[1]["판정 항목별 결과"],{"학점·과목 이수요건":"미충족","졸업인증":"확인 필요"})

    def test_named_liberal_area_is_a_requested_column_even_if_the_guess_is_wrong(self):
        from curriculum.university_query import requested_course_fields
        areas={"생태와환경","문학과예술"}
        observed=requested_course_fields("가문학과예술로분류되는지담당학과도궁금해요",areas)
        self.assertEqual(set(observed),{"area","related_department"})
        self.assertNotIn("area",requested_course_fields("담당학과와편성학점만",areas))

    def test_only_wrong_course_columns_are_returned_with_the_printed_values(self):
        from curriculum.catalogue_writer import corrected_course_cells
        rows={"원문행":[{"과목":"실습 교과","학점":2.5,"이론시수":1,"실기시수":3}]}
        plan=corrected_course_cells("이 수업은 2.5학점, 이론 3시수, 실기 1시수로 적었는데 잘못된 칸만 알려줘.",rows)
        self.assertEqual([(v["수정할 칸"],v["편람에서 조회한 값"]) for _,v,_ in plan],[("이론시수","1시수"),("실기시수","3시수")])
        same=corrected_course_cells("이론 1시수, 실기 3시수로 썼어. 고칠 값이 있어?",rows)
        self.assertTrue(same[0][1]["기입한 값이 모두 일치"])
        self.assertFalse(corrected_course_cells("이 수업의 학점과 시수는?",rows))

    def test_missing_amended_notice_requests_the_notice_text(self):
        from curriculum.distilled import record_service
        result=record_service("장학 공고가 수정됐다는데 정정된 부분을 못 가져왔어요. 지금 정해진 값은요?")
        self.assertIn("본문",result["확인할 자료"])
        self.assertIsNone(record_service("수강정정 기간에 바뀐 내용을 원문에 적었는데 확인해 주세요."))

    def test_conjoined_decision_labels_can_share_only_their_actual_status(self):
        from curriculum.catalogue_writer import ledger_statement_matches
        same={"판정 항목별 결과":{"학점·과목 이수요건":"확인 필요","졸업인증":"확인 필요"}}
        mixed={"판정 항목별 결과":{"학점·과목 이수요건":"미충족","졸업인증":"확인 필요"}}
        statement="학점·과목 이수요건과 졸업인증은 모두 확인이 필요합니다."
        self.assertTrue(ledger_statement_matches(same,statement))
        self.assertTrue(ledger_statement_matches(same,"졸업인증·학점 및 과목 이수요건 모두 미확정 상태입니다."))
        self.assertFalse(ledger_statement_matches(mixed,statement))
        self.assertFalse(ledger_statement_matches(same,"이수요건과 졸업인증은 둘 중 하나만 확인이 필요합니다."))
        self.assertTrue(ledger_statement_matches(mixed,"이수요건과 졸업인증은 각각 미충족, 확인 필요입니다."))
        self.assertTrue(ledger_statement_matches(mixed,"졸업인증은 확인이 필요하고 이수요건은 미충족입니다."))
        self.assertFalse(ledger_statement_matches(same,"이수요건 또는 졸업인증 중 한 가지만 확인이 필요합니다."))

    def test_file_sum_remains_known_when_certification_is_pending(self):
        from curriculum.audit_evidence import requested_ledger_summary
        ledger={"coursework_status":"확인 필요","graduation_certification":{"status":"확인 필요"},
                "rules":[{"key":"total","earned":12}],"record_complete":False}
        facts,_,_=requested_ledger_summary("인정되는 전체 학점, 이수요건 판정, 졸업인증을 따로 부탁해요.",ledger)
        self.assertEqual(facts["파일에서 질문한 판정 항목"],
                         {"파일에서 확인된 총 인정학점":12,"전체 내역 제출":False,"학점·과목 이수요건":"확인 필요","졸업인증":"확인 필요"})

    def test_language_completion_threshold_comes_from_the_retrieved_provision(self):
        from curriculum.handbook_provisions import HandbookProvisions, policy_subject
        row={"kind":"본문","chapter":"졸업","text":"외국어 이수 기준: 단일 외국어 교육과정 70시간 이상 이수","id":"p:b"}
        rules=HandbookProvisions({"p:b":row})
        question="외국어 교육과정 이수 시간은 두 언어를 합산해도 돼요?"
        plan=rules.plan(policy_subject(question),question,[])
        packet,used=rules.packet(plan,[row])
        self.assertEqual(used,[row])
        self.assertEqual(packet["질문의 대상과 일치한 편람 조항"]["편람에서 확인한 조항"],["단일 외국어 교육과정 70시간 이상 이수"])
        self.assertEqual(registration.registration_field("수강정정 마지막 날이 금요일인가요?"),"학기별 신청 일정")

    def test_private_tuition_records_do_not_inherit_a_major_requirement_citation(self):
        from curriculum.distilled import record_service
        for question in ("이번 수업료 고지서에 청구된 차액을 계산해 주세요.",
                         "제가 이체한 등록금이 수납 처리됐는지 확인되나요?"):
            self.assertIn("개인별",record_service(question)["처리"])
        self.assertIsNone(record_service("교환학생에게 적용되는 등록금 납부 규정이 있나요?"))
        self.assertIsNone(record_service("수업료 고지서의 발급 절차가 편람에 있나요?"))

    def test_each_eligibility_note_binds_only_its_printed_titles(self):
        from curriculum.offering_scope import registration_notes
        body="안내=∙ ‘상담’은 전학년-1,2학기 신청 가능 ∙ ‘실습1,3’, ‘연구실습1,3’은 2,3,4학년-계절학기 신청 가능"
        notes=registration_notes(body+" | 다른 열="+body)
        self.assertEqual(set(notes),{"상담","실습1","실습3","연구실습1","연구실습3"})
        self.assertEqual(len(notes["상담"]),1)
        self.assertNotIn("계절",notes["상담"][0])
        self.assertIn("계절학기",notes["실습3"][0])

    def test_hours_do_not_require_a_practicum_duration(self):
        from curriculum.university_query import UniversityKnowledge
        row={"id":"a", "kind":"교과목", "code":"ABC1234", "department":"학과", "chapter":"전공 교육과정",
             "practical_hours":0, "credits":2, "practical_weeks":None}
        graph=SimpleNamespace(retrieve=lambda plan:({},[row]), units={"a":row}, by_code={row["code"]:["a"]},session_labels={})
        plan={"op":"courses", "fields":["practical_hours","practical_weeks","credits"], "ids":["a"]}
        packet,_,check=UniversityKnowledge.retrieve_checked(graph,plan,"이 과목의 실기 시수와 학점은?")
        self.assertIsNone(check)
        packet,_,check=UniversityKnowledge.retrieve_checked(graph,plan,"몇 학점이고 실습기간은 몇 주예요?")
        self.assertEqual(check["missing_after"],["practical_weeks"])

    def test_another_courses_populated_column_does_not_cover_a_missing_value(self):
        from curriculum.university_query import UniversityKnowledge
        base={"kind":"교과목","department":"가학과","chapter":"전공 교육과정","credits":2}
        a={**base,"id":"a","code":"AAAA0001","practical_hours":0}
        b={**base,"id":"b","code":"BBBB0002","practical_hours":None}
        b2={**b,"id":"b2","practical_hours":2}
        units={v["id"]:v for v in (a,b,b2)}
        graph=SimpleNamespace(retrieve=lambda plan:({},[units[k] for k in plan["ids"]]),
                              units=units,by_code={a["code"]:["a"],b["code"]:["b","b2"]},session_labels={})
        plan={"op":"courses","ids":["a","b"],"fields":["practical_hours"]}
        _,rows,check=UniversityKnowledge.retrieve_checked(graph,plan,"각 과목의 실기 시수는?")
        self.assertEqual(check["missing_after"],[])
        self.assertIn(b2,rows)

    def test_hypothetical_column_is_distinct_from_a_personal_verdict(self):
        from curriculum.context_resolution import illustrative_shortfall
        from curriculum.audit_scope import personal_request
        q="교양 합계가 12.5학점인 복수전공 학생의 부족 학점은?"
        self.assertEqual(illustrative_shortfall(q),("복수전공","general",12.5))
        self.assertFalse(personal_request(q))
        self.assertEqual(illustrative_shortfall("단일전공 학생인데 전공필수로 6학점을 채웠어요. 부족분은 얼마예요?"),("단일전공","major_required",6))
        self.assertIsNone(illustrative_shortfall("제가 올린 성적표로 복수전공 학생의 부족 학점을 판정해줘"))

    def test_current_teacher_is_not_the_scheduled_semester(self):
        from curriculum.university_query import UniversityKnowledge
        graph=SimpleNamespace(named_courses=lambda _:["예시과목"],knowledge=None,liberal_areas=set(),
                              course_evidence=lambda *_:["row"])
        with patch("curriculum.university_query.departments",return_value=[]):
            only=UniversityKnowledge.current_offering(graph,"예시과목의 이번 학기 담당 교수는?")
            both=UniversityKnowledge.current_offering(graph,"예시과목의 편성 학기와 이번 학기 담당 교수는?")
        self.assertEqual(only["fields"],[])
        self.assertEqual(both["fields"],["term"])
        self.assertEqual(both["ids"],["row"])

    def test_closure_and_practice_hours_use_their_own_sources(self):
        from curriculum.university_query import UniversityKnowledge
        graph=SimpleNamespace(named_courses=lambda _q:[],knowledge=None,liberal_areas=set(),course_evidence=lambda *_:["course"])
        with patch("curriculum.university_query.departments",return_value=[]):
            mixed=UniversityKnowledge.current_offering(graph,"합창7(종합설계)(MUA0739)에서 실기가 몇 시수인지요. 이 수업이 이번 주 폐강 확정인지도 봐 주세요.")
            current=UniversityKnowledge.current_offering(graph,"폐강 문자를 지웠어요. 바로 오늘 폐강이 결정된 분반 목록을 보내 주세요.")
            refund=UniversityKnowledge.current_offering(graph,"계절학기에 돈을 냈는데 폐강되면 환불이 며칠 걸려요?")
        self.assertEqual((mixed["current"],mixed["fields"],mixed["ids"]),(["폐강 확정 여부"],["practical_hours"],["course"]))
        self.assertEqual((current["current"],current["ids"]),(["폐강 확정 여부"],[]))
        self.assertIsNone(refund)

    def test_distinct_course_terms_retain_the_actual_offering_groups(self):
        from curriculum.offering_scope import scope_columns,student_scope_values
        rows=[{"id":code,"department":dept,"term":term} for code,dept,term in
              (("CDA0157","컴퓨터공학과","2"),("ICA0040","정보통신공학과","1"),
               ("AMA0010","수학과","1"))]
        scope=scope_columns(rows,{"편성학기":"term"},["term"],{})
        detail=student_scope_values(scope)["편성학기"]["기재값별 해당 개설 구분"]
        self.assertEqual(detail,{"2학기":["컴퓨터공학과"],"1학기":["정보통신공학과","수학과"]})

    def test_anonymous_course_term_comparison_cites_one_actual_row_per_claim(self):
        from curriculum.citations import catalogue_claim_sources
        rows=[{"id":code,"citation_values":[("term",term)],"citation_scope":[school,code]}
              for code,term,school in (("a","2학기","컴퓨터공학과"),("b","1학기","정보통신공학과"),
                                       ("c","1학기","수학과"))]
        answer="이산수학은 1학기와 2학기에 개설됩니다. 어느 학과의 수업인가요?"
        self.assertEqual([r["id"] for r in catalogue_claim_sources(answer,rows)],["a","b"])
        self.assertEqual([r["id"] for r in catalogue_claim_sources("수학과 수업은 1학기입니다.",rows)],["c"])
        self.assertEqual(catalogue_claim_sources("어느 학과인지 알려주세요.",rows),[])

    def test_english_citations_distinguish_printed_spacing(self):
        from curriculum.citations import catalogue_claim_sources
        rows=[{"id":value,"citation_values":[("english",value)],"citation_scope":[]}
              for value in ("Co-op4","Co-op 4","Industrial Internship 4")]
        selected=catalogue_claim_sources("영문명은 Co-op4와 Co-op 4로 다르게 적혔습니다.",rows)
        self.assertEqual([r["id"] for r in selected],["Co-op4","Co-op 4"])

    def test_projected_exam_gap_is_a_separate_quantity(self):
        from curriculum.catalogue_writer import projected_score_fields,source_statement_matches
        facts={"예상점수":490,"기준점수":494,"부족점수":4,"시험":"구 TEPS"}
        _,data,anchors=projected_score_fields("목표를 달성한 뒤 면제선까지 남는 점수는요?",facts)[0]
        self.assertFalse(source_statement_matches(data,"예상 490점, 면제선은 494점입니다."))
        self.assertTrue(source_statement_matches(data,"예상 490점으로 면제 기준 494점까지 4점이 남습니다."))
        self.assertIn("4점",anchors)

    def test_only_the_relevant_property_is_evidence(self):
        unit = {"kind":"본문", "department":"", "text":"원격수업은 정규학기에 9학점까지 수강신청 할 수 있다."}
        calendar = {**unit, "text":"수강신청 기간은 3월 2일부터 3월 5일까지이다."}
        graph = SimpleNamespace(units={"rule":unit, "date":calendar}, registration_ids=["rule","date"])
        self.assertEqual(registration.plan(graph,"수강 신청 기간은?","학기별 신청 일정",[])["ids"],["date"])
        self.assertEqual(registration.plan(graph,"원격수업 수강신청 몇 학점?","질문한 수강 규정",[])["ids"],["rule"])
        self.assertEqual(registration.lookup("기간", [{"q":"수강신청"}]),("수강신청 기간","학기별 신청 일정"))
        self.assertIsNone(registration.lookup("기간", [{"q":"다른 과목의 학점"}]))
        self.assertIsNone(registration.lookup("과목의 수강신청용 번호", []))

    def test_chitchat_and_service_scope_do_not_reuse_earlier_evidence(self):
        for text in ("뭐 할 수 있니", "너가 할 수 잇는거 아무거나 알려줘"):
            self.assertTrue(asks_capabilities(text))
        self.assertIsNotNone(ungrounded_turn(None,"ㅅㅂ",[{"q":"과목","evidence":["course"]}]))
        self.assertIsNone(ungrounded_turn(None,"ㄱㅅ",[]))
        self.assertIsNone(ungrounded_turn(None,"과목이름 알려줘",[{"q":"CDA0027 학점은?"}]))
        self.assertIsNone(ungrounded_turn(None,"열린사고와표현의 계열통합글쓰기(외국인)는 누구를 대상으로 하나요?",[]))

    def test_cite_positive_claims_only_and_preserve_multiple_pages(self):
        rows=[{"id":"a","text":"알고리즘 CDA0027 전공필수 3학점","page":262},
              {"id":"b","text":"대학생활의설계 GEA8001 1학점","page":34},
              {"id":"c","text":"교양 학점 기준","page":33}]
        self.assertEqual(answer_sources("포인터 관련 내용은 이 자료에 없습니다.",rows),[])
        self.assertEqual(answer_sources("무엇을 도와드릴까요?",rows),[])
        self.assertEqual(answer_sources("확인되지 않았습니다. 알고리즘(CDA0027)은 3학점입니다.",rows),rows[:1])
        self.assertEqual(answer_sources("알고리즘(CDA0027)은 3학점입니다. 대학생활의설계(GEA8001)는 1학점입니다.",rows),rows[:2])

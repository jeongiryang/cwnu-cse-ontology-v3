import unittest
from types import SimpleNamespace
from unittest.mock import patch

from curriculum.citations import answer_sources
from curriculum.conversation import asks_capabilities, ungrounded_turn
from curriculum import registration


class PublicEvidence(unittest.TestCase):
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
        graph=SimpleNamespace(named_courses=lambda _:["예시과목"],knowledge=None,
                              course_evidence=lambda *_:["row"])
        with patch("curriculum.university_query.departments",return_value=[]):
            only=UniversityKnowledge.current_offering(graph,"예시과목의 이번 학기 담당 교수는?")
            both=UniversityKnowledge.current_offering(graph,"예시과목의 편성 학기와 이번 학기 담당 교수는?")
        self.assertEqual(only["fields"],[])
        self.assertEqual(both["fields"],["term"])
        self.assertEqual(both["ids"],["row"])

    def test_closure_and_practice_hours_use_their_own_sources(self):
        from curriculum.university_query import UniversityKnowledge
        graph=SimpleNamespace(named_courses=lambda _q:[],knowledge=None,course_evidence=lambda *_:["course"])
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

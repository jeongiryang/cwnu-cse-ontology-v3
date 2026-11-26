import unittest
from types import SimpleNamespace

from curriculum.citations import answer_sources
from curriculum.conversation import asks_capabilities, ungrounded_turn
from curriculum import registration


class PublicEvidence(unittest.TestCase):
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

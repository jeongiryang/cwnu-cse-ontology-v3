import gzip
import json
import unittest

from curriculum.department_rules import BUNDLE, DepartmentRules, READ_RULES, packet
from curriculum.catalogue_writer import exam_grade_fields, exam_score_fields


class Result(list):
    def single(self):
        return self[0]


class SourceSession:
    def __init__(self):
        with gzip.open(BUNDLE, "rt", encoding="utf8") as stream:
            self.rows = json.load(stream)["rules"]

    def run(self, query, **params):
        if "HAS_DEPARTMENT_RULES" in query:
            return Result([{"count": len(self.rows)}])
        if query == READ_RULES:
            return [r for r in self.rows if r["id"] in params["ids"]]
        return self.rows


class DepartmentRuleLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session = SourceSession()
        scopes = [{"kind": "학과", "title": "불어불문학과", "college": "인문대학"}]
        cls.rules = DepartmentRules(cls.session, scopes)

    def lookup(self, question, subjects=(), page=None):
        plan = self.rules.plan(question, subjects, page)
        answer, evidence = packet(self.session, plan, self.rules.revision)
        return answer["원본 표에서 학과별로 조회한 규정"], evidence

    def test_two_departments_that_share_one_original_evidence_row(self):
        rows, evidence = self.lookup("사회학과와 사회복지학과 실용인증 지정자격증을 비교할래요")
        indexed = {r["적용학과"][0]: r["학과(전공) 지정 자격증"] for r in rows}
        self.assertIn("사회조사분석사", indexed["사회학과"])
        self.assertIn("요양보호사", indexed["사회복지학과"])
        self.assertNotIn("요양보호사", indexed["사회학과"])
        self.assertEqual(len({r["id"] for r in evidence}), 2)

    def test_language_thesis_rule_and_stated_score(self):
        rows, _ = self.lookup("일문과 논문 대체로 JPT 690점을 내면 얼마 부족해요?")
        compare = rows[0]["제시 점수와 논문 대체 기준 비교"]["JPT"]
        self.assertEqual(compare, {"제시 점수": 690, "최소 점수": 800, "부족 점수": 110})
        submitted, alternative = exam_score_fields("JPT 기준과 표에 함께 실린 JLPT 급수 대안은?", rows)
        self.assertIn("110점", submitted[2])
        self.assertCountEqual(alternative[2], ["JLPT","1급","330점","N1","150점"])
        rows, _ = self.lookup("독문과와 불문과의 논문 대체 시험 단계는?")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all("B1" in r["졸업 논문 대체 요건"] for r in rows))

    def test_blank_rule_and_qualifying_college_scope(self):
        rows, _ = self.lookup("AI전기공학과 학과지정자격증은?")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["빈 열"], "학과(전공) 지정 자격증")
        rows, _ = self.lookup("불어불문학과의 실용인증 지정자격증은?", ["불어불문학과"])
        self.assertEqual(rows[0]["학과(전공) 지정 자격증"], "해당사항 없음")
        self.assertEqual(rows[0]["단과대학"], "인문대학")
        self.assertIsNone(self.rules.plan("불문과 졸업논문 대체요건", [], page=570))

    def test_compare_official_exam_names_and_qualifications(self):
        question = "국문과 논문 대체 한자능력시험과 한국어능력시험(Tokl)의 등급이 같나요?"
        rows, _ = self.lookup(question)
        section, = exam_grade_fields(question, rows)
        self.assertEqual(section[1]["질문한 시험"], [
            {"원표 시험명":"한자능력시험","원표 약칭":None,"인정 조건":"국가공인","최소 등급":"3급"},
            {"원표 시험명":"국어능력인증시험","원표 약칭":"Tokl","인정 조건":"","최소 등급":"3급"}])
        self.assertFalse(exam_grade_fields("국문과 졸업 논문 대체 가능한 것 전부", rows))

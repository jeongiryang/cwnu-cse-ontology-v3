import gzip
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from curriculum.audit_context import select_audit
from curriculum.audit_evidence import audit_packet, compound_ledger_fields
from curriculum.personal_courses import bind_ledger_courses, personal_course_answer
from curriculum.transcript import audit, decision_facts


class AuditDecisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "data/curriculum.json.gz", "rt", encoding="utf-8") as stream:
            nodes = json.load(stream)["nodes"]
        cls.knowledge = SimpleNamespace(
            courses=[n["properties"] for n in nodes if "CourseOffering" in n["labels"]],
            rules=[n["properties"] for n in nodes if n["properties"].get("answer_eligible") and "CourseOffering" not in n["labels"]],
        )
        cls.directory = root / "evaluation/transcripts"

    def test_cse_workbooks_and_final_followup(self):
        cases = json.loads((self.directory / "cases.json").read_bytes())
        for case in cases:
            with self.subTest(case=case["id"]):
                form = {k: {"true": True, "false": False}.get(v, v) for k, v in case["form"].items()}
                form["year"] = int(form["year"])
                result = audit(self.knowledge, (self.directory / case["file"]).read_bytes(), **form)
                self.assertEqual(result["coursework_status"], case["expected"])
                self.assertEqual(result["graduation_certification"]["status"], "확인 필요")
                question = "제 성적표로 최종 졸업과 졸업인증까지 확정인가요?"
                claims, _, _ = select_audit(question, result)
                packet, _ = audit_packet(self.knowledge, claims, result, question)
                self.assertEqual(packet["학점·과목 이수요건"], case["expected"])
                self.assertEqual(packet["졸업인증"], "확인 필요")

    def test_previous_ticket_without_separate_verdicts(self):
        legacy = {"status": "충족", "recognized": [], "excluded": [], "rules": [], "issues": []}
        self.assertEqual(decision_facts(legacy)["졸업인증"], "확인 필요")

    def test_named_courses_in_the_uploaded_list_keep_their_own_awarded_category_and_credit(self):
        names=["컴퓨터네트워크","취업과진로"]
        offerings=[c for c in self.knowledge.courses if c["course_name"] in names]
        recognized=[{"name":c["course_name"],"code":c["course_code"],"category":c["category"],"credits":c["credits"]}
                    for c in offerings]
        ledger={"recognized":recognized,"issues":[],"excluded":[],"rules":[{"key":"total","earned":5}]}
        question="보낸 이수 과목목록에서 컴퓨터네트워크와 취업과진로는 각각 교양 쪽인가요, 전공 쪽인가요? 인정 구분과 두 과목 학점을 알려주세요."
        facts,pages,_=personal_course_answer(self.knowledge,question,ledger)
        self.assertEqual(facts["과목별인정"]["컴퓨터네트워크"]["파일의 인정 구분"],"전공선택")
        self.assertEqual(facts["과목별인정"]["취업과진로"]["파일의 인정 구분"],"확대교양")
        self.assertEqual(facts["인정학점합계"],5)
        self.assertEqual(set(pages),{c["excerpt_page"] for c in offerings})

    def test_current_sentence_antecedent_and_shared_fields(self):
        question=("모바일프로그래밍와 빅데이터를 봐 주세요. 데이타통신의 예전 행만 재수강삭제라고 돼요. "
                  "그 과목 최종 인정학점과 이번 파일 총합을 알려주세요. 빅데이터와 데이타통신의 이수구분도 각각 적어야 해요.")
        bound=bind_ledger_courses(self.knowledge,question)
        self.assertIn("데이타통신 최종 인정학점",bound)
        ambiguous="빅데이터와 데이타통신을 봤어요. 그 과목의 학점은요?"
        self.assertEqual(bind_ledger_courses(self.knowledge,ambiguous),ambiguous)
        ledger={"rules":[{"key":"total","earned":9}],"recognized":[{"name":"데이타통신","code":"","credits":3}],
                "issues":[],"excluded":[]}
        facts,_=compound_ledger_fields(self.knowledge,bound,ledger)
        self.assertEqual(facts["파일 전체 졸업 인정 총학점"]["earned"],9)
        rows=facts["질문한 과목별 값"]
        self.assertEqual(rows["빅데이터"]["편성표 이수구분"],"전공선택")
        self.assertEqual(rows["데이타통신"]["편성표 이수구분"],"전공필수")
        self.assertEqual(rows["데이타통신"]["제출 파일 인정학점"],3)

    def test_two_named_rows_are_a_subtotal_even_when_the_next_sentence_requests_the_full_total(self):
        ledger={"rules":[{"key":"total","earned":9}],"recognized":[{"name":"초급한국어","code":"","credits":1},
                {"name":"우리시대의윤리","code":"","credits":2}],"issues":[],"excluded":[]}
        for first in ("우리시대의윤리하고 초급한국어의 합계만 적었어요.","우리시대의윤리와 초급한국어를 적었어요."):
            facts,rows=compound_ledger_fields(self.knowledge,first+" 이 둘의 학점 합계랑 파일 전체 총학점을 구분해 주세요.",ledger)
            sums=facts["지정한 과목만의 인정학점 소계"]
            self.assertEqual([s["합계"] for s in sums],[3])
            self.assertEqual(facts["파일 전체 졸업 인정 총학점"]["earned"],9)
            self.assertEqual({r["course_name"] for r in rows},{"초급한국어","우리시대의윤리"})

    def test_coordinated_titles_preserve_a_decimal_or_a_separate_short_title(self):
        ledger={"rules":[{"key":"total","earned":6}],"recognized":[],"issues":[],"excluded":[]}
        for titles in (("디지털4.0시대의글로벌사이버이슈","논리설계"),("표준현장실습1","현장실습1")):
            q=f"제 표를 봐 주세요. {titles[0]}와 {titles[1]}의 이수구분도 각각 알려 주세요."
            facts,_=compound_ledger_fields(self.knowledge,q,ledger)
            self.assertEqual(set(facts["질문한 과목별 값"]),set(titles))


if __name__ == "__main__":
    unittest.main()

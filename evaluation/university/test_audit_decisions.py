import gzip
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from curriculum.audit_context import select_audit
from curriculum.audit_evidence import audit_packet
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


if __name__ == "__main__":
    unittest.main()

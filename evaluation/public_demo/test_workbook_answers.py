import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation.public_demo.workbook_answers import digest, verify


class WorkbookAnswerChecks(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.build="a"*40
        self.archive=self.root/"staged"
        self.archive.mkdir()
        self.smoke=self.root/"observed.json"
        rows=[dict(id=name,question=name,fixture=name,fixture_sha256=name,expected="교양표에 일치",
                   coursework_status="충족",certification="확인 필요",answer="조회한 값입니다.") for name in ("자료1","자료2")]
        self.control=self.root/("workbooks-"+self.build)/"stream-smoke.json"
        self.grades=self.root/("버전검증-"+self.build[:8])/"추가52턴-문항별질문답변과원인.json"
        for f in (self.control,self.grades):f.parent.mkdir()
        self.checks={"build":self.build,"checks":rows}
        self.control.write_text(json.dumps(self.checks),encoding="utf8")
        self.grades.write_text(json.dumps([{"분류":"성적표 업로드 후 한국어 2답변","문항":r["id"],"판정":"완전정답","응답해시":digest(r["answer"].encode())} for r in rows]),encoding="utf8")
        (self.root/("clinical-qualification-"+self.build+".json")).write_text(json.dumps({"passed":True,"build":self.build,
            "evidence":{f.relative_to(self.root).as_posix():digest(f.read_bytes()) for f in [self.control,self.grades]}}),encoding="utf8")
        self.capture()

    def capture(self):
        self.smoke.write_text(json.dumps(self.checks),encoding="utf8")
        (self.archive/"responses.jsonl").write_text("\n".join(json.dumps({**r,"key":r["id"],"done":True}) for r in self.checks["checks"]),encoding="utf8")

    def test_identical_capture_reuses_bound_reading(self):
        with patch("subprocess.run") as model:
            verify(self.root,self.build,self.smoke,self.archive)
        model.assert_not_called()
        self.assertEqual(len(json.loads((self.archive/"judgments.json").read_bytes())),2)

    def test_new_wording_requires_a_semantic_reading(self):
        self.checks["checks"][0]["answer"]="다른 질의 결과"
        self.capture()
        with patch("subprocess.run") as model,patch("evaluation.grounded_writer.adjudicate.grade_records",return_value={"자료1":{"grade":"F"}}):
            with self.assertRaisesRegex(ValueError,"disagrees"):
                verify(self.root,self.build,self.smoke,self.archive)
        self.assertEqual(model.call_count,2)
        self.assertTrue((self.archive/"judgments.json").exists())

    def test_mismatched_file_blocks_reuse(self):
        self.checks["checks"][0]["fixture_sha256"]="other"
        self.capture()
        with self.assertRaisesRegex(ValueError,"Different student"):
            verify(self.root,self.build,self.smoke,self.archive)

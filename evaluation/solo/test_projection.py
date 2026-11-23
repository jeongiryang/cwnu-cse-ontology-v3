import copy
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
import gzip

from curriculum.personal_courses import personal_course_answer
from curriculum.table_lookup import check_identifier
from curriculum.distilled import canonical
from curriculum.transcript import audit


class ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(__file__).resolve().parents[2]
        with gzip.open(root/"data/curriculum.json.gz","rt",encoding="utf8") as stream:
            nodes=[n["properties"] for n in json.load(stream)["nodes"]]
        cls.k=SimpleNamespace(courses=[r for r in nodes if r.get("kind")=="CourseOffering"],rules=[r for r in nodes if "kind" in r])
        cls.sheets=root/"evaluation/benchmark630/sheets"
        cls.cases={c["id"]:c for c in json.loads((cls.sheets/"cases.json").read_bytes())}

    def ledger(self, ident):
        case=self.cases[ident];args=dict(case["form"])
        args["year"]=int(args["year"])
        for k in ("complete","english_exempt","international"):args[k]=args[k]=="true"
        return audit(self.k,(self.sheets/case["file"]).read_bytes(),**args)

    def test_hypothetical_zero_credit_required_course_and_immutable_original(self):
        actual=self.ledger("XLS-02");original=copy.deepcopy(actual)
        question="내 파일에서 졸업논문을 이수한다고 가정하면 총학점과 졸업 판정이 어떻게 돼?"
        projected=personal_course_answer(self.k,question,actual)[0]
        self.assertIn("가정 후 총 130학점·충족",projected)
        self.assertEqual(original,actual)

    def test_excluded_retake_and_ambiguous_repeat(self):
        question="제 파일에서 알고리즘을 새로 이수한다고 가정하면?"
        self.assertIn("가정 후 총 130학점·충족",personal_course_answer(self.k,question,self.ledger("XLS-06"))[0])
        self.assertIn("확인",personal_course_answer(self.k,question,self.ledger("XLS-10"))[0])

    def test_nonmatching_code_does_not_merge_courses(self):
        question="운영체제가 CDA0027이라고 적었는데 번호가 맞아?"
        reply=check_identifier(self.k,question,canonical(question))
        self.assertIn("운영체제의 학수번호는 CDA0017",reply.body)
        self.assertIn("알고리즘의 학수번호는 CDA0027",reply.body)

    def test_partial_inventory_has_no_proof_of_absence(self):
        question="제 파일에서 빅데이터가 이수한 걸로 인정됐나요?"
        body=personal_course_answer(self.k,question,self.ledger("XLS-07"))[0]
        self.assertIn("일부 이수목록",body)

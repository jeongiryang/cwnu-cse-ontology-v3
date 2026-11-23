import gzip
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from curriculum.short_lookup import short_lookup
from curriculum.table_lookup import scoped_lookup


class ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).resolve().parents[2]/"data/curriculum.json.gz"
        with gzip.open(source,"rt",encoding="utf8") as f:
            nodes = [n["properties"] for n in json.load(f)["nodes"]]
        cls.graph = SimpleNamespace(rules=[r for r in nodes if "kind" in r],
                                    courses=[r for r in nodes if r.get("kind")=="CourseOffering"])

    def test_different_periods_are_not_collapsed_to_the_first(self):
        question = "02~10과 11~20의 전필 학점은 각각 몇 점이에요?"
        self.assertIsNone(short_lookup(self.graph,question))

    def test_graduation_date_must_match_the_clause(self):
        self.assertIsNone(short_lookup(self.graph,"02~07 교육과정인데 2011년 2월 이후 졸업이면 적용 연도는요?"))

    def test_audience_lookup_must_answer_the_requested_column(self):
        self.assertIsNone(short_lookup(self.graph,"이공계 AI 입문 과목의 학수번호와 이론 시수는?"))

    def test_informal_definition_retrieves_the_graph_definition(self):
        for question,text in [("연구능력을 표에 뭐라고 적었어?","최신 컴퓨터 내용을 학습 및 연구능력"),
                              ("팀워크 능력을 자료에서 어떻게 풀어 설명했나요?","다양한 구성원의 능력")]:
            hit = scoped_lookup(self.graph,question)
            self.assertIsNotNone(hit)
            self.assertTrue(any(text in row["text"] for row in hit.rows))
            self.assertTrue(all(r["kind"]=="MajorAbilityDefinition" for r in hit.rows))

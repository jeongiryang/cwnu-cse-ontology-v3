import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation.router_study.compare import verify_model_routes
from evaluation.router_study.round2_results import exact_p, golden_columns
from evaluation.router_study.round2_review import actual_pages, evidence_locks


class ComparisonIntegrity(unittest.TestCase):
    def test_old_or_silently_rejected_adapter_cannot_start_a_study(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            training=root/"training.json"
            training.write_text(json.dumps([{"target":"practice","question":"실기 시간은?"}]),encoding="utf8")
            cfg={"adapter_sha256":"expected","base_revision":"rev"}
            for result in ({"arm":"distilled","active_adapter":"old","revision":"rev"},
                           {"arm":"distilled","fallback":"ValueError","label":"other"}):
                row={"error":None,"trace":{"field_planner":result}}
                with self.subTest(result=result), patch("evaluation.router_study.compare.capture",return_value=(row,None)):
                    with self.assertRaisesRegex(ValueError,"release adapter"):
                        verify_model_routes({"distilled":object()},training,[],cfg,root)
            self.assertFalse((root/"preflight.json").exists())

    def test_source_pages_and_field_numbers_are_checked_separately(self):
        self.assertEqual(actual_pages({"sources":{"document":"excerpt","pages":[2,1]}},{1:33,2:34}),[33,34])
        case={"source":{"theory_hours":2,"practical_hours":0},"source_id":"x","expect":{"pages":[73]}}
        self.assertEqual(golden_columns(case,"이론 2시간, 실기 0시간입니다."),[])
        self.assertTrue(golden_columns(case,"이론 0시간, 실기 2시간입니다."))
        self.assertEqual(evidence_locks(case,{},["x"],[73]),[])
        self.assertEqual(len(evidence_locks(case,{},["other"],[50])),2)

    def test_pairs_count_only_discordant_questions(self):
        self.assertEqual(exact_p(0,0),1)
        self.assertEqual(exact_p(5,0),.0625)
        self.assertEqual(exact_p(1,3),exact_p(3,1))


if __name__=="__main__":
    unittest.main()

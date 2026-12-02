import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from time import perf_counter
from curriculum.field_adviser import advise


class FieldAdviserTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_exclusion_selects_the_requested_contact_hour_for_all_arms(self):
        u=SimpleNamespace(units={"r":{"name":"실습개론","code":"ABC1234","theory_hours":0,"practical_hours":2}})
        for mode in ("none","basic","distilled"):
            m=SimpleNamespace(field_mode=mode,predict_fields=AsyncMock())
            for text,old,expected in [
                ("실습개론에서 실기 제외하고 설명 듣는 시간?","practical_hours","theory_hours"),
                ("실습개론에서 학점 말고 설명식 강의 분량은?","credits","theory_hours"),
                ("실습개론에서 이론은 빼고 실습시간은?","theory_hours","practical_hours"),
                ("실습개론 이론 쪽은 지우고 실기 칸만 알려줘.","theory_hours","practical_hours")]:
                plan={"op":"courses","ids":["r"],"fields":[old]}
                result=await advise(u,m,text,plan,[],{}, {},perf_counter)
                self.assertEqual(result["fields"],[expected])
            m.predict_fields.assert_not_awaited()

    async def test_hint_is_limited_to_a_unique_graph_course_and_preserves_known_fields(self):
        u=SimpleNamespace(units={"row":{"code":"EDU0123","credits":3.0,"english":"Example"}},
                          course_evidence=lambda q,s:["row"])
        models=SimpleNamespace(field_mode="distilled",predict_fields=AsyncMock(return_value={"label":"english","confidence":.94}))
        trace={}
        original={"op":"courses","fields":["credits"],"ids":["row"],"subjects":["학과"]}
        result=await advise(u,models,"이 과목의 영어명도 알려줘",original,["학과"],trace,{},perf_counter)
        self.assertEqual(result["fields"],["credits","english"])
        self.assertEqual(original["fields"],["credits"])
        self.assertEqual(trace["field_planner"]["entity"],"EDU0123")
        models.field_mode="none"
        self.assertIs(await advise(u,models,"영어명은?",original,[],{}, {},perf_counter),original)
        self.assertEqual(models.predict_fields.await_count,1)

    async def test_unknown_or_low_confidence_keeps_existing_query(self):
        u=SimpleNamespace(units={"x":{"code":"X001","credits":3}},course_evidence=lambda q,s:["x"])
        models=SimpleNamespace(field_mode="basic",predict_fields=AsyncMock(return_value={"label":"credits","confidence":.35}))
        original={"op":"search","ids":[]}
        trace={}
        self.assertIs(await advise(u,models,"단위 좀",original,[],trace,{},perf_counter),original)
        self.assertFalse(trace["field_planner"]["applied"])

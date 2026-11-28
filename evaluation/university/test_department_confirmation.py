import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock

from curriculum.chat_rooms import ChatRooms, RoomProblem
from curriculum.department_names import DepartmentNames, registered_aliases


def directory():
    titles=("건축학부 건축공학전공(4년제)","건축학부 건축학전공(5년제)","컴퓨터공학과","경영학과")
    return DepartmentNames([{"id":str(i),"title":title,"aliases":registered_aliases(title),"start":i,"kind":"학과"}
                            for i,title in enumerate(titles,1)])


class CandidateTests(IsolatedAsyncioTestCase):
    async def test_graph_alias_is_direct_and_a_shared_alias_keeps_both_ids(self):
        names=directory()
        model=SimpleNamespace(generate=AsyncMock())
        self.assertEqual((await names.resolve("26학번 졸업요건 알려줘 컴공과",model))["selected"],"3")
        result=await names.resolve("26학번 건축학부 단일전공 졸업요건",model)
        self.assertIsNone(result["selected"])
        self.assertEqual(result["ids"],["1","2"])
        model.generate.assert_not_awaited()
        original="26학번 건축학부 단일전공 졸업총학점 몇 학점인가요?"
        self.assertEqual(names.bind(original,"2"),original.replace("건축학부","건축학부 건축학전공(5년제)"))

    async def test_fuzzy_choice_needs_name_evidence_and_an_allowlisted_id(self):
        names=directory()
        model=SimpleNamespace(generate=AsyncMock(return_value=json.dumps({"id":"3"})))
        q="컴퓨타공학과 26학번 졸업요건"
        r=await names.resolve(q,model)
        self.assertTrue(r["strong_name_match"])
        self.assertEqual(r["selected"],"3")
        model.generate.return_value=json.dumps({"id":"4"})
        self.assertIsNone((await names.resolve(q,model))["selected"])
        model.generate.return_value=json.dumps({"id":"1"})
        r=await names.resolve("건촉학부 졸업요건",model)
        self.assertEqual(r["ids"],["1","2"])
        self.assertIsNone(r["selected"])
        r=await names.resolve("컴곰 26학번 졸업요건",model)
        self.assertIn("3",r["ids"])
        self.assertIsNone(r["selected"])
        model.generate.side_effect=TimeoutError()
        self.assertIsNone((await names.resolve(q,model))["selected"])
        count=model.generate.await_count
        self.assertEqual((await names.resolve("달나라마법학과 졸업요건",model))["ids"],[])
        self.assertEqual(model.generate.await_count,count)

    def test_duplicate_official_titles_are_distinguishable_and_cannot_share_credit_rows(self):
        from curriculum.graduation_overview import overview_plan, read_overview
        scopes=[{"id":key,"title":"예시학과","college":college,"kind":"학과","start":page,"end":page+2,"aliases":[]}
                for key,college,page in [("first","가대학",10),("second","나대학",20)]]
        names=DepartmentNames(scopes)
        self.assertEqual(names.choice("예시학과 (나대학)",["first","second"]),("selected","second"))
        units={k:{"id":k,"department":"예시학과","page":page,"kind":"학점구조","track":"단일전공"}
               for k,page in (("old-row",10),("chosen-row",20))}
        uni=SimpleNamespace(scopes=scopes,session_profiles={},session_labels={},by_dept={"예시학과":list(units)},
                            units=units,graduation_rules=[])
        plan=overview_plan(uni,"예시학과 26학번 졸업요건",["예시학과"],("단일전공",),scope_id="second")
        self.assertEqual(plan["scope_ids"],["second"])
        class Graph:
            def run(self,statement,**parameters):
                if "scope_ids" in parameters:
                    return []
                self.ids=parameters["ids"]
                return [{"r":units[k]} for k in self.ids]
        graph=Graph()
        _,rows=read_overview(uni,graph,plan,lambda r:{"졸업총학점":123,"전공합계":56,"교양합계":30},"FETCH")
        self.assertEqual(graph.ids,["chosen-row"])
        self.assertEqual([r["page"] for r in rows],[20])

    def test_selection_is_a_whole_reply_and_the_choice_belongs_to_the_offered_set(self):
        names=directory()
        self.assertEqual(names.choice("2번이요",["1","2"]),("selected","2"))
        self.assertEqual(names.choice("두 번째요",["1","2"]),("selected","2"))
        self.assertEqual(names.choice("건축공학전공이요",["1","2"]),("selected","1"))
        self.assertEqual(names.choice("경영과?",[]),("selected","4"))
        self.assertEqual(names.choice("저는 경영과요",[]),("selected","4"))
        self.assertEqual(names.choice("2번 건축학전공",["1","2"]),("selected","2"))
        self.assertEqual(names.choice("2번 건축공학전공",["1","2"]),("invalid",None))
        self.assertEqual(names.choice("5년제요",["1","2"]),("selected","2"))
        self.assertEqual(names.choice("경영학과졸업요건알려줘",["1","2"]),("new",None))
        self.assertEqual(names.choice("경영학과",["1","2"]),("invalid",None))
        self.assertEqual(names.choice("0번",["1","2"]),("invalid",None))
        self.assertEqual(names.choice("경영학과 복수전공 졸업요건은?",["1","2"]),("new",None))


class PendingTests(TestCase):
    def test_only_one_room_and_one_successful_selection_can_consume_the_pending_question(self):
        with TemporaryDirectory() as path:
            rooms=ChatRooms(path)
            opened=rooms.begin_department(None)
            pending={"question":"26학번 단일전공 기준","ids":["1","2"]}
            rooms.finish_department(opened,pending)
            rooms.close()
            rooms=ChatRooms(path)
            try:
                unrelated=rooms.begin_department(None)
                self.assertIsNone(unrelated.pending)
                rooms.finish_department(unrelated)
                selection=rooms.begin_department(opened.room)
                self.assertEqual(selection.pending,pending)
                with self.assertRaises(RoomProblem):rooms.begin_department(opened.room)
                rooms.finish_department(selection,pending)
                retry=rooms.begin_department(opened.room)
                self.assertEqual(retry.pending,pending)
                rooms.finish_department(retry)
                self.assertIsNone(rooms.begin_department(opened.room).pending)
                self.assertEqual(rooms.db.execute("SELECT count(*) FROM rooms").fetchone()[0],0)
            finally:rooms.close()

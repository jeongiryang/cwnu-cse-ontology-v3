"""Regression coverage for context limits, follow-up grounding and conversation isolation."""
from contextlib import closing
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from curriculum.chat_rooms import ChatRooms, MAX_BYTES, MAX_TURNS, MODEL_HISTORY_BYTES, RoomProblem, encoded, model_history
from curriculum.context_resolution import resolve


class RoomTests(unittest.TestCase):
    def setUp(self):
        self.rooms=ChatRooms()
        self.addCleanup(self.rooms.close)

    def test_completed_pairs_only_and_room_isolation(self):
        a=self.rooms.begin(None,"첫 질문")
        with self.assertRaises(RoomProblem) as e:self.rooms.begin(a.room,"겹친 요청")
        self.assertEqual(e.exception.detail["code"],"turn_busy")
        self.rooms.release(a)
        again=self.rooms.begin(a.room,"첫 질문")
        self.assertEqual(again.turns,[])
        self.rooms.finish(again,"첫 질문","모델의 실제 답",{"conversation":{"lookup":"표의 원래 과목"}})
        b=self.rooms.begin(None,"새 대화")
        self.assertEqual(b.turns,[])
        old=self.rooms.begin(a.room,"방금 답")
        self.assertEqual(old.turns[0]["a"],"모델의 실제 답")
        self.assertEqual(old.turns[0]["resolved"],"표의 원래 과목")

    def test_limits_at_exact_boundary_and_preserve_last_reply(self):
        room=None
        for n in range(1,MAX_TURNS+1):
            t=self.rooms.begin(room,"질문");room=t.room
            status=self.rooms.finish(t,"질문",f"완료한 답변 {n}",{})
            self.assertEqual(status["can_continue"],n<MAX_TURNS)
            self.assertLessEqual(len(t.turns),4)
        with self.assertRaises(RoomProblem) as e:self.rooms.begin(room,"보낼 다음 질문")
        self.assertEqual(e.exception.detail["code"],"room_limit")
        ticket=self.rooms.begin(None,"질문")
        self.rooms.finish(ticket,"질문","가"*(MAX_BYTES//3+1),{})
        with self.assertRaises(RoomProblem):self.rooms.begin(ticket.room,"다음 질문")
        self.assertEqual(self.rooms.begin(None,"보낼 다음 질문").count,0)

    def test_model_budget_and_file_binding(self):
        a=self.rooms.begin(None,"제 파일에서",audit_id="synthetic-A")
        room=a.room
        self.rooms.finish(a,"제 파일에서","자료가 확인됩니다.",{})
        with self.assertRaises(RoomProblem) as e:self.rooms.begin(room,"그 항목",audit_id="synthetic-B")
        self.assertEqual(e.exception.detail["code"],"attachment_changed")
        for n in range(4):
            t=self.rooms.begin(room,"한글"*110,"synthetic-A")
            self.rooms.finish(t,"한글"*110,"이수 판정 "*115,{"conversation":{"lookup":"다음 과목 "*65}})
        t=self.rooms.begin(room,"그 과목",audit_id="synthetic-A")
        packet=model_history(t.turns)
        self.assertLessEqual(len(encoded(packet)),MODEL_HISTORY_BYTES)
        self.assertGreater(len(packet),0)
        self.assertEqual(packet[-1]["n"],5)

    def test_expired_and_recent_records_survive_service_reopen(self):
        with TemporaryDirectory() as d:
            rooms=ChatRooms(d);t=rooms.begin(None,"참조")
            rooms.finish(t,"참조","학점",{});rooms.close()
            with closing(ChatRooms(d)) as rooms:
                r=rooms.begin(t.room,"다음");self.assertEqual(r.turns[-1]["a"],"학점");rooms.release(r)
                rooms.db.execute("UPDATE rooms SET expires=0");rooms.db.commit();rooms.prune()
                with self.assertRaises(RoomProblem) as e:rooms.begin(t.room,"다음")
                self.assertEqual(e.exception.detail["code"],"room_expired")


class ContextTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scopes=[{"title":name,"kind":"학과"} for name in ("간호학과","컴퓨터공학과","국어국문학과")]
        by_dept={s["title"]:[s["title"]] for s in scopes}
        uni=SimpleNamespace(scopes=scopes,scopes_in=lambda text:[s for s in scopes if s["title"] in text],
                            by_dept=by_dept,units={d:{"kind":"학점구조","track":"단일전공","total":140 if d=="간호학과" else 130} for d in by_dept})
        self.knowledge=SimpleNamespace(university=uni)
        self.model=SimpleNamespace(generate=AsyncMock())

    async def test_singular_request_after_a_pair_asks_which_course(self):
        q="운영체제와 자료구조 각각 학수번호가 뭐야?"
        self.knowledge.university.named_courses=lambda text:["운영체제","자료구조"] if text==q else []
        prior=[{"n":1,"q":q,"a":"운영체제와 자료구조의 학수번호는 각각 CDA0017, CDA0008입니다.","resolved":q}]
        result=await resolve(self.knowledge,self.model,"그거 하나만 다시",prior)
        self.assertEqual((result["action"],result["missing"]),("clarify","교과목"))
        self.assertCountEqual(result["candidates"],["운영체제","자료구조"])
        self.model.generate.assert_not_awaited()

    async def test_ask_for_only_missing_scope_then_resume(self):
        q="26학번인데 졸업 총학점은 몇 학점이에요?"
        plan=await resolve(self.knowledge,self.model,q,[])
        self.assertEqual(plan["missing"],"학과·전공")
        turns=[{"n":1,"q":q,"a":"어느 학과 기준인가요?","resolved":q,"pending":plan["missing"]}]
        again=await resolve(self.knowledge,self.model,"간호학과 단일전공입니다.",turns)
        self.assertEqual(again["action"],"lookup")
        self.assertIn("졸업 총학점",again["lookup"]);self.assertIn("간호학과",again["lookup"])
        self.model.generate.assert_not_awaited()

    async def test_previous_answer_is_available_for_reference_but_not_a_fact_source(self):
        turns=[{"n":1,"q":"학과의 두 요건을 비교해줘","a":"전공필수와 졸업 잔여를 비교했습니다.","resolved":"컴퓨터공학과 단일전공의 두 요건"}]
        self.model.generate.return_value=json.dumps({"action":"lookup","turns":[1],"query":"컴퓨터공학과 단일전공 졸업 잔여학점 요건","missing":""})
        plan=await resolve(self.knowledge,self.model,"방금 두 번째라고 한 항목은요?",turns)
        self.assertEqual(plan["action"],"lookup"); self.assertEqual(plan["turns"],[1])
        message=json.loads(self.model.generate.await_args.args[1][1]["content"])
        self.assertEqual(message["최근문답"][0]["답변"],turns[0]["a"])
        self.assertNotIn("비교했습니다",plan["lookup"])

    async def test_graph_backed_followup_requires_one_writer_only(self):
        turns=[{"n":1,"q":"간호학과 확인","resolved":"간호학과 졸업 기준","a":"간호학과 기준입니다.",
                "evidence":["학점구조 행"],"pages":[215],"subjects":["간호학과"]}]
        plan=await resolve(self.knowledge,self.model,"그 수치의 원본 PDF 면은요?",turns)
        self.assertEqual(plan["action"],"grounded")
        self.model.generate.assert_not_awaited()

    async def test_course_reference_does_not_need_an_explicit_keyword(self):
        turns=[{"n":1,"q":"이 수업의 영문명","resolved":"간호학과 NSA0072 영문명",
                "a":"편람 표기를 안내했습니다.","evidence":["row"],"subjects":["간호학과"]}]
        for q in ("이게 전필이에요, 전선이에요?","뒤쪽 거였어요. 이번엔 코드만 부탁해요.",
                  "그 두 개는 같은 학기에 같이 편성돼 있어요?","학점까지 붙여서 한 줄로 적어주세요."):
            with self.subTest(q=q):
                plan=await resolve(self.knowledge,self.model,q,turns)
                self.assertEqual(plan["action"],"grounded")
        self.model.generate.assert_not_awaited()

    async def test_target_clause_and_new_room_missing_comparison(self):
        q="저는 컴공이고 다른 학과를 조사 중이에요. 26학번 간호학과 단일전공의 졸업 총학점은요?"
        p=await resolve(self.knowledge,self.model,q,[])
        self.assertEqual(p["action"],"new");self.assertNotIn("컴공",p["lookup"])
        p=await resolve(self.knowledge,self.model,"가장 적었던 과목 이름만 다시요.",[])
        self.assertEqual((p["action"],p["missing"]),("clarify","비교 대상"))
        self.model.generate.assert_not_awaited()

    async def test_an_aged_out_first_turn_is_not_inferred_from_another_course(self):
        turns=[{"n":n,"q":"과목","resolved":"간호학과","a":"학과 조회","subjects":["간호학과"]} for n in range(3,7)]
        p=await resolve(self.knowledge,self.model,"맨 처음 질문에 나온 그 과목의 번호는요?",turns)
        self.assertEqual(p["action"],"clarify")
        self.assertIn("참조 범위",p["missing"])
        self.model.generate.assert_not_awaited()

    def test_nested_headers_preserve_underlying_scope(self):
        from curriculum.university_query import track_values
        row={"values":json.dumps([["전공 / 심화전공 / 계","114"],["졸업 학점","140 140"]])}
        self.assertEqual(track_values(row),{"전공합계":114,"졸업총학점":140})
        named={"values":json.dumps([["전공 / 주트랙 / 계","63"],["전공 / 융합전공","33"]])}
        self.assertNotIn("전공합계",track_values(named))
        self.assertEqual(track_values(named)["원표의전공별소계"],{"전공 / 주트랙 / 계":"63"})

    async def test_changed_or_invented_entity_is_rejected(self):
        turns=[{"n":1,"q":"간호학과","resolved":"간호학과 졸업 기준","a":"간호학과 기준입니다."}]
        self.model.generate.return_value=json.dumps({"action":"lookup","turns":[1],"query":"간호학과 ABC9999 학점","missing":""})
        p=await resolve(self.knowledge,self.model,"그 과목은요?",turns)
        self.assertEqual(p["action"],"clarify")
        self.model.generate.reset_mock()
        p=await resolve(self.knowledge,self.model,"별개 질문이에요. 국어국문학과 졸업 총학점이 얼마죠?",turns)
        self.assertEqual(p["action"],"new");self.assertTrue(p["reset"]);self.model.generate.assert_not_awaited()



class RoomApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_independent_api_ignores_both_history_inputs_and_only_uses_named_file(self):
        import httpx
        from unittest.mock import patch
        from curriculum import web
        seen = []
        async def answer(knowledge,models,question,audit,previous,request_trace,room_history):
            seen.append((question,audit,previous,room_history))
            yield "delta", {"text":"확인"}
            yield "done", {"timings":{},"trace":{}}
        state = SimpleNamespace(history_enabled=False, knowledge=object(), models=object(),audits={"chosen":{"status":"충족"}})
        with patch.object(web.app,"state",state), patch.object(web,"answer",answer):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app),base_url="http://test") as client:
                for ticket in ("chosen",None):
                    result=await client.post("/api/chat",json={"question":"현재 질문","conversation_id":"repeated-room-identifier",
                                             "previous_question":"이전 과목명","audit_id":ticket})
                    self.assertEqual(result.status_code,200)
                    self.assertIn('independent',result.text)
        self.assertEqual(seen,[("현재 질문",{"status":"충족"},"",[]),("현재 질문",None,"",[])])


    async def test_stream_commits_only_finished_answers_and_honors_resets(self):
        import httpx
        from unittest.mock import patch
        from curriculum import web
        seen=[]
        async def answer(knowledge,models,question,audit,previous,request_trace,*,room_history):
            seen.append((question,previous,[row["q"] for row in (room_history or [])]))
            yield "delta",{"text":f"답변 {question}"}
            end={"timings":{},"trace":request_trace}
            if question=="부분 응답":
                yield "error",{**end,"type":"SyntheticDisconnect","stage":"한국어 답변"}
            else:yield "done",end
        def frames(response):
            return [(block.splitlines()[0][7:],json.loads(block.splitlines()[1][6:]))
                    for block in response.text.split("\n\n") if block.strip()]
        with closing(ChatRooms()) as rooms, patch.object(web,"answer",answer), patch.object(web.app.state,"history_enabled",True,create=True):
            web.app.state.rooms=rooms;web.app.state.models=object();web.app.state.knowledge=object()
            web.app.state.build="unit"
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app),base_url="http://test") as client:
                first=frames(await client.post("/api/chat",json={"question":"과목명","conversation_id":None}))
                room=dict(first)["conversation"]["id"]
                self.assertEqual(dict(first)["done"]["conversation"]["turns"],1)
                partial=frames(await client.post("/api/chat",json={"question":"부분 응답","conversation_id":room}))
                self.assertIn("error",dict(partial))
                follow=frames(await client.post("/api/chat",json={"question":"그 과목은요?","conversation_id":room}))
                self.assertEqual(dict(follow)["done"]["conversation"]["turns"],2)
                self.assertEqual(seen[-1],("그 과목은요?","",["과목명"]))
                other=frames(await client.post("/api/chat",json={"question":"새 질문","conversation_id":None,"previous_question":"다른 방 내용"}))
                self.assertNotEqual(dict(other)["conversation"]["id"],room)
                self.assertEqual(seen[-1],("새 질문","",[]))
                for _ in range(MAX_TURNS-2):
                    rsp=await client.post("/api/chat",json={"question":"추가 질문","conversation_id":room})
                    self.assertEqual(rsp.status_code,200)
                self.assertFalse(dict(frames(rsp))["done"]["conversation"]["can_continue"])
                before=len(seen)
                over=await client.post("/api/chat",json={"question":"다음에 보낼 내용","conversation_id":room})
                self.assertEqual(over.status_code,409);self.assertEqual(over.json()["detail"]["code"],"room_limit")
                self.assertEqual(len(seen),before)


if __name__=="__main__":unittest.main()

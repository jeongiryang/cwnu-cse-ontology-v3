"""The response deadline includes waiting for a model and continues after the first token."""
import asyncio
import unittest
from types import SimpleNamespace

from curriculum.deadlines import bounded_stream
from curriculum.model_queue import ModelSlots
from curriculum.models import IncompleteModelStream, Models
from curriculum.pasted_input import pasted_request


class DeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_interrupted_model_stream_never_repeats_or_splices_the_visible_prefix(self):
        class Reconnect(Models):
            def __init__(self,second):
                self.calls=0
                self.second=second

            async def _stream_once(self,*args):
                self.calls+=1
                if self.calls==1:
                    yield "편성"
                    yield " 학점"
                    raise IncompleteModelStream("EOF")
                for part in self.second:yield part

        model=Reconnect(["편","성 학","점은 3학점입니다."])
        self.assertEqual("".join([p async for p in model.stream([])]),"편성 학점은 3학점입니다.")
        self.assertEqual(model.calls,2)
        model=Reconnect(["전공필수입니다."])
        visible=[]
        with self.assertRaises(IncompleteModelStream):
            async for part in model.stream([]):visible.append(part)
        self.assertEqual("".join(visible),"편성 학점")

    async def test_first_body_deadline_closes_generator(self):
        closed=asyncio.Event()
        async def waiting():
            try:
                yield "status",{"stage":"Cypher"}
                while True:
                    await asyncio.sleep(.01)
                    yield "status",{"stage":"Cypher"}
            finally:closed.set()
        events=[v async for v in bounded_stream(waiting(),first_s=.06,total_s=.3)]
        self.assertEqual(events[-1][1]["code"],"first_body_deadline")
        self.assertEqual(events[-1][1]["stage"],"Cypher")
        self.assertFalse(events[-1][1]["partial"])
        self.assertTrue(closed.is_set())

    async def test_absolute_deadline_despite_regular_tokens(self):
        async def steady():
            while True:
                await asyncio.sleep(.009)
                yield "delta",{"text":"학점 "}
        events=[v async for v in bounded_stream(steady(),first_s=.12,total_s=.15)]
        self.assertGreater(sum(e=="delta" for e,_ in events),1)
        self.assertEqual(events[-1][1]["code"],"total_deadline")
        self.assertTrue(events[-1][1]["partial"])

    async def test_wait_and_disconnect_release_slot(self):
        model=SimpleNamespace(url="local",protocol="ollama",model="demo")
        slots=ModelSlots(SimpleNamespace(roles={"answer":model}),"demo",capacity=1)
        async def stream():
            async with slots.slot("answer"):
                yield "delta",{"text":"전공"}
                await asyncio.Event().wait()
        async with slots.slot("answer"):
            events=[e async for e in bounded_stream(stream(),first_s=.04,total_s=.1)]
            self.assertEqual(events[-1][1]["code"],"first_body_deadline")
        gen=bounded_stream(stream(),first_s=.05,total_s=.2)
        self.assertEqual((await anext(gen))[0],"delta")
        await gen.aclose()
        self.assertFalse(slots.semaphores["local"].locked())

    async def test_normal_completion_and_earlier_start(self):
        async def quick():
            yield "sources",{"pages":[1]}
            yield "delta",{"text":"34학점"}
            yield "done",{"timings":{},"trace":{}}
        self.assertEqual([k async for k,_ in bounded_stream(quick())],["sources","delta","done"])
        start=asyncio.get_running_loop().time()-.5
        events=[v async for v in bounded_stream(quick(),started=start,first_s=.1,total_s=.3)]
        self.assertEqual([k for k,_ in events],["error"])

    def test_paste_retains_independent_academic_question(self):
        block="def total(values):\n    return sum(values)"
        self.assertIsNotNone(pasted_request(block)[0])
        self.assertEqual(pasted_request(block+"\n졸업 학점은 몇 학점인가요?"),(None,"졸업 학점은 몇 학점인가요?"))
        ordinary="컴퓨터공학과에서 C언어 과목은 몇 학점인가요?"
        self.assertEqual(pasted_request(ordinary),(None,ordinary))

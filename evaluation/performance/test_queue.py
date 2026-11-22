import asyncio
import unittest

from curriculum.model_queue import ModelSlots, observed_answer
from curriculum.models import Endpoint


class Double:
    roles = dict.fromkeys(("intent","cypher","answer"),Endpoint("local","model","ollama"))


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_waiter_does_not_take_the_next_slot(self):
        gate = ModelSlots(Double(),"model",capacity=1)
        entered = asyncio.Event()

        async def contender():
            entered.set()
            async with gate.slot("cypher"):
                self.fail("The occupied slot was acquired")

        async with gate.slot("answer"):
            task = asyncio.create_task(contender())
            await entered.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        async with asyncio.timeout(1):
            async with gate.slot("intent"):
                pass

    async def test_per_request_waits_and_direct_answer(self):
        gate = ModelSlots(Double(),"model",capacity=1)
        started = asyncio.Event()

        async def stream(needs_model):
            if needs_model:
                started.set()
                async with gate.slot("answer"):
                    pass
            yield "done", {"trace":{}, "timings":{}}

        async def run(needs_model):
            async for _,payload in observed_answer(stream,needs_model):
                return payload

        async with gate.slot("intent"):
            waiter = asyncio.create_task(run(True))
            await started.wait()
            fast = await run(False)
            self.assertEqual(fast["trace"]["model_slots"],[])
            self.assertEqual(fast["timings"]["model_queue_ms"],0)
            self.assertFalse(waiter.done())
        result = await waiter
        self.assertGreater(result["timings"]["model_queue_ms"],0)
        self.assertEqual([r["role"] for r in result["trace"]["model_slots"]],["answer"])

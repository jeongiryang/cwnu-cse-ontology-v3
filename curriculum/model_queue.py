"""Measure the time requests actually spend waiting for a shared 27B inference slot."""
import asyncio
from contextlib import aclosing, asynccontextmanager
from .deadlines import bounded_stream
from contextvars import ContextVar
from .query_trace import queries
import os
from time import perf_counter_ns

_current_waits = ContextVar("model_slot_waits", default=None)


async def observed_answer(answer, *args, stream_start=None, **options):
    waits = []
    executed = []
    if stream_start is None:
        stream=answer(*args,**options)
    else:
        trace={}
        stream=bounded_stream(answer(*args,request_trace=trace,**options),started=stream_start,trace=trace)
    async with aclosing(stream) as events:
        while True:
            token = _current_waits.set(waits)
            query_token = queries.set(executed)
            try:
                event, payload = await anext(events)
            except StopAsyncIteration:
                break
            finally:
                _current_waits.reset(token)
                queries.reset(query_token)
            if event in ("done", "error"):
                payload["timings"]["model_queue_ms"] = round(sum(row["wait_ms"] for row in waits), 3)
                payload["trace"]["model_slots"] = waits
                payload["trace"]["executed_cypher"] = executed
            yield event, payload


class ModelSlots:
    def __init__(self, models, limited_model, capacity=None):
        self.transport = models
        self.limited_model = limited_model
        slots = int(os.getenv("V3_27B_SLOTS", "1")) if capacity is None else capacity
        if slots < 1:
            raise ValueError("27B inference capacity must be positive")
        self.semaphores = {endpoint.url: asyncio.Semaphore(slots) for endpoint in models.roles.values()
                           if endpoint.protocol=="ollama" and endpoint.model==limited_model}

    def __getattr__(self, attr):
        return getattr(self.transport, attr)

    @asynccontextmanager
    async def slot(self, role):
        endpoint = self.transport.roles[role]
        gate = self.semaphores.get(endpoint.url) if endpoint.model==self.limited_model else None
        if gate is None:
            yield
            return
        queued = gate.locked()
        start = perf_counter_ns()
        waits = _current_waits.get()
        try:
            await gate.acquire()
        except asyncio.CancelledError:
            if waits is not None and queued:
                waits.append({"role":role,"wait_ms":round((perf_counter_ns()-start)/1_000_000,3),"outcome":"cancelled_while_waiting"})
            raise
        try:
            wait_ms = (perf_counter_ns()-start)/1_000_000 if queued else 0.0
            if waits is not None:
                waits.append({"role":role,"wait_ms":round(wait_ms,3)})
            yield
        finally:
            gate.release()

    async def generate(self, role, messages, **options):
        async with self.slot(role):
            return await self.transport.generate(role,messages,**options)

    async def stream(self, messages, **options):
        async with self.slot(options.get("role","answer")):
            async with aclosing(self.transport.stream(messages,**options)) as chunks:
                async for chunk in chunks:
                    yield chunk

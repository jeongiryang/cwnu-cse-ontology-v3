"""Wall-clock budgets shared by lookup, model queueing and streamed response delivery."""
import asyncio
from contextlib import aclosing

FIRST_BODY_SECONDS=20
TOTAL_SECONDS=35
INTENT_SECONDS=6
CYPHER_SECONDS=5


async def bounded_stream(source,*,started=None,trace=None,first_s=FIRST_BODY_SECONDS,total_s=TOTAL_SECONDS):
    loop=asyncio.get_running_loop()
    start=loop.time() if started is None else started
    trace={} if trace is None else trace
    first=None
    stage="의도"
    async with aclosing(source) as events:
        while True:
            limit=start+(min(first_s,total_s) if first is None else total_s)
            scope=asyncio.timeout_at(limit)
            try:
                async with scope:
                    if loop.time()>=limit:raise TimeoutError
                    event,data=await anext(events)
            except StopAsyncIteration:
                return
            except TimeoutError:
                if not scope.expired() and loop.time()<limit:raise
                elapsed=round((loop.time()-start)*1000,1)
                which="first_body_deadline" if first is None else "total_deadline"
                detail=(f"{first_s:g}초 안에 답변을 시작하지 못해 요청을 종료했습니다." if first is None else
                        f"{total_s:g}초가 지나 답변을 중단했습니다.")
                trace.update(deadline_stage=stage,first_limit_s=first_s,total_limit_s=total_s)
                yield "error",{"type":"DeadlineExceeded","code":which,"stage":stage,"detail":detail,
                               "partial":first is not None,"retryable":True,
                               "timings":{"first_body_ms":first,"total_ms":elapsed},
                               "trace":trace}
                return
            if event=="status":stage=data.get("stage",stage)
            if event in ("sources","rows"):stage="한국어 답변"
            if event=="delta" and data.get("text","").strip() and first is None:
                first=round((loop.time()-start)*1000,1);stage="한국어 답변"
            yield event,data
            if event in ("done","error"):return

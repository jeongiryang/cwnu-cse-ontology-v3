"""Run the frozen V3 app against the original Ollama resident runner options."""
from contextlib import asynccontextmanager
import os

from curriculum import web
from curriculum.model_queue import ModelSlots
from curriculum.models import Endpoint,Models,RC12_TAG

class RC12Transport(Models):
    def __init__(self):
        original=Endpoint(os.environ.get("V3_OLLAMA","http://127.0.0.1:17988"),RC12_TAG,"ollama")
        roles=dict.fromkeys(("intent","cypher","answer"),original)
        writer_url=os.environ.get("V3_RC12_4B_WRITER_URL")
        if writer_url:
            roles["answer"]=Endpoint(writer_url,"Qwen/Qwen3.5-4B","vllm",thinking_switch=True)
        lookup_url=os.environ.get("V3_LOOKUP_WRITER_URL")
        if lookup_url:roles["lookup_answer"]=Endpoint(lookup_url,"Qwen/Qwen3.5-4B","vllm",thinking_switch=True)
        super().__init__(roles)

    def payload(self,role,messages,budget,stream,schema):
        url,body=super().payload(role,messages,budget,stream,schema)
        # Exact native settings from the archived RC12 llm_agent.py and its resident supervisor.
        if self.roles[role].protocol=="ollama":
            body["options"].update(num_thread=2,num_batch=128)
        return url,body

@asynccontextmanager
async def with_original_transport(app):
    async with web.lifespan(app):
        original=app.state.models
        app.state.models=ModelSlots(RC12Transport(),RC12_TAG)
        try:yield
        finally:
            await app.state.models.close()
            app.state.models=original

app=web.app
app.router.lifespan_context=with_original_transport

"""Local Ollama and vLLM transports, including incremental response delivery."""
from __future__ import annotations
from contextlib import aclosing
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
from time import monotonic

from .field_labels import FIELDS, PROMPT_SHA

import httpx

RC12_TAG = "qwen3.8:27b-q4_K_M"


class IncompleteModelStream(RuntimeError):
    """The model finished its HTTP body without the protocol's completion event."""


@dataclass(frozen=True)
class Endpoint:
    url: str
    model: str
    protocol: str
    thinking_switch: bool = False


def role_config():
    filename=os.environ.get("V3_MODELS")
    if filename:
        raw=json.loads(Path(filename).read_text(encoding="utf-8-sig"))
        return {k:Endpoint(**raw[k]) for k in ("intent","cypher","answer")}
    control=Endpoint(os.environ.get("V3_OLLAMA","http://127.0.0.1:17988"),RC12_TAG,"ollama")
    return dict.fromkeys(("intent","cypher","answer"),control)


class Models:
    def __init__(self, roles=None):
        self.roles = roles or role_config()
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(75,connect=6),trust_env=False)
        self.student_url=os.environ.get("V3_DISTILLED_PLANNER","http://127.0.0.1:19804").rstrip("/")
        config_path=Path(__file__).resolve().parents[1]/"data/field-planner-release.json"
        config=json.loads(config_path.read_bytes())
        self.field_mode=os.environ.get("V3_FIELD_MODEL",config["mode"])
        if self.field_mode not in ("basic","distilled","none","legacy"):
            raise ValueError("Unsupported course-field model")
        self.field_url=os.getenv("V3_FIELD_MODEL_URL","http://127.0.0.1:20441").rstrip("/")
        self.field_adapter=config["adapter_sha256"]
        self.field_revision=config["base_revision"]
        if self.field_mode!="legacy":
            self.student_url=""  # The previous auxiliary model is independent of the three study arms.
        self.student_retry_at=0.0
        spec=Path(__file__).resolve().parents[1]/"lab/distilled/artifact/training.json"
        self.student_spec=json.loads(spec.read_text(encoding="utf8")) if spec.is_file() else {}

    async def predict_fields(self, question):
        mode=self.field_mode
        try:
            response=await self.http.post(self.field_url+"/plan/"+mode,json={"question":question},
                                          timeout=httpx.Timeout(2.5,connect=.4))
            response.raise_for_status()
            row=response.json()
            expected=self.field_adapter if mode=="distilled" else None
            if (row.get("arm")!=mode or row.get("prompt")!=PROMPT_SHA or row.get("active_adapter")!=expected
                    or row.get("revision")!=self.field_revision
                    or row.get("label") not in FIELDS or not isinstance(row.get("confidence"),(float,int))
                    or not 0<=row["confidence"]<=1 or row.get("fields")!=list(FIELDS[row["label"]])):
                raise ValueError("Field-model reply did not match the release contract")
            return {key:row[key] for key in ("arm","label","confidence","fields","revision","active_adapter")}
        except (httpx.HTTPError,ValueError,KeyError) as exc:
            return {"arm":mode,"label":"other","confidence":0,"fallback":type(exc).__name__}

    async def plan(self, question):
        if not self.student_url or monotonic()<self.student_retry_at:
            return {}
        try:
            reply=await self.http.post(self.student_url+"/plan",json={"question":question},
                                       timeout=httpx.Timeout(2.5,connect=.35))
            reply.raise_for_status()
            plan=reply.json()
            if (plan.get("adapter")!=self.student_spec.get("adapter_sha256") or not self.student_spec
                or not isinstance(plan.get("fields"),dict) or not isinstance(plan.get("confidence"),(int,float))):
                raise ValueError("Unexpected student response")
            return plan
        except (httpx.HTTPError,ValueError):
            self.student_retry_at=monotonic()+10
            return {}

    async def close(self):
        await self.http.aclose()

    def payload(self, role, messages, budget, stream, schema):
        endpoint=self.roles[role]
        if endpoint.protocol=="ollama":
            body={"model":endpoint.model,"messages":messages,"stream":stream,"think":False,"keep_alive":-1,
                  "options":{"num_ctx":65536,"num_predict":budget,"temperature":0.3 if role in ("answer","lookup_answer") else 0.0}}
            if schema: body["format"]=schema
            return endpoint.url.rstrip("/")+"/api/chat",body
        if endpoint.protocol!="vllm":
            raise ValueError("Unknown serving protocol")
        body={"model":endpoint.model,"messages":messages,"stream":stream,"max_tokens":budget,
              "temperature":0.3 if role in ("answer","lookup_answer") else 0.0}
        if schema: body["response_format"]={"type":"json_schema","json_schema":{"name":"intent","schema":schema}}
        if endpoint.thinking_switch: body["chat_template_kwargs"]={"enable_thinking":False}
        return endpoint.url.rstrip("/")+"/v1/chat/completions",body

    async def generate(self,role,messages,*,budget=300,schema=None):
        url,body=self.payload(role,messages,budget,False,schema)
        reply=await self.http.post(url,json=body)
        reply.raise_for_status()
        data=reply.json()
        if self.roles[role].protocol=="ollama": return data["message"]["content"]
        return data["choices"][0]["message"]["content"]

    async def stream(self,messages,budget=520,role="answer",schema=None):
        sent=[]
        try:
            async with aclosing(self._stream_once(messages,budget,role,schema)) as stream:
                async for part in stream:
                    sent.append(part)
                    yield part
            return
        except (IncompleteModelStream, httpx.RemoteProtocolError, httpx.ReadError, httpx.ConnectError):
            if role not in ("answer","lookup_answer"):raise
        # The client may already have displayed part of the reply. A retry may
        # supply its suffix only if it reproduces every character already sent.
        prefix="".join(sent)
        offset=0
        logging.getLogger(__name__).warning("Reopening an interrupted model stream after %d characters",len(prefix))
        async with aclosing(self._stream_once(messages,budget,role,schema)) as stream:
            async for part in stream:
                if offset<len(prefix):
                    n=min(len(part),len(prefix)-offset)
                    if part[:n]!=prefix[offset:offset+n]:
                        raise IncompleteModelStream("재연결한 본문이 이미 전송된 내용과 다릅니다.")
                    offset+=n
                    part=part[n:]
                if part:yield part
        if offset<len(prefix):
            raise IncompleteModelStream("재연결한 본문이 이미 전송된 내용보다 짧습니다.")

    async def _stream_once(self,messages,budget,role,schema):
        url,body=self.payload(role,messages,budget,True,schema)
        ollama=self.roles[role].protocol=="ollama"
        async with self.http.stream("POST",url,json=body) as reply:
            reply.raise_for_status()
            complete=False
            async for line in reply.aiter_lines():
                if not line.strip(): continue
                if ollama:
                    event=json.loads(line)
                    if "error" in event: raise RuntimeError("모델 스트림 오류")
                    part=event.get("message",{}).get("content","")
                    if event.get("done"): complete=True
                else:
                    if not line.startswith("data:"): continue
                    value=line[5:].strip()
                    if value=="[DONE]":
                        complete=True
                        break
                    event=json.loads(value)
                    if "error" in event: raise RuntimeError("모델 스트림 오류")
                    choices=event.get("choices") or []
                    part=choices[0].get("delta",{}).get("content") if choices else ""
                    if choices and choices[0].get("finish_reason"): complete=True
                if part: yield part
            if not complete: raise IncompleteModelStream("응답 완료 전 스트림 종료")

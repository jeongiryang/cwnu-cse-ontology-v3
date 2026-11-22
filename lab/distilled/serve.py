"""Serve the distilled query head on a loopback interface."""
import argparse
import hashlib
from pathlib import Path
import json
from threading import Lock

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, Field
import torch

from .model import Student,BASE_ID,REVISION

class Request(BaseModel):
    question: str=Field(min_length=1,max_length=4000)

def create(base,artifact):
    spec=json.loads((artifact/"training.json").read_text(encoding="utf8"))
    weights=artifact/"adapter.safetensors"
    digest=hashlib.sha256(weights.read_bytes()).hexdigest()
    if spec["adapter_sha256"]!=digest or spec["revision"]!=REVISION:
        raise ValueError("Unexpected student artifact")
    model=Student(base,"cuda").eval()
    model.load_adapter(weights)
    lock=Lock()
    app=FastAPI()
    @app.get("/health")
    def health():
        return {"model":BASE_ID,"base_revision":REVISION,"adapter":digest,"device":torch.cuda.get_device_name()}
    @app.post("/plan")
    def plan(req:Request):
        with lock:
            result=model.plan(req.question)
        return {**result,"adapter":digest}
    return app

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("base");p.add_argument("artifact",type=Path);p.add_argument("--port",type=int,default=19792)
    a=p.parse_args();uvicorn.run(create(a.base,a.artifact),host="127.0.0.1",port=a.port,access_log=False)

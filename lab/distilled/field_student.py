"""One-token course-column planner. Base and tuned arms share weights, prompt, and decoder."""
from pathlib import Path
from threading import Lock
import argparse
import hashlib
import json
import random

import torch
from torch.nn import functional as F
from safetensors.torch import save_file, load_file
from transformers import AutoModelForCausalLM, AutoTokenizer

from .model import BASE_ID, REVISION, LowRank
from curriculum.field_labels import LABELS, FIELDS, PROMPT, PROMPT_SHA


def digest(path):
    hasher=hashlib.sha256()
    with Path(path).open("rb") as file:
        for block in iter(lambda:file.read(1024*1024),b""):
            hasher.update(block)
    return hasher.hexdigest()


class Projection(LowRank):
    enabled=True
    def forward(self, x):
        return super().forward(x) if self.enabled else self.base(x)


class FieldStudent:
    def __init__(self, base):
        self.tokenizer=AutoTokenizer.from_pretrained(base,local_files_only=True)
        self.lm=AutoModelForCausalLM.from_pretrained(base,local_files_only=True,dtype=torch.bfloat16,attn_implementation="sdpa").to("cuda")
        self.lm.requires_grad_(False)
        self.layers=[]
        for layer in self.lm.model.layers[-8:]:
            for name in ("q_proj","v_proj"):
                adapted=Projection(getattr(layer.self_attn,name))
                setattr(layer.self_attn,name,adapted)
                self.layers.append(adapted)
        symbols=[self.tokenizer.encode(letter,add_special_tokens=False) for letter in LABELS]
        if any(len(ids)!=1 for ids in symbols):raise ValueError("Every option must be exactly one token")
        self.tokens=torch.tensor([ids[0] for ids in symbols],device="cuda")
        self.trainable={name:p for name,p in self.lm.named_parameters() if p.requires_grad}
        self.letters=list(LABELS)
        self.lm.eval()

    def encode(self,q):
        prompt=[{"role":"system","content":PROMPT},{"role":"user","content":q}]
        result=self.tokenizer.apply_chat_template(prompt,tokenize=True,add_generation_prompt=True)
        return list(result.input_ids if hasattr(result,"input_ids") else result)

    def logits(self,batch):
        width=max(map(len,batch))
        ends=torch.tensor([len(row)-1 for row in batch],device="cuda")
        tokens=torch.tensor([row+[self.tokenizer.eos_token_id]*(width-len(row)) for row in batch],device="cuda")
        mask=torch.arange(width,device="cuda")[None,:]<=ends[:,None]
        hidden=self.lm.model(input_ids=tokens,attention_mask=mask,use_cache=False).last_hidden_state
        last=hidden[torch.arange(len(batch),device="cuda"), ends]
        # Rank the same permitted one-token answers under the native language-model output layer.
        weights=self.lm.get_output_embeddings().weight.index_select(0,self.tokens)
        return F.linear(last,weights).float()

    def state(self):
        return {k:v.detach().float().cpu().contiguous() for k,v in self.trainable.items()}

    @torch.inference_mode()
    def predict(self,question,tuned):
        for layer in self.layers:layer.enabled=tuned
        ids=self.encode(question)
        if len(ids)>512:return "other",0.0
        p=self.logits([ids]).softmax(-1)[0]
        index=int(p.argmax())
        return LABELS[self.letters[index]][0],float(p[index])


def train(base,corpus,dest):
    corpus=Path(corpus);dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    if (dest/"training.json").exists():raise ValueError("Refusing to overwrite a frozen adapter")
    torch.manual_seed(281128);rng=random.Random(281128)
    model=FieldStudent(base)
    paths={k:corpus/(k+"-accepted.json") for k in ("training","development")}
    def encode(path):
        rows=json.loads(path.read_bytes())
        return [(model.encode(r["question"]),model.letters.index(r["teacher_label"])) for r in rows]
    examples=encode(paths["training"]);dev=encode(paths["development"])
    optimizer=torch.optim.AdamW(model.trainable.values(),lr=.00065,weight_decay=.01)
    counts=torch.bincount(torch.tensor([v for _,v in examples]),minlength=len(LABELS)).clamp(min=1).float()
    weights=(counts.mean()/counts).sqrt().to("cuda")
    best=None;curve=[]
    for epoch in range(1,13):
        rng.shuffle(examples);loss_sum=0.
        for i in range(0,len(examples),8):
            batch=examples[i:i+8];y=torch.tensor([v for _,v in batch],device="cuda")
            loss=F.cross_entropy(model.logits([q for q,_ in batch]),y,weight=weights)
            optimizer.zero_grad(set_to_none=True);loss.backward()
            torch.nn.utils.clip_grad_norm_(model.trainable.values(),1.0);optimizer.step()
            loss_sum+=loss.item()*len(batch)
        with torch.inference_mode():
            logits=torch.cat([model.logits([q for q,_ in dev[i:i+8]]) for i in range(0,len(dev),8)])
            targets=torch.tensor([v for _,v in dev],device="cuda")
            acc=(logits.argmax(-1)==targets).float().mean().item();loss=F.cross_entropy(logits,targets).item()
        curve.append(dict(epoch=epoch,loss=loss_sum/len(examples),dev_accuracy=acc,dev_loss=loss))
        metric=(-acc,loss)
        if best is None or metric<best:
            best=metric;best_epoch=epoch
            save_file(model.state(),str(dest/"columns.safetensors"))
        print(json.dumps(curve[-1]),flush=True)
    record=dict(base=BASE_ID,base_revision=REVISION,base_weights={p.name:digest(p) for p in sorted(Path(base).glob("*.safetensors"))},
                prompt_sha256=PROMPT_SHA,adapter_sha256=digest(dest/"columns.safetensors"),teacher=json.loads((corpus/"teacher.json").read_bytes()),
                partitions={k:{"sha256":digest(p),"count":len(json.loads(p.read_bytes()))} for k,p in paths.items()},
                trainable=sum(x.numel() for x in model.trainable.values()),best_epoch=best_epoch,curve=curve,
                method="source-checked hard-label distillation, frozen LM vocabulary, rank-8 LoRA on last eight Q/V projections")
    (dest/"training.json").write_text(json.dumps(record,indent=2),encoding="utf8")


def serve(base,artifact,port):
    from fastapi import FastAPI,HTTPException
    from pydantic import BaseModel,Field
    import uvicorn
    class Request(BaseModel):
        question:str=Field(min_length=1,max_length=3000)
    artifact=Path(artifact);meta=json.loads((artifact/"training.json").read_bytes())
    if digest(artifact/"columns.safetensors")!=meta["adapter_sha256"] or meta["prompt_sha256"]!=PROMPT_SHA:
        raise ValueError("Planner identity differs from the training record")
    if any(digest(Path(base)/filename)!=sig for filename,sig in meta["base_weights"].items()):
        raise ValueError("Base checkpoint differs from training")
    m=FieldStudent(base);state=load_file(str(artifact/"columns.safetensors"))
    if state.keys()!=m.trainable.keys():raise ValueError("Adapter is incompatible")
    with torch.no_grad():
        for k,v in state.items():m.trainable[k].copy_(v)
    # Compile the adapter path before accepting calls from a student.
    m.predict("편람의 교과목 정보",True)
    lock=Lock();app=FastAPI()
    @app.get("/health")
    def health():
        return {"base":BASE_ID,"revision":REVISION,"prompt":PROMPT_SHA,"adapter":meta["adapter_sha256"],"device":torch.cuda.get_device_name()}
    @app.post("/plan/{mode}")
    def plan(mode:str,request:Request):
        if mode not in ("basic","distilled"):raise HTTPException(404)
        with lock:
            label,confidence=m.predict(request.question,mode=="distilled")
        return {**health(),"arm":mode,"label":label,"confidence":confidence,"fields":list(FIELDS[label]),
                "active_adapter":meta["adapter_sha256"] if mode=="distilled" else None}
    uvicorn.run(app,host="127.0.0.1",port=port,access_log=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    subs=parser.add_subparsers(dest="cmd",required=True)
    t=subs.add_parser("train");t.add_argument("base");t.add_argument("corpus");t.add_argument("dest")
    s=subs.add_parser("serve");s.add_argument("base");s.add_argument("artifact");s.add_argument("--port",type=int,required=True)
    args=parser.parse_args()
    if args.cmd=="train":train(args.base,args.corpus,args.dest)
    else:serve(args.base,args.artifact,args.port)

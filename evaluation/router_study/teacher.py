"""Collect hard-label distillation data from the local 27B and check it against the source task."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import httpx
from curriculum.field_labels import LABELS, PROMPT, PROMPT_SHA
from curriculum.models import RC12_TAG


def collect(root, url):
    root=Path(root)
    spec=json.loads((root/"split.json").read_bytes())
    with httpx.Client(base_url=url,timeout=100,trust_env=False) as client:
        models=client.get("/api/tags").json()["models"]
        model=next(r for r in models if r["name"]==RC12_TAG)
        receipts=root/"teacher-journal.jsonl"
        done={}
        if receipts.exists():
            for r in map(json.loads,receipts.read_text(encoding="utf8").splitlines()):
                for item,choice in zip(r["items"],r["labels"],strict=True):
                    done[item]=choice
        with receipts.open("a",encoding="utf8",buffering=1) as log:
            for split in ("training","development"):
                content=(root/(split+".json")).read_bytes()
                assert hashlib.sha256(content).hexdigest()==spec["partitions"][split]["sha256"]
                rows=json.loads(content)
                remaining=[r for r in rows if r["id"] not in done]
                for start in range(0,len(remaining),6):
                    batch=remaining[start:start+6];ids=[r["id"] for r in batch]
                    schema={"type":"object","properties":{"labels":{"type":"array","items":{"type":"string","enum":list(LABELS)},
                            "minItems":len(ids),"maxItems":len(ids)}},"required":["labels"],"additionalProperties":False}
                    request={"model":RC12_TAG,"messages":[{"role":"system","content":PROMPT+"\n서로 다른 질문을 순서대로 분류하여 labels 배열에 넣으세요."},
                              {"role":"user","content":json.dumps([r["question"] for r in batch],ensure_ascii=False)}],
                             "think":False,"stream":False,"format":schema,"keep_alive":-1,
                             "options":{"temperature":0,"num_predict":170,"num_ctx":65536,"num_batch":128,"num_thread":2}}
                    for attempt in range(3):
                        reply=client.post("/api/chat",json=request);reply.raise_for_status()
                        body=reply.json();choices=json.loads(body["message"]["content"])["labels"]
                        if len(choices)==len(ids) and all(c in LABELS for c in choices):break
                    else:raise ValueError(("teacher output count",ids,choices))
                    rec={"items":ids,"questions":[r["question"] for r in batch],"labels":choices,"response":body,"model_digest":model["digest"]}
                    log.write(json.dumps(rec,ensure_ascii=False)+"\n")
                    done.update(zip(ids,choices))
                accepted=[];rejected=[]
                for row in rows:
                    prediction=LABELS[done[row["id"]]][0]
                    if prediction==row["target"]:accepted.append({**row,"teacher_label":done[row["id"]]})
                    else:rejected.append({**row,"teacher_label":done[row["id"]]})
                for name,data in (("accepted",accepted),("review",rejected)):
                    (root/(split+"-"+name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
                print(split,len(accepted),len(rejected),flush=True)
        receipt={"teacher":RC12_TAG,"teacher_digest":model["digest"],"prompt_sha256":PROMPT_SHA,
                 "journal_sha256":hashlib.sha256(receipts.read_bytes()).hexdigest(),"selection":"27B choice matches source-verified requested field"}
        (root/"teacher.json").write_text(json.dumps(receipt,indent=2),encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("corpus");p.add_argument("--url",required=True)
    args=p.parse_args();collect(args.corpus,args.url)

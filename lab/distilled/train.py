"""Train on source-verified teacher text; official question banks are not inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import random

import torch
from torch.nn import functional as F

from .model import Student,KINDS,FIELDS,BASE_ID,REVISION

def split(rows):
    groups={}
    for x in rows: groups.setdefault(x["kind"],[]).append(x)
    train=[];dev=[]
    for family,items in groups.items():
        ordered=sorted(items,key=lambda x:hashlib.sha256(("student-split-v1"+x["id"]).encode()).digest())
        n=max(1,len(ordered)//7) if len(ordered)>=4 else 0
        dev.extend(ordered[:n]); train.extend(ordered[n:])
    return train,dev

def main():
    a=argparse.ArgumentParser()
    a.add_argument("training");a.add_argument("base");a.add_argument("out");opts=a.parse_args()
    rows=json.loads(Path(opts.training).read_text(encoding="utf8"))
    train,dev=split(rows); dest=Path(opts.out); dest.mkdir(parents=True,exist_ok=True)
    torch.manual_seed(914);rng=random.Random(914)
    student=Student(opts.base,"cuda")
    coded={}
    for row in rows:
        p=student.prompt(row["question"])
        reply=student.tokenizer.encode(row["answer"],add_special_tokens=False)+[student.tokenizer.eos_token_id]
        # Train only on original verified teacher tokens; no expected-answer rewriting.
        coded[row["id"]]=(p,reply,KINDS.index(row["kind"]),[int(k in row.get("fields",())) for k in FIELDS])
    def loss(batch):
        encoded=[coded[r["id"]] for r in batch]
        width=max(len(p)+len(ans) for p,ans,_,_ in encoded)
        pad=student.tokenizer.eos_token_id
        ids=torch.tensor([p+ans+[pad]*(width-len(p)-len(ans)) for p,ans,_,_ in encoded],device="cuda")
        positions=torch.arange(width,device="cuda")[None,:]
        lengths=torch.tensor([len(p)+len(ans) for p,ans,_,_ in encoded],device="cuda")
        ends=torch.tensor([len(p)-1 for p,_,_,_ in encoded],device="cuda")
        kinds=torch.tensor([k for _,_,k,_ in encoded],device="cuda")
        targets=torch.tensor([f for *_,f in encoded],device="cuda",dtype=torch.float32)
        kl,fl,h=student(ids,ends,(positions<lengths[:,None]).long())
        use=(positions>=ends[:,None]) & (positions<lengths[:,None]-1)
        logits=student.lm.lm_head(h[use]).float()
        imitation=F.cross_entropy(logits,ids.roll(-1,1)[use])
        class_loss=F.cross_entropy(kl,kinds)
        slot_loss=F.binary_cross_entropy_with_logits(fl,targets,pos_weight=torch.full((len(FIELDS),),4.,device="cuda"))
        return .6*imitation+class_loss+2*slot_loss, (kl.argmax(-1)==kinds).sum().item(), ((fl.sigmoid()>.5)==targets.bool()).all(-1).sum().item()
    heads=[p for n,p in student.named_parameters() if p.requires_grad and "_head." in n and not n.startswith("lm.")]
    adapters=[p for n,p in student.named_parameters() if p.requires_grad and n.startswith("lm.")]
    opt=torch.optim.AdamW([{"params":heads,"lr":.00055},{"params":adapters,"lr":.00014}],weight_decay=.01)
    history=[];best=float("inf")
    for epoch in range(12):
        student.train();rng.shuffle(train)
        for i in range(0,len(train),4):
            l,_,_=loss(train[i:i+4]);opt.zero_grad(set_to_none=True);l.backward()
            torch.nn.utils.clip_grad_norm_(adapters+heads,1.0);opt.step()
        student.eval()
        with torch.no_grad():
            metrics=[loss(dev[i:i+3]) for i in range(0,len(dev),3)]
            avg=sum(x[0].item()*len(dev[i*3:i*3+3]) for i,x in enumerate(metrics))/len(dev)
        history.append(dict(epoch=epoch+1,dev_loss=round(avg,5),dev_kind_correct=sum(x[1] for x in metrics),
                            dev_fields_exact=sum(x[2] for x in metrics)))
        if avg<best:
            best=avg;best_epoch=epoch+1;student.save_adapter(dest/"adapter.safetensors")
        print(history[-1],flush=True)
    report=dict(base=BASE_ID,revision=REVISION,method="verified answer-token cross entropy + query intent/field supervision; LoRA Q,V, last 8 layers, rank 8, scale 2",
                selected_epoch=best_epoch,seed=914,train=sorted(r["id"] for r in train),dev=sorted(r["id"] for r in dev),
                teacher_sha256=hashlib.sha256(Path(opts.training).read_bytes()).hexdigest(),trainable_parameters=sum(p.numel() for p in heads+adapters),
                gpu=torch.cuda.get_device_name(),versions={"torch":torch.__version__},history=history,
                adapter_sha256=hashlib.sha256((dest/"adapter.safetensors").read_bytes()).hexdigest())
    (dest/"training.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")

if __name__=="__main__":
    main()

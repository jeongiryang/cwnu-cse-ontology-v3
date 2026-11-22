"""Qwen language-model distillation with a single-pass query-planning head."""
import json
from pathlib import Path

import torch
from torch import nn
from safetensors.torch import load_file, save_file
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE_ID = "Qwen/Qwen2.5-0.5B-Instruct"
REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
KINDS = ("catalog", "sum", "cap", "threshold", "exemption", "exception", "history", "track", "concept", "ta", "advice")
FIELDS = ("course_name","course_code","english_name","category","area","competency","credits","related_department",
          "theory_hours","practical_hours","offering_terms")
POLICY = "교육과정 질문에 검증된 조교의 답변 방식으로 답하세요. 원자료와 일치하는 설명, 조건, 목록은 질문에 맞게 그대로 살리세요."

class LowRank(nn.Module):
    def __init__(self, linear, rank=8):
        super().__init__()
        self.base = linear
        self.left = nn.Linear(linear.in_features, rank, bias=False, device=linear.weight.device, dtype=torch.float32)
        self.right = nn.Linear(rank, linear.out_features, bias=False, device=linear.weight.device, dtype=torch.float32)
        nn.init.normal_(self.left.weight, std=.02)
        nn.init.zeros_(self.right.weight)

    def forward(self, x):
        return self.base(x) + (2 * self.right(self.left(x.float()))).to(x.dtype)

class Student(nn.Module):
    def __init__(self, base, device):
        super().__init__()
        self.tokenizer = AutoTokenizer.from_pretrained(base, local_files_only=True)
        self.lm = AutoModelForCausalLM.from_pretrained(base, local_files_only=True,
                     torch_dtype=torch.bfloat16, attn_implementation="sdpa").to(device)
        self.lm.requires_grad_(False)
        for layer in self.lm.model.layers[-8:]:
            for projection in ("q_proj","v_proj"):
                setattr(layer.self_attn, projection, LowRank(getattr(layer.self_attn, projection)))
        size=self.lm.config.hidden_size
        self.kind_head=nn.Linear(size,len(KINDS),device=device)
        self.field_head=nn.Linear(size,len(FIELDS),device=device)
        self.device=device

    def prompt(self, question):
        messages=[{"role":"system","content":POLICY},{"role":"user","content":question}]
        ids=self.tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True)
        if hasattr(ids,"input_ids"):
            ids=ids.input_ids
        return list(ids)

    def forward(self, ids, ends, mask):
        h=self.lm.model(input_ids=ids, attention_mask=mask, use_cache=False).last_hidden_state
        last=h[torch.arange(len(ids),device=ids.device),ends].float()
        last=torch.nn.functional.layer_norm(last,(last.shape[-1],))
        return self.kind_head(last),self.field_head(last),h

    @torch.inference_mode()
    def plan(self, question):
        prompt=self.prompt(question)
        if len(prompt)>640:
            return {"kind":"unknown","confidence":0.0,"fields":{}}
        ids=torch.tensor([prompt],device=self.device)
        kl,fl,_=self(ids,[len(prompt)-1],torch.ones_like(ids))
        scores=kl.softmax(-1)[0].tolist();i=max(range(len(scores)),key=scores.__getitem__)
        return {"kind":KINDS[i],"confidence":round(scores[i],5),
                "fields":dict(zip(FIELDS,[round(x,5) for x in fl.sigmoid()[0].tolist()]))}

    def save_adapter(self, path):
        save_file({n:p.detach().float().cpu().contiguous() for n,p in self.named_parameters() if p.requires_grad},str(path))

    def load_adapter(self, path):
        state=load_file(str(path))
        params={n:p for n,p in self.named_parameters() if p.requires_grad}
        if params.keys()!=state.keys():
            raise ValueError("Adapter and planning heads do not match")
        with torch.no_grad():
            for key,value in state.items():params[key].copy_(value)

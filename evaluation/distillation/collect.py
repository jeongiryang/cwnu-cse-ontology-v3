"""Collect one public, academic question per request and preserve every teacher response."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import random
import re
import time
import unicodedata
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://tokyo-discussing-circle-model.trycloudflare.com"
OUT = ROOT / "reports/distillation"
FIELDS = {
    "course_code": ("학수번호", "과목 코드", "수강 신청에 입력할 번호"),
    "course_name": ("과목명", "정식 명칭", "어떤 수업인지"),
    "english_name": ("영문명", "영어 이름", "영문 성적표에 적힐 이름"),
    "category": ("이수구분", "교과 구분", "어느 교양 구분인지"),
    "area": ("교양영역", "영역 이름", "교양의 세부 영역"),
    "competency": ("핵심역량", "핵심 역량", "표의 핵심역량 칸"),
    "credits": ("학점", "몇 학점인지", "편성 학점"),
    "related_department": ("관련학과", "담당 학과 표기", "어느 학과로 적혀 있는지"),
    "theory_hours": ("이론 시수", "이론 시간", "이론 수업 시간 수"),
    "practical_hours": ("실기 시수", "실기 시간", "실습 시간 수"),
    "offering_terms": ("편성 학기", "몇 학기에 열리는지", "개설표상 학기"),
}

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def normalized(s):
    return re.sub(r"[^0-9a-z가-힣]", "", unicodedata.normalize("NFKC", s).lower())

def course_prompts():
    nodes = json.load(gzip.open(ROOT / "data/curriculum.json.gz"))["nodes"]
    courses = [n["properties"] for n in nodes if n["properties"].get("kind") == "CourseOffering"]
    # Use evaluation text only as an exclusion list. No held-out answer is sent to the teacher.
    tests = []
    for file in ("benchmark630/cases.json", "structured27/independent.json", "distillation/holdout.json"):
        tests.extend(normalized(q["question"]) for q in read(ROOT / "evaluation" / file))
    code_counts = Counter(c["course_code"] for c in courses)
    available = [c for c in courses if c["excerpt_page"] < 14 and len(c["course_name"]) >= 4
                 and code_counts[c["course_code"]] == 1 and not any(normalized(c["course_name"]) in t
                 or c["course_code"].lower() in t for t in tests)]
    rng = random.Random(9274)
    rng.shuffle(available)
    features = list(FIELDS)
    requests = []
    cursor = 0
    def take():
        nonlocal cursor
        row = available[cursor]
        cursor += 1
        return row
    for round_no in range(6):
        for i, field in enumerate(features):
            row = take()
            keys = [field]
            if round_no >= 3:
                extra = features[(i + round_no - 1) % len(features)]
                if {field, extra} != {"course_name", "course_code"}:
                    keys.append(extra)
            entity = row["course_code"] if "course_name" in keys or (round_no % 2 and "course_code" not in keys) else row["course_name"]
            labels = "하고 ".join(FIELDS[k][(round_no+i+j) % 3] for j,k in enumerate(keys))
            question = (f"수강계획에 쓸 건데 {entity}의 {labels} 알려줄래?",
                        f"편성표 기준으로 {entity}은(는) {labels}가 어떻게 나오나요?",
                        f"{entity} 관련해서 {labels}만 한 줄로 부탁해.")[(round_no+i) % 3]
            requests.append(dict(question=question,kind="catalog",entities=[row["course_name"],row["course_code"]],
                fields=keys,source_ids=[row["id"]],reference={k:row[k] for k in keys}))
    for i in range(6):
        a,b=take(),take()
        question=(f"학점 계획을 짜고 있어요. {a['course_name']}와 {b['course_name']}를 모두 이수하면 총 몇 학점인가요?"
                  if i%2==0 else f"{a['course_code']} + {b['course_code']}, 두 과목 더한 학점만 알려 줘.")
        requests.append(dict(question=question,kind="sum",entities=[a["course_name"],a["course_code"],b["course_name"],b["course_code"]],
                             fields=["sum"],source_ids=[a["id"],b["id"]],reference={"sum":a["credits"]+b["credits"]}))
    return requests

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--collect",action="store_true")
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    bank=course_prompts()+read(ROOT/"evaluation/distillation/regulation-prompts.json")
    for i,item in enumerate(bank,1):
        item["id"]=f"T-{i:03d}"
    path=OUT/"requests.json"
    if path.exists():
        assert read(path)==bank, "A running collection cannot change its questions."
    else:
        path.write_text(json.dumps(bank,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    if not args.collect:
        print(len(bank));return
    capture=OUT/"teacher.jsonl"
    existing=[json.loads(l) for l in capture.read_text(encoding="utf8").splitlines()] if capture.exists() else []
    done={x["id"] for x in existing}
    with httpx.Client(timeout=httpx.Timeout(135,connect=10),follow_redirects=False) as client:
        health=client.get(BASE+"/api/health");health.raise_for_status()
        snapshot=health.json()["snapshot_id"]
        if any(r["snapshot"]!=snapshot for r in existing):
            raise RuntimeError("Teacher snapshot changed during collection")
        for item in bank:
            if item["id"] in done:continue
            result={"id":item["id"],"snapshot":snapshot,"utc":datetime.now(timezone.utc).isoformat()}
            start=time.perf_counter()
            try:
                response=client.post(BASE+"/api/query",json={"request_id":str(uuid.uuid4()),"expected_snapshot_id":snapshot,
                    "utterance":item["question"],"context":{},"use_local_llm":True})
                result["http_status"]=response.status_code
                if response.status_code==429:
                    raise RuntimeError("Teacher rate limit reached, defer collection.")
                response.raise_for_status()
                data=response.json()
                result.update(text=data.get("answer_text") or "",status=data.get("answer_status"),contract=data.get("answer_contract"))
            except httpx.HTTPError as exc:
                result.update(text="",status=type(exc).__name__)
            result["elapsed_ms"]=round((time.perf_counter()-start)*1000,2)
            with capture.open("a",encoding="utf8",newline="\n") as f:
                f.write(json.dumps(result,ensure_ascii=False)+"\n")
            time.sleep(0.4)
    print("Completed", len(bank), "questions.")

if __name__=="__main__":
    main()

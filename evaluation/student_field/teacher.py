"""Collect current public teacher answers on teaching examples, separate from student test cases."""
import argparse
import re
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import random
import time
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports/student-field"
HERE = Path(__file__).resolve().parent
BASE = "https://tokyo-discussing-circle-model.trycloudflare.com"


def read(path):
    return json.loads(path.read_text("utf8"))


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf8", newline="\n")


def teacher_bank():
    src = read(ROOT/"reports/distillation/requests.json")
    old_train = set(read(ROOT/"lab/distilled/artifact/training.json")["train"])
    counts = Counter()
    result = []
    for q in src:
        if q["id"] not in old_train or counts[q["kind"]] >= (5 if q["kind"] == "catalog" else 2):
            continue
        counts[q["kind"]] += 1
        result.append(dict(q, earlier_id=q["id"]))
    graph = [n["properties"] for n in json.loads(gzip.decompress((ROOT/"data/curriculum.json.gz").read_bytes()))["nodes"]]
    cs = [r for r in graph if r.get("kind") == "CourseOffering"]
    freq = Counter(r["course_code"] for r in cs)
    rng = random.Random(661736)
    chosen = rng.sample([c for c in cs if freq[c["course_code"]]==1 and c.get("area") and c.get("related_department")], 21)
    for i,c in enumerate(chosen[:15]):
        keys,word = [(("course_name","credits"),"정식 과목명과 학점"), (("area","related_department"),"교양영역과 관련학과"),
                     (("theory_hours","practical_hours"),"이론과 실기 시수"), (("competency","category"),"핵심역량과 이수구분"),
                     (("english_name","credits"),"영문명과 학점")][i%5]
        result.append(dict(kind="catalog", question=f"수강계획서에 {c['course_code']}의 {word}을 써야 해요. 표를 보고 알려주세요.",
            source_ids=[c["id"]],fields=list(keys),reference={k:c[k] for k in keys}))
    for i in (15,17,19):
        a,b=chosen[i:i+2]
        result.append(dict(kind="sum",question=f"다음 학기에 {a['course_name']}하고 {b['course_name']}를 모두 마치면 두 과목으로 몇 학점을 채울 수 있어요?",
            source_ids=[a["id"],b["id"]],fields=["sum"],reference={"sum":a["credits"]+b["credits"]}))
    gym = next(r for r in graph if r.get("kind")=="CreditRecognitionCap")
    for earned in (44,47):
        result.append(dict(kind="cap",question=f"일반 컴공 학생인데 교양을 {earned}학점 들었어요. 졸업에 인정되는 교양과 초과분을 설명해 주세요.",
            source_ids=[gym["id"]],fields=[],reference=f"42학점 인정, {earned-42}학점 초과."))
    for i,q in enumerate(result,1):q["id"]=f"FIELD-T-{i:03d}"
    return result


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    parser=argparse.ArgumentParser();parser.add_argument('--bank',type=Path,default=HERE/'teacher-questions.json')
    parser.add_argument('--run',default='teacher-current');opts=parser.parse_args()
    if not re.fullmatch(r'teacher-[a-zA-Z0-9][a-zA-Z0-9-]*',opts.run):raise ValueError('Use a teacher run name')
    if not opts.bank.exists() and opts.bank==HERE/'teacher-questions.json':save(opts.bank,teacher_bank())
    bank=read(opts.bank);capture=OUT/(opts.run+'.jsonl')
    if len({q['id'] for q in bank})!=len(bank):raise ValueError('Duplicate teaching ID')
    by_id={q['id']:q['question'] for q in bank}
    existing = [json.loads(l) for l in capture.read_text("utf8").splitlines()] if capture.exists() else []
    if any(by_id.get(r['id'])!=r.get('question') for r in existing):raise ValueError('Run already contains different question text')
    done = {r["id"] for r in existing}
    with httpx.Client(timeout=httpx.Timeout(170,connect=12)) as client:
        h = client.get(BASE+"/api/health");h.raise_for_status()
        meta=h.json()
        identity={k:meta["runtime_identity"].get(k) for k in ("service_mode","answer_writer","model","graph","mode")}
        if any(r["identity"]!=identity for r in existing):raise RuntimeError("Teacher runtime changed during collection")
        info=OUT/('teacher-identity.json' if opts.run=='teacher-current' else opts.run+'-identity.json')
        if info.exists():
            past=read(info)
            if past['snapshot']!=meta['snapshot_id'] or past['identity']!=identity:raise ValueError('Use a new run name for the new deployment')
        else:save(info,dict(url=BASE,observed_utc=datetime.now(timezone.utc).isoformat(),snapshot=meta['snapshot_id'],identity=identity))
        meta_file=OUT/(opts.run+'-run.json')
        sealed=dict(product=meta['snapshot_id'],identity=identity,bank_hash=hashlib.sha256(opts.bank.read_bytes()).hexdigest(),purpose='증류 후보 수집')
        if meta_file.exists() and read(meta_file)!=sealed:raise ValueError('Use a new run name for a new bank or deployment')
        if not meta_file.exists():save(meta_file,sealed)
        for q in bank:
            if q["id"] in done:continue
            for attempt in range(3):
                started=time.perf_counter()
                request_id=str(uuid.uuid4())
                try:
                    response=client.post(BASE+"/api/query",json=dict(request_id=request_id,expected_snapshot_id=meta["snapshot_id"],
                        utterance=q["question"],context={},use_local_llm=True))
                    response.raise_for_status()
                    data=response.json()
                    break
                except httpx.HTTPError as exc:
                    status=getattr(getattr(exc,"response",None),"status_code",None)
                    with (OUT/(opts.run+'-transport.jsonl')).open("a",encoding="utf8") as f:
                        f.write(json.dumps(dict(id=q["id"],question=q['question'],request_id=request_id,status=status,error=type(exc).__name__,
                            utc=datetime.now(timezone.utc).isoformat(),ms=round(1000*(time.perf_counter()-started),2)))+"\n")
                    if status not in (None,429,502,503,504):raise
                    if attempt==2:
                        data={}
                        break
                    time.sleep(min(60,float(response.headers.get("retry-after",str(5*(attempt+1)))) if status==429 else 5*(attempt+1)))
            text=data.get("answer_text") or ""
            item=dict(id=q["id"],question=q["question"],utc=datetime.now(timezone.utc).isoformat(),identity=identity,request_status=data.get("answer_status"),
                      elapsed_ms=round((time.perf_counter()-started)*1000,2),metrics=data.get("request_metrics"),request_id=request_id,answer=text,sha256=hashlib.sha256(text.encode()).hexdigest())
            with capture.open("a",encoding="utf8",newline="\n") as f:f.write(json.dumps(item,ensure_ascii=False)+"\n")
            time.sleep(.3)
        from evaluation.qa_history import build
        build()
        print("teacher",len(bank),identity,flush=True)

if __name__=="__main__":main()

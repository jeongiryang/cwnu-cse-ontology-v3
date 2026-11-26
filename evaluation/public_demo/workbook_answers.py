"""Compare the two returned student answers as well as the structured workbook verdicts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def grade_new_wording(archive):
    """Use the same reference-based readers as the full study for a new public response."""
    for label,protocol,url,model in (
        ("reader4","vllm",os.environ.get("REVIEW4_URL","http://127.0.0.1:19631"),"Qwen/Qwen3.5-4B"),
        ("reader27","ollama",os.environ.get("REVIEW27_URL","http://127.0.0.1:18986"),"qwen3.8:27b-q4_K_M"),
    ):
        subprocess.run([sys.executable,"-m","evaluation.grounded_writer.review",str(archive/"responses.jsonl"),
            str(archive/(label+".jsonl")),"--cases",str(archive/"cases.json"),"--protocol",protocol,
            "--url",url,"--model",model,"--workers","1"],check=True)
    from evaluation.grounded_writer.adjudicate import grade_records
    return grade_records(archive)


def verify(source, build, smoke, archive):
    proof=read(source/("clinical-qualification-"+build+".json"))
    if proof["build"]!=build or not proof["passed"]:
        raise ValueError("No qualified workbook answer review for this build")
    inputs=source/("workbooks-"+build)/"stream-smoke.json"
    grades=source/("버전검증-"+build[:8])/"추가52턴-문항별질문답변과원인.json"
    for f in (inputs,grades):
        if proof["evidence"].get(f.relative_to(source).as_posix())!=digest(f.read_bytes()):
            raise ValueError("The workbook answer review or source changed")
    before={r["id"]:r for r in read(inputs)["checks"]}
    approved={r["문항"]:r["응답해시"] for r in read(grades) if r["분류"]=="성적표 업로드 후 한국어 2답변" and r["판정"]=="완전정답"}
    current=read(smoke)
    captures={r["id"]:r for r in map(json.loads,(archive/"responses.jsonl").read_bytes().splitlines())}
    if (current["build"]!=build or len(before)!=2 or set(before)!=set(approved) or set(captures)!=set(before)
            or [r["id"] for r in current["checks"]]!=list(before)):
        raise ValueError("Workbook verification conditions do not match")
    changed=False
    for row in current["checks"]:
        original=before[row["id"]]
        if not all(row[k]==original[k] for k in ("question","fixture","fixture_sha256","expected","coursework_status","certification")):
            raise ValueError("Different student or reference condition")
        if approved[row["id"]]!=digest(original["answer"].encode()) or captures[row["id"]]["answer"]!=row["answer"]:
            raise ValueError("The verified answer differs from the archived student stream")
        changed |= row["answer"]!=original["answer"]
    result={}
    if changed:
        result=grade_new_wording(archive)
    else:
        for ident,raw in captures.items():
            result[raw["key"]]={"id":ident,"grade":"P","reason":"","method":"동일 조건·동일 답변 원문 판정 재사용",
                                "answer_sha256":approved[ident]}
    (archive/"judgments.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    if any(r["grade"]!="P" for r in result.values()):
        raise ValueError("A returned Korean workbook answer disagrees with the verified reference")


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("source",type=Path)
    args.add_argument("build")
    args.add_argument("smoke",type=Path)
    args.add_argument("archive",type=Path)
    verify(**vars(args.parse_args()))

"""Combine independent readers, explicit answer-bound corrections and verified-stage findings."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .review import digest, read_jsonl
from .confirmed_causes import verify


def by_key(path):
    values = read_jsonl(path)
    records = {v["key"]: v for v in values}
    if len(values) != len(records):
        raise ValueError(f"Duplicate input in {path.name}")
    return records


def grade_records(run, overrides=None, stages=None, explicit=None):
    answers = by_key(run / "responses.jsonl")
    primary = by_key(run / "reader4.jsonl")
    secondary = by_key(run / "reader27.jsonl")
    if set(primary) != set(answers) or set(secondary) != set(answers):
        raise ValueError("Reader coverage differs from captured conditions")
    changes = json.loads(overrides.read_bytes()) if overrides else {}
    direct = json.loads(explicit.read_bytes()) if explicit else {}
    diagnoses = by_key(stages) if stages else {}
    confirmed = verify(run) if stages else {}
    if not (set(changes) | set(direct) | set(diagnoses)) <= set(answers):
        raise ValueError("Unexpected condition in adjudication")
    result = {}
    for key, row in answers.items():
        one = primary[key]
        two = secondary.get(key)
        checksum = digest(row["answer"])
        for record in (one, two, changes.get(key), direct.get(key)):
            if record is not None and record["answer_sha256"] != checksum:
                raise ValueError(f"Judgment for another answer in {row['id']}")
        selected = changes.get(key) or direct.get(key) or two or one
        grade = selected["grade"]
        if grade not in ("P", "S", "F", "E"):
            raise ValueError(f"Unexpected grade in {row['id']}")
        if grade != "P" and not selected["reason"].strip():
            raise ValueError(f"Missing reason for {row['id']}")
        label = "문항별 재검토" if key in changes else "원자료 단답 대조" if key in direct else "두 번째 채점"
        verdict = {"id": row["id"], "grade": grade, "reason": selected["reason"], "method": label,
                   "reader4": one["grade"], "reader27": two["grade"] if two else None,
                   "answer_sha256": checksum}
        if grade != "P" and stages:
            if not row.get("done"):
                verdict.update(stage="모델 전송", cause=str(row.get("error")), stage_method="전송 기록")
            elif key in changes and "stage" in changes[key]:
                verdict.update(stage=changes[key]["stage"], cause=changes[key]["cause"], stage_method="문항별 근거 대조")
            elif key in confirmed:
                stage=confirmed[key]
                verdict.update(stage=stage["stage"],cause=stage["why"],stage_method="그래프 행과 생성 입력 대조")
            else:
                stage = diagnoses[key]
                verdict.update(stage=stage["stage"], cause=stage["why"],stage_method="근거를 사용한 모델 진단")
        result[key] = verdict
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--overrides", type=Path)
    parser.add_argument("--stages", type=Path)
    parser.add_argument("--explicit", type=Path)
    parser.add_argument("--nonpass-keys", type=Path)
    args = parser.parse_args()
    grades = grade_records(args.run, args.overrides, args.stages, args.explicit)
    args.output.write_text(json.dumps(grades, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf8")
    if args.nonpass_keys:
        keys = [key for key, grade in grades.items() if grade["grade"] != "P"]
        args.nonpass_keys.write_text(json.dumps(keys), encoding="utf8")
    print(dict(Counter(g["grade"] for g in grades.values())))

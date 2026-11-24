"""Compare the two independently specified decisions on each sealed CSE upload."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def classify(expected, actual):
    if actual is None:
        return "미표시"
    return "일치" if actual == expected else "불일치"


def upload_rows(directory):
    rows = [json.loads(line) for line in (directory / "workbooks.jsonl").read_bytes().splitlines()]
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("Duplicate workbook capture")
    return by_id


def publish(root, previous, candidate, destination):
    for cohort, build in (("rooms-legacy", previous), ("rooms-independent", previous),
                          ("audit-legacy", candidate), ("audit-prepared", candidate),
                          ("audit-fresh", previous), ("audit-fresh", candidate)):
        if not (root / f"{cohort}-{build}" / "capture-seal.json").is_file():
            raise ValueError("The paired first attempts have not all finished")
    runs = [root / f"audit-fresh-{build}" for build in (previous, candidate)]
    for name in ("sheets.json", "cases.json"):
        if (runs[0] / name).read_bytes() != (runs[1] / name).read_bytes():
            raise ValueError(f"Different paired inputs in {name}")
    specs = json.loads((runs[0] / "sheets.json").read_bytes())
    cases = json.loads((runs[0] / "cases.json").read_bytes())
    student_cases = {case["fixture"]: case for case in cases if case["fixture"]}
    uploads = [upload_rows(run) for run in runs]
    if len(specs) != 250 or any(set(specs) != set(group) for group in [student_cases, *uploads]):
        raise ValueError("Missing CSE student or workbook")

    lines = []
    counts = {"직전판": Counter(), "고정판": Counter()}
    for name, book in sorted(specs.items()):
        expected_coursework = book["coursework_status"]
        expected_certificate = book["certification_status"]
        for arm, upload in zip(counts, uploads):
            row = upload[name]
            if row["sha256"] != book["sha256"] or row["form"] != book["form"]:
                raise ValueError(f"Workbook input changed for {name}")
            actual = row["actual"]
            coursework = actual.get("coursework_status")
            certificate = (actual.get("graduation_certification") or {}).get("status")
            course_grade = classify(expected_coursework, coursework)
            cert_grade = classify(expected_certificate, certificate)
            counts[arm]["학점·과목 " + course_grade] += 1
            counts[arm]["졸업인증 " + cert_grade] += 1
            lines.append({"문항": student_cases[name]["id"], "첨부": name, "버전": arm,
                          "입력 유형": "성적표" if book["form"]["mode"] == "transcript" else "이수목록",
                          "학생 질문": student_cases[name]["question"], "기존 status 필드": actual.get("status"),
                          "학점·과목 기준": expected_coursework, "학점·과목 실제": coursework, "학점·과목 대조": course_grade,
                          "졸업인증 기준": expected_certificate, "졸업인증 실제": certificate, "졸업인증 대조": cert_grade})
    destination.mkdir(parents=True, exist_ok=True)
    with (destination / "workbook-decisions.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(lines[0]))
        writer.writeheader()
        writer.writerows(lines)
    (destination / "workbook-decisions.json").write_text(
        json.dumps(counts, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("previous")
    parser.add_argument("candidate")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    publish(args.root, args.previous, args.candidate, args.destination)

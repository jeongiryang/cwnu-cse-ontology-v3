"""Compare saved writer evidence against the original PDF cells for two-course questions."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path

from evaluation.audit_split.source_bank import cell, grid, norm


def read_programme(pages, address):
    page, table, row, subline = address
    cells = grid(pages[page]["tables"][table])
    columns = {norm(value): c for (r, c), value in cells.items() if not r}
    result = {}
    for target, heading in (("학수번호", "학수번호"), ("과목", "과목명"), ("편성학점", "학점"),
                            ("이수구분", "이수구분"), ("개설학과", "개설학과")):
        lines = cells[row, columns[heading]].splitlines()
        if len(lines) == 1 and heading in ("이수구분", "개설학과"):
            result[target] = cell(lines[0])
        else:
            result[target] = cell(lines[subline])
    return result


def read_offering(pages, addresses):
    values = [grid(pages[p]["tables"][t])[r, c] for p, t, r, c in addresses]
    code, title, credit, theory, practice = values
    return {"학수번호": cell(code), "과목": cell(title), "학점": int(credit),
            "이론시수": int(theory), "실기시수": int(practice)}


def answers(offering, reference):
    for name, expected in reference.items():
        actual = offering.get(name)
        if isinstance(expected, int):
            if actual is None or str(actual).strip() == "" or float(actual) != expected:
                return False
        elif norm(str(actual or "")) != norm(expected):
            return False
    return True


def check(row, pages):
    source = row.get("source_key") or []
    doc = row.get("packet") or {}
    if (row.get("category") == "규정·예외 적용" and len(source) == 3
            and all(isinstance(v, list) and len(v) == 4 for v in source[1:])):
        references = [read_programme(pages, location) for location in source[1:]]
        actual = doc.get("과정 교육과정표의 과목별 행", [])
        addresses = source[1:]
        group = "과정별 필수·선택"
    elif source and source[0] == "비교 대상 변경":
        addresses = row["cells"]
        if len(addresses) != 10:
            raise ValueError("Unrecognized course-cell references for " + row["id"])
        # Archived cell addresses are in page order, while the question preserves the student's order.
        offerings = [read_offering(pages, addresses[i:i + 5]) for i in (0, 5)]
        by_code = {norm(v["학수번호"]): v for v in offerings}
        order = [norm(code) for code in source[1:]]
        if len(by_code) != 2 or set(order) != set(by_code):
            raise ValueError("Different subjects in the sealed question and PDF")
        references = [by_code[code] for code in order]
        question = norm(row["question"])
        fields = {"학수번호", "과목"}
        if "학점" in question:
            fields.add("학점")
        if "이론" in question or "수업시수" in question:
            fields.add("이론시수")
        if "실기" in question or "수업시수" in question:
            fields.add("실기시수")
        references = [{k: v for k, v in item.items() if k in fields} for item in references]
        actual = []
        for item in doc.get("대화에 연결한 근거", []) + doc.get("요청 과목의 편성표 값", []):
            if item.get("학수번호"):
                actual.append(dict(item, 과목=item.get("과목") or item.get("과목명")))
        group = "대화에서 과목 변경"
    else:
        return None
    matched = all(any(answers(found, expected) for found in actual) for expected in references)
    return {"id": row["id"], "group": group, "original": row["original"], "build": row["candidate"],
            "question": row["question"], "primer": row.get("primer"), "cells": addresses,
            "reference": references, "observed": actual, "source_match": matched}


def audit(folder, source):
    with gzip.open(source, "rt", encoding="utf8") as handle:
        pages = {p["page"]: p for p in map(json.loads, handle)}
    counts = Counter()
    passed = Counter()
    target = folder / "course-source-cells.jsonl"
    staged = target.with_suffix(".pending")
    with staged.open("w", encoding="utf8") as output:
        for file in sorted(folder.glob("*-lookups.jsonl.gz")):
            with gzip.open(file, "rt", encoding="utf8") as handle:
                for row in map(json.loads, handle):
                    item = check(row, pages)
                    if item:
                        group = item["group"]
                        counts[group] += 1
                        passed[group] += int(item["source_match"])
                        output.write(json.dumps(item, ensure_ascii=False) + "\n")
    if counts != {"과정별 필수·선택": 96, "대화에서 과목 변경": 120}:
        raise ValueError(f"Missing questions or different sealed bank: {counts}")
    staged.replace(target)
    return {k: {"matched": passed[k], "total": n} for k, n in sorted(counts.items())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("pdf_cells", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.folder, args.pdf_cells), ensure_ascii=False))

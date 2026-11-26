"""Prepare post-capture diagnoses with the actual dialogue and a verified writer packet."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

from evaluation.campus_breadth.room_evidence import conversation
from evaluation.grounded_writer.review import references


def read(path):
    return json.loads(path.read_bytes())


def save(folder, name, rows, lines=False):
    if lines:
        text = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
    else:
        text = json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + "\n"
    path = folder / name
    raw = text.encode()
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("Different source for an existing post-capture diagnosis")
    else:
        temp = path.with_suffix(".pending")
        temp.write_bytes(raw)
        temp.replace(path)


def prepare(directories, evidence, output, scope=None):
    lookup = {}
    with gzip.open(evidence, "rb") as src:
        for line in src:
            item = json.loads(line)
            if item["key"] in lookup:
                raise ValueError("Duplicate replayed condition")
            lookup[item["key"]] = item
    updated_grades = read(scope / "judgments.json") if scope else {}
    updated_cases = {c["key"]: c for c in read(scope / "cases.json")} if scope else {}
    legacy = None
    selected, packets, rubrics, marks = [], [], [], {}
    for directory in directories:
        raw_grades = read(directory / "judgments.json")
        case_file = directory / "grading-cases.json"
        specs = read(case_file if case_file.exists() else directory / "cases.json")
        previous = {}
        parents = {k for c in specs for k in c.get("prior_keys", [])}
        with (directory / "responses.jsonl").open("rb") as src:
            for line, case in zip(src, specs, strict=True):
                row = json.loads(line)
                key = row["key"]
                if case["key"] != key:
                    raise ValueError("Rubric does not match the original question")
                if key in parents:
                    previous[key] = row
                ev = lookup.pop(key, None)
                if ev is None:
                    continue
                mark = updated_grades.get(key, raw_grades[key])
                signature = sha256((row.get("answer") or "").encode()).hexdigest()
                if ev["answer_sha256"] != signature or mark["answer_sha256"] != signature or ev["build"] != row["build"]:
                    raise ValueError("Evidence/grade belongs to a different capture")
                if mark["grade"] == "P":
                    continue
                spec = updated_cases.get(key, case)
                expected = spec.get("expected")
                rubric = [expected]
                if expected is None:
                    if legacy is None:
                        legacy = references()
                    expected = legacy[key]["after"]["current"]
                    rubric = legacy[key]["references"]
                try:
                    prior = conversation(row, previous)
                except ValueError:
                    if ev["match"]:
                        raise
                    prior = []
                dialog = [{"질문": p["question"], "실제 답변": p["answer"]} for p in prior]
                selected.append({**row, "primer": dialog})
                packets.append(ev)
                rubrics.append({"key": key, "expected": expected, "references": rubric, "pages": spec.get("pages")})
                marks[key] = mark
    if lookup:
        raise ValueError("Some replayed questions are outside the closed suites")
    output.mkdir(parents=True, exist_ok=True)
    save(output, "responses.jsonl", selected, lines=True)
    save(output, "evidence.jsonl", packets, lines=True)
    save(output, "cases.json", rubrics)
    save(output, "judgments.json", marks)
    return len(selected)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("directories", type=Path, nargs="+")
    p.add_argument("--scope", type=Path)
    print(prepare(**vars(p.parse_args())))

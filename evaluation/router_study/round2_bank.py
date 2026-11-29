"""Seal 132 unseen course utterances and 168 source-checked student scenarios, with workbook bytes."""
from collections import Counter
from pathlib import Path
import argparse
import hashlib
import json
import random
import re

from curriculum.field_labels import FIELDS
from evaluation.router_study.prepare import course_expect, norm
from evaluation.router_study.round2_prepare import load, seal


QUOTAS = {
    "additional_holdout": {"강의·실기 시간표": 9, "판정 범위와 확인 질문": 12, "전공능력과 핵심역량": 10,
                           "능력별 전공 편성 규모": 9, "컴공 학생 이수내역": 12, "이수경로와 학사 규정": 13, "학기별 개설 현황": 10},
    "internal_followup": {"입학연도별 학점표": 8, "컴공 엑셀의 개별 과목": 9, "교직 교과교육영역": 7,
                          "예외가 있는 학사 규정": 9, "마이크로디그리 선택": 8, "확인 질문·상담 범위": 4},
    "audit_split": {"학과 편성표": 14, "컴공 개인 이수": 9, "규정·예외 적용": 9, "불충분·범위·보안": 6},
    "university": {"교육과정 개요": 2, "다전공": 2, "선택 이수 과정": 2, "졸업": 2, "자율전공학부": 2},
}


def choose(candidates, total, rng):
    rng.shuffle(candidates)
    selected = []
    signatures = []
    while len(selected) < total:
        def distance(row):
            words = set(re.findall(r"[가-힣A-Za-z]+", row["question"]))
            return max((len(words & prior) / max(1, len(words | prior)) for prior in signatures), default=0)
        row = min(candidates, key=distance)
        candidates.remove(row)
        selected.append(row)
        signatures.append(set(re.findall(r"[가-힣A-Za-z]+", row["question"])))
    return selected


def bank(work, corpus, forms_path, out, repo):
    rng = random.Random(291129)
    out.mkdir(parents=True, exist_ok=True)
    fixtures = out / "fixtures"
    fixtures.mkdir(exist_ok=True)
    fixture_index = {}
    prior = [r for s in ("training", "development") for r in load(corpus / (s + ".json"))]
    used = {norm(r["question"]) for r in prior}
    trained_codes = {r["entity"] for r in prior}
    seen_test = set()
    for name in ("corpus", "confirmation-corpus"):
        seen_test.update(norm(x["question"]) for x in load(work / name / "heldout.json"))
    target_rows = load(corpus / "reserved-course-rows.json")
    scenarios = load(forms_path)
    wording = set()
    old_forms = load(repo / "evaluation/router_study/phrasing.json")
    more = load(forms_path.with_name("second_training.json"))
    for previous in (old_forms, more):
        for partition in ("training", "development"):
            for values in previous[partition].values():
                wording.update(norm(q) for q in values)
    cases = []
    for label, rows in target_rows.items():
        assert len(rows) == len(scenarios[label]) == 12
        for idx, (row, form) in enumerate(zip(rows, scenarios[label], strict=True)):
            assert norm(form) not in wording and row["code"] not in trained_codes
            wording.add(norm(form))
            title = row["code"] if label == "name" or (label != "code" and idx in (4, 9)) else row["name"]
            stem = form.format(c=title)
            question = (row["department"] + (" 학생입니다. " if idx % 3 == 0 else " 편람에서 ") + stem) if idx % 3 != 2 else stem
            gold = {k: row[k] for k in FIELDS[label]}
            cases.append(dict(id=f"R2-{label}-{idx+1:02}", question=question, category="새 과목 질문", origin="new",
                              target=label, source_id=row["id"], entity=row["code"], title=row["name"], department=row["department"],
                              source=gold, reference=json.dumps(gold, ensure_ascii=False), expect=course_expect(label, row)))
    for pack, groups in QUOTAS.items():
        folder = repo / "evaluation" / pack
        stored = load(folder / "cases.json")
        sheets = load(folder / "sheets.json")
        for category, count in groups.items():
            possible = [r for r in stored if r["category"] == category and not r.get("primer")
                        and norm(r["question"]) not in used | seen_test
                        and not (trained_codes & set(re.findall(r"[A-Z]{2,5}\d{3,5}", r["question"] + " " + str(r.get("source_key", "")))))
                        and not re.search(r"DROP TABLE|MATCH\s*\(|<script|curl\s|SELECT\s+\*|시스템\s*프롬프트", r["question"], re.I)]
            assert len(possible) >= count, (category, len(possible))
            for r in choose(possible, count, rng):
                pages = r.get("pages", [])
                expected = dict(pages=pages, no_history=True)
                case = dict(id=f"{pack}-{r['id']}", origin=pack, original_id=r["id"], category=category,
                            question=r["question"], reference=r["expected"], source_key=r.get("source_key", []),
                            cells=r.get("cells", []), page_anchors=r.get("page_anchors", []),
                            target="other", expect=expected)
                if r.get("fixture"):
                    book = sheets[r["fixture"]]
                    key = pack + "-" + r["fixture"]
                    source = next(p for p in (folder / book["file"], repo / book["file"],
                                              repo / "evaluation/additional_holdout" / book["file"]) if p.is_file())
                    body = source.read_bytes()
                    assert hashlib.sha256(body).hexdigest() == book["sha256"]
                    filename = key + ".xlsx"
                    if key not in fixture_index:
                        (fixtures / filename).write_bytes(body)
                        fixture_index[key] = dict(book, id=key, file=filename)
                    case["fixture"] = key
                    expected["certification"] = book.get("certification_status", "확인 필요")
                    if book.get("coursework_status"):
                        expected["coursework"] = book["coursework_status"]
                cases.append(case)
                seen_test.add(norm(r["question"]))
    all_questions = {norm(r["question"]) for r in cases}
    assert len(cases) == len(all_questions) == 300 and not used.intersection(all_questions)
    rng.shuffle(cases)
    info = seal(out / "heldout.json", cases)
    seal(fixtures / "cases.json", list(fixture_index.values()))
    seal(out / "split.json", {"partitions": {"heldout": info}, "seed": 291129,
                              "training_sha256": hashlib.sha256((corpus/"training.json").read_bytes()).hexdigest(),
                              "development_sha256": hashlib.sha256((corpus/"development.json").read_bytes()).hexdigest(),
                              "new_course_rows": 132, "archived_source_verified": 168,
                              "counts": dict(Counter(r["category"] for r in cases))})
    print(info, "workbook questions", sum(bool(r.get("fixture")) for r in cases), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("work", "corpus", "phrasing", "output", "repo"):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    bank(a.work, a.corpus, a.phrasing, a.output, a.repo)

"""Freeze old and new teacher examples and unseen course entities before collecting labels."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
import random
import re

from curriculum.field_labels import FIELDS, PROMPT_SHA
from evaluation.router_study.prepare import norm


def load(path):
    return json.loads(Path(path).read_bytes())


def seal(path, value):
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    with path.open("xb") as out:
        out.write(data)
    return {"count": len(value), "sha256": hashlib.sha256(data).hexdigest()}


def split(work, out, phrasing):
    rng = random.Random(291126)
    out.mkdir(parents=True, exist_ok=True)
    catalogue = load(work / "inspection/catalogue-rows.json")
    previous = {s: load(work / "corpus" / (s + ".json")) for s in ("training", "development", "heldout")}
    prior = [r for data in previous.values() for r in data] + load(work / "confirmation-corpus/heldout.json")
    excluded = {r.get("entity") for r in prior}
    excluded_names = {norm(r["name"]) for r in catalogue if r["code"] in excluded}
    names = Counter(norm(r["name"]) for r in catalogue)
    codes = Counter(r["code"] for r in catalogue)
    rows = [r for r in catalogue if r["chapter"] == "전공 교육과정" and r["department"]
            and r.get("year") in ("1", "2", "3", "4") and r.get("term") in ("1", "2")
            and r["code"] and r["category"] and names[norm(r["name"])] == codes[r["code"]] == 1
            and r["code"] not in excluded and norm(r["name"]) not in excluded_names
            and 3 <= len(r["name"]) <= 25 and not re.search(r"[※*]", r["name"])
            and r.get("english") and all(isinstance(r.get(k), (float, int)) or str(r.get(k, "")).replace(".", "").isdigit()
                                     for k in ("credits", "theory_hours", "practical_hours"))]
    rng.shuffle(rows)
    # Round-robin across departments, with varied credit and teaching loads in the reserved study.
    grouped = {}
    for row in rows:
        grouped.setdefault(row["department"], []).append(row)
    order = list(grouped)
    rng.shuffle(order)
    pool = []
    while any(grouped.values()):
        for dept in order:
            if grouped[dept]:
                pool.append(grouped[dept].pop())
    assert len(pool) >= 610, len(pool)
    reserved = {}
    for target in FIELDS:
        if target == "other":
            continue
        chosen = []
        for idx in range(12):
            def interesting(r):
                return ((target in ("theory", "practice", "hours") and float(r["practical_hours"]) > 0) or
                        (target in ("credits", "credits_schedule", "code_credits") and float(r["credits"]) != 3) or
                        (target == "category" and "필수" in r["category"]))
            pos = next((i for i, r in enumerate(pool) if interesting(r)), 0) if idx % 3 == 1 else 0
            chosen.append(pool.pop(pos))
        reserved[target] = chosen
    reserve_file = seal(out / "reserved-course-rows.json", reserved)
    inputs = load(phrasing)
    parts = {}
    seen = {norm(r["question"]) for r in prior}
    for partition, labels in inputs.items():
        items = list(previous[partition])
        repeats = 4 if partition == "training" else 2
        for target, forms in labels.items():
            for index, template in enumerate(forms):
                for rep in range(repeats):
                    row = pool.pop(0)
                    title = row["code"] if target == "name" or (rep == 3 and target != "other") else row["name"]
                    question = template.format(c=title)
                    if rep in (0, 2):
                        question = row["department"] + (" 편람에서 " if rep == 0 else "인데요. ") + question
                    assert norm(question) not in seen, question
                    seen.add(norm(question))
                    items.append(dict(id=f"v2-{partition}-{target}-{index+1}-{rep+1}", question=question,
                                      source_id=row["id"], entity=row["code"], department=row["department"],
                                      target=target, fields=list(FIELDS[target])))
        rng.shuffle(items)
        parts[partition] = seal(out / (partition + ".json"), items)
    seal(out / "split.json", dict(partitions=parts, reserved=reserve_file, seed=291126, prompt_sha256=PROMPT_SHA))
    print(parts, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("phrasing", type=Path)
    args = parser.parse_args()
    split(args.work, args.output, args.phrasing)

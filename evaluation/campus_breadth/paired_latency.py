"""Match closed first attempts and measure which timed stage changed on each question."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

from evaluation.university.report import distribution


def read(path):
    return json.loads(path.read_bytes())


def collect(directories, build, scope_grades, *, timing_only=False):
    if timing_only and scope_grades:
        raise ValueError("Timing replays cannot inherit grades from earlier answers")
    entries = {}
    replacements = read(scope_grades) if scope_grades else {}
    for directory in directories:
        marks = {} if timing_only else read(directory / "judgments.json")
        sheets = {}
        book_log = directory / "workbooks.jsonl"
        if book_log.exists():
            for line in book_log.read_bytes().splitlines():
                book = json.loads(line)
                if book.get("sha256") and "form" in book:
                    sheets[book["id"]] = (book["sha256"], book["form"])
        if (directory / "sheets.json").exists():
            for key, book in read(directory / "sheets.json").items():
                bound = (book["sha256"], book["form"])
                if key in sheets and sheets[key] != bound:
                    raise ValueError("Different uploaded file or form")
                sheets[key] = bound
        seen = set()
        with (directory / "responses.jsonl").open("rb") as source:
            for line in source:
                row = json.loads(line)
                key = row["key"]
                mark = {} if timing_only else replacements.get(key, marks[key])
                digest = sha256((row.get("answer") or "").encode()).hexdigest()
                if key in entries or row["build"] != build or (not timing_only and mark["answer_sha256"] != digest):
                    raise ValueError("Repeated question, different release or stale grade")
                when = {}
                for field in ("first_s", "done_s"):
                    val = row.get(field)
                    if val is not None and (not isfinite(val) or val < 0):
                        raise ValueError("Invalid measured request time")
                    when[field] = val
                fixture = row.get("fixture")
                if fixture and fixture not in sheets:
                    raise ValueError("Unverified paired workbook " + fixture)
                trace = row.get("trace") or {}
                entries[key] = {"id": row["id"], "question": row["question"], "primer": row.get("primer"),
                                "prior_keys": row.get("prior_keys", []), "fixture": fixture,
                                "workbook": sheets.get(fixture), "grade": mark.get("grade"),
                                "answer_sha256": digest, "answer": row.get("answer"), "done": row.get("done"),
                                "timings": row.get("timings") or {}, "writer": (row.get("writer") or {}).get("model"),
                                "routes": row.get("routes") or trace.get("routes", []),
                                "grade_evidence": {k: mark[k] for k in ("reason", "stage", "cause", "stage_method") if mark.get(k)},
                                "source_pages": row.get("source_pages"), "interview_refs": row.get("interview_refs"),
                                "executed_cypher": trace.get("executed_cypher"), **when}
                seen.add(key)
        if not timing_only and seen != set(marks):
            raise ValueError("Not all captured answers have grades")
    if not replacements.keys() <= entries.keys():
        raise ValueError("Unrelated scope judgments")
    return entries


def stages(row, field):
    t = row["timings"]
    if not row["done"] or row[field] is None:
        return {}
    basic = ("intent_ms", "cypher_ms", "db_ms", "answer_first_ms")
    if any(t.get(k) is None for k in basic):
        return {}
    observed = {"intent_including_context": t["intent_ms"], "cypher_generation": t["cypher_ms"],
                "graph_read": t["db_ms"], "writer_to_first": t["answer_first_ms"]}
    if field == "done_s":
        if t.get("answer_ms") is None:
            return {}
        observed["writer_after_first"] = t["answer_ms"] - t["answer_first_ms"]
    # Nested queue/context/generated-query timings are kept in the raw trace. Adding
    # them to their parent stage would count time twice. Keep signed unmeasured time.
    observed["unattributed"] = row[field] * 1000 - sum(observed.values())
    return observed


def summary(arm):
    grades = [r["grade"] for r in arm.values() if r["grade"] is not None]
    if grades and len(grades) != len(arm):
        raise ValueError("Cannot combine graded first attempts and ungraded timing replays")
    return {"n": len(arm), "full": grades.count("P") if grades else None,
            **{f: distribution([r[f] for r in arm.values()]) for f in ("first_s", "done_s")}}


def student_times(rows):
    # An error ends the HTTP request but doesn't complete the student's answer.
    errors = [r for r in rows.values() if not r["done"]]
    counts = {"attempts": len(rows), "finished": len(rows) - len(errors),
              "ended_without_completion": len(errors), "no_first_text": sum(r["first_s"] is None for r in rows.values()),
              "time_to_error_s": distribution([r["done_s"] for r in errors])}
    observed = {k: {**r, "done_s": r["done_s"] if r["done"] else None} for k, r in rows.items()}
    return observed, counts


def verified_student_times(directories, build, reported, *, candidate):
    rows = collect(directories, build, None, timing_only=True)
    terminal = summary(rows)
    keys = ("n", "first_s", "done_s")
    if any(terminal[k] != reported[k] for k in keys):
        raise ValueError("Streaming times differ from the closed first attempts")
    if any(r["done"] and (r["first_s"] is None or r["done_s"] is None) for r in rows.values()):
        raise ValueError("A completed answer has a missing timestamp")
    visible, outcomes = student_times(rows)
    if candidate and outcomes["ended_without_completion"]:
        raise ValueError("A candidate answer did not complete")
    if not outcomes["finished"]:
        raise ValueError("No completed reference answers to time")
    return {**summary(visible), "full": reported.get("full")}, outcomes


def compare(before, after, left, right, out):
    if set(before) != set(after) or not before:
        raise ValueError("Need both complete matched sets")
    arms = {left: summary(before), right: summary(after)}
    tail_increases = {f: Counter() for f in ("first_s", "done_s")}
    paired = Counter()
    out.parent.mkdir(parents=True, exist_ok=True)
    pending = out.with_suffix(".pending")
    with pending.open("wb") as fd, gzip.GzipFile(filename="", fileobj=fd, mode="wb", mtime=0) as target:
        for key, b in after.items():
            a = before[key]
            if any(a[k] != b[k] for k in ("id", "question", "fixture", "workbook", "primer", "prior_keys")):
                raise ValueError("Changed question, workbook, prior dialogue or form")
            row = {k: b[k] for k in ("id", "question", "fixture", "prior_keys")}
            row.update(key=key, left=left, right=right)
            for field in tail_increases:
                old, new = stages(a, field), stages(b, field)
                both = a[field] is not None and b[field] is not None
                delta = b[field] - a[field] if both else None
                tail = b[field] is not None and b[field] >= arms[right][field]["p95"]
                changes = {k: round(new[k] - old[k], 3) for k in new} if old and new else {}
                largest = max(changes, key=changes.get) if changes and delta is not None and delta > 0 else None
                if largest is not None and changes[largest] <= 0:
                    largest = None
                row[field] = {"before_s": a[field], "after_s": b[field], "delta_s": None if delta is None else round(delta, 6),
                              "stage_deltas_ms": changes, "largest_increase": largest, "in_after_p95_tail": tail}
                paired[field] += bool(changes)
                if tail and delta is not None and delta > 0:
                    tail_increases[field][largest or "unmeasured"] += 1
            for label, original in (("before", a), ("after", b)):
                row[label] = {k: original[k] for k in ("grade", "answer_sha256", "writer", "routes", "timings")}
                if b["grade"] != "P" or not b["done"] or any(row[f]["in_after_p95_tail"] for f in tail_increases):
                    row[label].update({k: original[k] for k in ("answer", "grade_evidence", "source_pages",
                                                               "interview_refs", "executed_cypher")})
            target.write((json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    if out.exists() and out.read_bytes() != pending.read_bytes():
        raise ValueError("Paired evidence differs from previous report")
    pending.replace(out)
    return {"arms": arms, "paired_stage_measurements": dict(paired),
            "slower_than_before_in_after_p95_tail": {f: dict(c) for f, c in tail_increases.items()}}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for side in ("left", "right"):
        p.add_argument("--" + side, required=True)
        p.add_argument("--" + side + "-runs", type=Path, required=True, nargs="+")
        p.add_argument("--" + side + "-scope", type=Path)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(compare(collect(a.left_runs, a.left, a.left_scope), collect(a.right_runs, a.right, a.right_scope),
                             a.left, a.right, a.output), ensure_ascii=False))

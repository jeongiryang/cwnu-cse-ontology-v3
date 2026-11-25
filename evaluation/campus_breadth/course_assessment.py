"""Prepare blind readers and bind the extra course checks to their captured answers."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import median

from evaluation.campus_breadth.history_status import finding, unresolved
from evaluation.campus_breadth.course_replay import room_history, run_name
from evaluation.qa_ledger import current


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    temp = path.with_suffix(".pending")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    temp.replace(path)


def prepare(bank, directory):
    proof = read(directory / "complete.json")
    responses = (directory / "first-responses.jsonl").read_bytes()
    if (sha256(responses).hexdigest() != proof["responses_sha256"]
            or sha256(bank.read_bytes()).hexdigest() != proof["inputs_sha256"]):
        raise ValueError("Course inputs or first responses changed")
    source = read(bank)
    rows = [json.loads(line) for line in responses.splitlines()]
    expected = [(scene, n, code, q) for scene, turns in source.items()
                for n, (code, q, *_) in enumerate(turns,1)]
    for first, second in zip(rows, rows[1:]):
        if datetime.fromisoformat(second["started_utc"]) < datetime.fromisoformat(first["finished_utc"]):
            raise ValueError("Overlapping course test requests")
    for build in proof["builds"]:
        arm = directory / build
        arm.mkdir(exist_ok=True)
        selected = [r for r in rows if r["build"] == build]
        if [(r["scene"],r["turn"],r["key"],r["question"]) for r in selected] != expected:
            raise ValueError("Course questions or their preceding turns differ")
        cases = []
        with (arm / "responses.jsonl").open("w",encoding="utf8") as out:
            for r in room_history(selected):
                case = source[r["scene"]][r["turn"] - 1]
                cases.append({**{k:r[k] for k in ("key","id","question","primer","fixture")},"expected":case[2],"references":case[3]})
                out.write(json.dumps(r,ensure_ascii=False,separators=(",",":")) + "\n")
        write(arm / "cases.json",cases)
        write(arm / "run-info.json",{"environment":"development","build":build,"inputs_sha256":proof["inputs_sha256"],
                                     "responses_sha256":proof["responses_sha256"],"edition":proof["edition"]})


def archive_graded_rooms(db, directory):
    proof = read(directory / "complete.json")
    for build in proof["builds"]:
        arm = directory / build
        label = run_name(proof["inputs_sha256"], build)
        current(db, arm, label)
        notes = arm / "source-review.json"
        if notes.exists():
            source_review = read(notes)
            unresolved(read(arm / "findings.json"), source_review)
            for item in source_review["items"]:
                position, = db.execute("SELECT position FROM attempts WHERE run=? AND condition_key=?",
                                       (label, item["key"])).fetchone()
                db.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
                           (label, position, "source-review", "P", item["reference"] + " · " + item["reason"],
                            item["answer_sha256"]))


def time_stats(rows, key):
    values=sorted(r[key] for r in rows if r.get(key) is not None and (key!="done_s" or r["done"]))
    if not values:return {"n":0,"median":None,"p95":None}
    return {"n":len(values),"median":median(values),"p95":values[ceil(.95*len(values))-1]}


def summarize(directory):
    complete = read(directory / "complete.json")
    summary = {}
    for build in complete["builds"]:
        arm = directory / build
        grades = read(arm / "judgments.json")
        rows = [json.loads(l) for l in (arm / "responses.jsonl").read_bytes().splitlines()]
        if set(grades)!={r["key"] for r in rows}:
            raise ValueError("Missing course answer assessments")
        findings=[]
        for row in rows:
            mark=grades[row["key"]]
            if mark["answer_sha256"]!=sha256(row["answer"].encode()).hexdigest():
                raise ValueError("Reader assessment belongs to another answer")
            issue=finding("course-holdout",row,mark)
            if issue:findings.append(issue)
        report={"build":build,"items":findings,"functional":[r["key"] for r in rows if r.get("verification_error")]}
        write(arm / "findings.json",report)
        notes=arm / "source-review.json"
        pending=unresolved(report,read(notes) if notes.exists() else None)
        summary[build]={"n":len(rows),"full":sum(m["grade"]=="P" for m in grades.values()),"unresolved":pending,
                        "first_s":time_stats(rows,"first_s"),"done_s":time_stats(rows,"done_s")}
    write(directory/"metrics.json",{"inputs_sha256":complete["inputs_sha256"],"responses_sha256":complete["responses_sha256"],"arms":summary})
    return summary


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=["prepare","summary","check"])
    ap.add_argument("folder",type=Path)
    ap.add_argument("--bank",type=Path)
    ap.add_argument("--build")
    args=ap.parse_args()
    if args.mode=="prepare":prepare(args.bank,args.folder)
    else:
        arms=summarize(args.folder)
        if args.mode=="check" and arms[args.build]["unresolved"]:raise SystemExit(3)

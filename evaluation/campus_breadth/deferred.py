"""Keep the earlier, unissued independent bank behind historical qualification."""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
import subprocess

from evaluation.audit_split.capture import records
from evaluation.campus_breadth.campaign import immutable
from evaluation.history_replay.reconcile import inventory, read
from evaluation.qa_ledger import SCHEMA, current


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def record(root, assets, pid):
    proc = Path("/proc") / str(pid)
    args = [os.fsdecode(v) for v in (proc / "cmdline").read_bytes().split(b"\0") if v]
    if len(args) != 8 or Path(args[0]).name != "bash" or Path(args[2]).resolve() != root.resolve():
        raise ValueError("Unexpected pending study")
    earlier, later = args[3:5]
    script = root / ("unseen-extra-" + later) / "after-paired-qualification.sh"
    if Path(args[1]).resolve() != script.resolve():
        raise ValueError("Unexpected waiting command")
    releases = [Path(a).resolve() for a in args[5:]]
    builds = [earlier, later, *[p.name for p in releases]]
    if (not all(re.fullmatch("[0-9a-f]{40}", b) for b in builds)
            or any(p.parent != (root / "releases").resolve() or not p.is_dir() for p in releases)):
        raise ValueError("Unpinned earlier study")
    for build in (earlier, later):
        for name in ("responses.jsonl", "issued.jsonl"):
            path = root / ("unseen-extra-" + build) / name
            if path.exists() and path.stat().st_size:
                raise ValueError("Earlier study has already issued questions")
    source = releases[0] / "evaluation/university/unseen-replacements.json"
    pinned = Path(__file__).resolve().parents[1] / "university/unseen-replacements.json"
    if digest(source) != digest(pinned):
        raise ValueError("Earlier bank differs from the frozen source")
    cases = read(source)
    existing, _ = inventory()
    known = {c["question"] for c in existing.values()} | {c["question"] for c in read(assets / "cases.json")}
    if (not cases or any(c["primer"] or c["fixture"] or c["question"] in known for c in cases)
            or len({c["question"] for c in cases}) != len(cases)):
        raise ValueError("Earlier bank has a different student condition")
    environment = dict(a.split(b"=", 1) for a in (proc / "environ").read_bytes().split(b"\0") if b"=" in a)
    keep = ("PYTHON", "V3_NEO4J_CONFIG", "V3_UNIVERSITY_GRAPH", "V3_DISTILLED_PLANNER")
    out = assets / "deferred-unseen"
    out.mkdir(exist_ok=True, mode=0o700)
    immutable(out / "original.json", {
        "earlier_builds": [earlier, later], "releases": [p.name for p in releases],
        "script_sha256": digest(script), "bank_sha256": digest(source), "n": len(cases),
        "environment": {k: os.fsdecode(environment[os.fsencode(k)]) for k in keep},
    })
    bank = out / "bank"
    bank.mkdir(exist_ok=True)
    for name, data in (("cases.json", source.read_bytes()), ("sheets.json", b"{}\n")):
        path = bank / name
        if path.exists() and path.read_bytes() != data:
            raise ValueError("Changed deferred bank file")
        if not path.exists():
            pending = path.with_suffix(".pending")
            pending.write_bytes(data)
            pending.replace(path)
    immutable(bank / "manifest.json", {
        "count": len(cases), "cases_sha256": digest(source), "sheets_sha256": digest(bank / "sheets.json"),
    })


def finish(root, assets):
    out = assets / "deferred-unseen"
    spec = read(out / "original.json")
    earlier, later = spec["earlier_builds"]
    script = root / ("unseen-extra-" + later) / "after-paired-qualification.sh"
    releases = [root / "releases" / b for b in spec["releases"]]
    source = releases[0] / "evaluation/university/unseen-replacements.json"
    if digest(script) != spec["script_sha256"] or digest(source) != spec["bank_sha256"]:
        raise ValueError("Changed earlier independent study")
    cases = read(source)
    closed = out / "closed.json"
    ledger = out / "earlier-results.sqlite3"
    if closed.exists():
        prior = read(closed)
        with closing(sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Invalid earlier independent ledger")
            for build in (earlier, later):
                directory = root / ("unseen-extra-" + build)
                count = db.execute("SELECT count(*) FROM reviews WHERE run=? AND reader='final'",
                                   ("earlier-independent-" + build,)).fetchone()[0]
                if (count != len(cases) or prior[build]["n"] != count
                        or prior[build]["response_sha256"] != digest(directory / "responses.jsonl")
                        or prior[build]["judgments_sha256"] != digest(directory / "judgments.json")):
                    raise ValueError("Changed completed independent records")
        return
    else:
        with (out / "run.log").open("ab") as log:
            subprocess.run(["/usr/bin/bash", str(script), str(root), earlier, later, *map(str, releases)],
                           env={**os.environ, **spec["environment"]}, stdout=log, stderr=subprocess.STDOUT, check=True)
    receipts = {}
    with closing(sqlite3.connect(ledger)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA)
        for build in (earlier, later):
            directory = root / ("unseen-extra-" + build)
            log = directory / "responses.jsonl"
            answers = records(log)
            judgments = directory / "judgments.json"
            if len(answers) != spec["n"] or len(read(judgments)) != len(cases):
                raise ValueError("Earlier independent results are incomplete")
            for case, row in zip(cases, answers, strict=True):
                if row["build"] != build or any(case[k] != row[k] for k in ("key", "question", "fixture", "primer")):
                    raise ValueError("Different earlier independent condition")
            current(db, directory, "earlier-independent-" + build)
            receipts[build] = {"n": len(answers), "response_sha256": digest(log), "judgments_sha256": digest(judgments)}
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Invalid earlier study ledger")
    immutable(closed, receipts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("record", "finish"):
        command = commands.add_parser(name)
        command.add_argument("root", type=Path)
        command.add_argument("assets", type=Path)
        if name == "record":
            command.add_argument("pid", type=int)
    args = vars(parser.parse_args())
    action = args.pop("command")
    (record if action == "record" else finish)(**args)

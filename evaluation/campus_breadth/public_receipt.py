"""Preserve the final public checks and receive the completed study on the workstation."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory, mkdtemp
from time import sleep

from evaluation.additional_holdout.verify_promotion import verify
from evaluation.campus_breadth.delivery import digest, merge, notice, receive_histories, receive_independent
from evaluation.history_replay.graded_history import delivered
from evaluation.internal_followup.receive import REMOTE, WATCH, WSL, receive
from evaluation.qa_ledger import SCHEMA, current
from ops.demo.student_site import quick_origin


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    temp = path.with_suffix(".pending")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    temp.replace(path)


def store(state, run):
    report = read(state / "qualified.json")
    smoke = read(run / "public-check.json")
    build = report["build"]
    checks = smoke["checks"]
    if (smoke["build"] != build or len(checks) != 2
            or {r["coursework_status"] for r in checks} != {"충족", "미충족"}
            or any(r["certification"] != "확인 필요" for r in checks)):
        raise ValueError("Public verification does not match the measured build")
    report.update(url=smoke["url"], verified_utc=datetime.now(timezone.utc).isoformat(),
                  checks=smoke["checks"], attempt=run.name)
    if smoke.get("api_origin"):report["api_origin"]=smoke["api_origin"]
    if smoke.get("chat_transport"):report["chat_transport"]=smoke["chat_transport"]
    folder = state / "published" / build
    folder.mkdir(parents=True, exist_ok=True)
    write(folder / "report.json", report)
    database = folder / "public-qa.sqlite3"
    source = (state / "public-evaluation.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source, uri=True)) as src:
        rows = src.execute(
            "SELECT case_id,question,answer FROM attempts WHERE run=? AND build=? AND outcome='done'",
            (f"demo-{run.name}-public", build),
        ).fetchall()
        if len(rows) != 2 or set(rows) != {(r["id"], r["question"], r["answer"]) for r in checks}:
            raise ValueError("Public answers differ from the archived streams")
        pending = database.with_suffix(".pending")
        with closing(sqlite3.connect(pending)) as dst:
            src.backup(dst)
            if "observed_courses" in report:
                from evaluation.campus_breadth.course_assessment import archive_graded_rooms, prepare
                assets = state.parent / "audit-split-paired/campus-breadth"
                source = Path((assets / "observed-course-source").read_text().strip())
                previous = (assets / "paired-public-baseline").read_text().strip()
                measured = source / ("holdout-" + previous + "-" + build)
                prepare(source / "heldout-course-inputs.json", measured)
                with dst:
                    archive_graded_rooms(dst, measured)
            if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Invalid public evaluation ledger")
        pending.replace(database)
    members = {name: digest(folder / name) for name in ("report.json", database.name)}
    write(folder.parent / "delivery.json", {
        "build": build, "url": smoke["url"], "evidence_sha256": report["evidence_sha256"], "members": members,
    })


def receive_public(destination, ledger):
    receive(destination, ledger)
    original = destination / "internal-report"
    for i, build in enumerate(read(original / "contents.json")["builds"]):
        delivered(destination, original, i, original / "historical-transitions" / build)
    receive_histories(destination, ledger)
    receive_independent(destination, ledger)
    remote = REMOTE.removesuffix("audit-split-paired/") + "public-rollout/published"
    proof = notice(WATCH, remote)
    build = proof["build"]
    if not re.fullmatch("[0-9a-f]{40}", build) or set(proof["members"]) != {"report.json", "public-qa.sqlite3"}:
        raise ValueError("Unexpected public receipt")
    folder = destination / ("public-" + build[:12])
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as td:
        for name, sha in proof["members"].items():
            target = folder / name
            if target.exists() and digest(target) == sha:
                continue
            tmp = Path(td) / name
            wsl_path = "/mnt/" + tmp.drive[0].lower() + tmp.as_posix()[2:]
            subprocess.run([*WSL, "scp", "-q", "-o", "BatchMode=yes", f"DSW:{remote}/{build}/{name}", wsl_path], check=True)
            if digest(tmp) != sha:
                raise ValueError("Incomplete public receipt download")
            tmp.replace(target)
    report = read(folder / "report.json")
    if any(report[k] != proof[k] for k in ("url", "build", "evidence_sha256")):
        raise ValueError("Public report and receipt differ")
    merge(folder / "public-qa.sqlite3", ledger)
    if not (folder / "verified-from-workstation.json").is_file():
        address = report["url"]
        if quick_origin(address):
            script = """from pathlib import Path
import json,sys
state=Path.home()/sys.argv[1]
assert (state/'enabled').is_file()
print(json.dumps((state/'url').read_text().strip()))
"""
            active = notice(script, REMOTE.removesuffix("audit-split-paired/") + "public-rollout/cloudflare")
            address = quick_origin(active)
            if not address:
                raise ValueError("Missing verified Cloudflare hostname")
        attempt = Path(mkdtemp(prefix="external-", dir=folder))
        try:
            exam = Path(__file__).resolve().parents[1] / "additional_holdout"
            verify(address, build, exam, attempt / "result.json", browser=True, archive=attempt,api_origin=report.get("api_origin"))
        finally:
            if (attempt / "responses.jsonl").exists() or (attempt / "workbooks.jsonl").exists():
                with closing(sqlite3.connect(ledger, timeout=90)) as db, db:
                    db.executescript(SCHEMA)
                    current(db, attempt, f"public-workstation-{build}-{attempt.name}")
        write(folder / "verified-from-workstation.json", read(attempt / "result.json"))
    write(folder / "delivery.json", proof)
    print("Public student stream and workbook checks verified", folder, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    archive = actions.add_parser("store")
    archive.add_argument("state", type=Path)
    archive.add_argument("run", type=Path)
    download = actions.add_parser("receive")
    download.add_argument("destination", type=Path)
    download.add_argument("ledger", type=Path)
    args = parser.parse_args()
    if args.action == "store":
        store(args.state, args.run)
    else:
        import httpx
        while True:
            try:
                receive_public(args.destination.resolve(), args.ledger.resolve())
                break
            except subprocess.CalledProcessError as exc:
                if exc.returncode != 255:
                    raise
            except httpx.TransportError:
                pass
            print("Reconnecting for the completion receipt.", flush=True)
            sleep(45)

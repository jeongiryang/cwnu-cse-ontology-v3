"""Verify and archive a frozen model replay on the same GPUs as the corrected release."""
import argparse
from contextlib import closing
import csv
from datetime import datetime, timezone
import gzip
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

import httpx

from evaluation.additional_holdout.report import pairs, sealed
from evaluation.qa_ledger import SCHEMA, current
from ops.demo.resident_writer import MODEL, warm


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def layout(profile):
    return {name: (info["gpus"], info["cpu_list"]) for name, info in profile["models"].items()}


def import_first_capture(root, assets, build):
    source = assets / ("closed-input-capture-" + build)
    receipt = read(source / "receipt.json")
    if receipt["build"] != build or receipt["concurrency"] != 1 or receipt["total"] != 6207:
        raise ValueError("Invalid first-capture receipt")
    frozen = "a38889cbee4aa19a17962972451c120c8fde25df"
    sealed(root, frozen, build, retest=True, include_internal=True)
    start, end = (read(source / name) for name in ("start.json", "end.json"))
    if layout(start) != layout(end) or start["writer"] != end["writer"] or start["writer"] != MODEL:
        raise ValueError("The first requests did not share the recorded placement")
    first = datetime.fromisoformat(start["utc"])
    last = datetime.fromisoformat(end["utc"])

    def check_clock(file, field):
        with file.open("rb") as records:
            for line in records:
                clock = datetime.fromisoformat(json.loads(line)[field])
                if clock < first or clock > last:
                    raise ValueError("A student request is outside the measured hardware interval: " + str(file))

    lanes = {}
    for _, (_, directory), size in pairs(root, frozen, build, retest=True, include_internal=True):
        replies = directory / "responses.jsonl"
        lanes[directory.name] = {"rows": size, "response_sha256": digest(replies)}
        check_clock(directory / "issued.jsonl", "issued_utc")
        check_clock(replies, "recorded_utc")
    if lanes != receipt["lanes"]:
        raise ValueError("The first-capture lane digests differ")
    timing = read(assets.parent / ("single-user-retest-" + build + ".json"))
    if timing["missing_timing"] or timing["overlapping_requests"]:
        raise ValueError("The first capture did not meet the single-user timing conditions")
    destination = assets / "runs" / build / "timing-hardware"
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("start.json", "end.json"):
        src, dst = source / name, destination / name
        if dst.exists():
            if dst.read_bytes() != src.read_bytes():
                raise ValueError("A different hardware profile already exists: " + str(dst))
            continue
        pending = dst.with_suffix(".pending")
        pending.write_bytes(src.read_bytes())
        pending.replace(dst)


def profile(destination, boundary):
    definition = read(boundary)["isolated_hardware"]
    with httpx.Client(base_url="http://127.0.0.1:18986", timeout=100, trust_env=False) as client:
        warm(client)
    def gpu_rows(option):
        output = subprocess.check_output(["nvidia-smi", option, "--format=csv,noheader,nounits"], text=True)
        return list(csv.reader(output.splitlines(), skipinitialspace=True))
    indices = {gpu: int(index) for index, gpu in gpu_rows("--query-gpu=index,uuid")}
    allocations = gpu_rows("--query-compute-apps=gpu_uuid,pid,used_memory")
    observed = {}
    for name, expected in definition["models"].items():
        unit = expected["unit"]
        props = subprocess.check_output(["systemctl", "--user", "show", unit, "-p", "ControlGroup", "-p", "MainPID"], text=True)
        unit_data = dict(line.split("=", 1) for line in props.splitlines())
        group = Path("/sys/fs/cgroup") / unit_data["ControlGroup"].lstrip("/")
        if not unit_data["ControlGroup"] or int(unit_data["MainPID"]) < 1:
            raise RuntimeError("Model service is unavailable: " + unit)
        pids = {pid for file in group.rglob("cgroup.procs") for pid in file.read_text().split()}
        used = [{"device": indices[gpu], "pid": int(pid), "mib": int(mem)} for gpu, pid, mem in allocations if pid in pids]
        devices = sorted({item["device"] for item in used})
        env = name.split("_", 1)[0]
        if not devices or not set(devices) <= set(definition[env + "_gpus"]):
            raise RuntimeError("A model is missing or has left its assigned GPU partition: " + unit)
        status = (Path("/proc") / unit_data["MainPID"] / "status").read_text().splitlines()
        cpus = next(line.split()[-1] for line in status if line.startswith("Cpus_allowed_list:"))
        observed[name] = {"unit": unit, "gpus": devices, "allocations": used, "cpu_list": cpus}
    result = {"utc": datetime.now(timezone.utc).isoformat(), "writer": MODEL, "models": observed}
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if layout(read(destination)) != layout(result):
            raise ValueError("Different device placement while resuming a single-user capture")
        return
    temporary = destination.with_suffix(".pending")
    temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    temporary.replace(destination)


def check_boundary(root, assets):
    boundary = read(assets / "isolation-boundary.json")
    key_file = assets / "isolation-boundary-keys.json.gz"
    if digest(key_file) != boundary["keys_sha256"]:
        raise ValueError("Changed hardware boundary key list")
    arms = json.loads(gzip.decompress(key_file.read_bytes()))
    common = []
    for build, lanes in boundary["lane_prefixes"].items():
        seen = set()
        for prefix, spec in lanes.items():
            with (root / (prefix + "-" + build) / "responses.jsonl").open("rb") as source:
                rows = [next(source) for _ in range(spec["rows"])]
            bound = [json.loads(line)["key"] for line in rows]
            if sha256(b"".join(rows)).hexdigest() != spec["prefix_sha256"] or bound != arms[build][prefix]:
                raise ValueError("Captured first attempts differ from the hardware boundary")
            seen.update(bound)
        common.append(seen)
    if (len(common) != 2 or common[0] != common[1] or len(common[0]) != boundary["common_before"]
            or boundary["straddling_keys"] or boundary["unfinished_issued_requests"]):
        raise ValueError("The hardware transition bisected a student condition")
    return boundary


def seal(root, assets, build):
    boundary = check_boundary(root, assets)
    target = assets / ("isolated-timing-" + build)
    before, after = (read(target / name) for name in ("start.json", "end.json"))
    if layout(before) != layout(after):
        raise ValueError("The GPU placement changed during the reference timing replay")
    sealed(root, build, build, retest=True, include_internal=True)
    elapsed = read(assets.parent / ("single-user-retest-" + build + ".json"))
    if elapsed["missing_timing"] or elapsed["overlapping_requests"]:
        raise ValueError("Overlapping or missing single-user timing")
    lanes = {}
    with TemporaryDirectory(dir=target) as temp:
        db_file = Path(temp) / "observations.sqlite3"
        with closing(sqlite3.connect(db_file)) as db, db:
            db.executescript(SCHEMA)
            for _, (_, run), size in pairs(root, build, build, retest=True, include_internal=True):
                current(db, run, "isolated-timing/" + run.name)
                lanes[run.name] = {"size": size, "responses_sha256": digest(run / "responses.jsonl")}
                if db.execute("SELECT count(*) FROM attempts WHERE run=?", ("isolated-timing/" + run.name,)).fetchone()[0] != size:
                    raise ValueError("Incomplete timing ledger")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Invalid timing ledger")
        if sum(lane["size"] for lane in lanes.values()) != 6207:
            raise ValueError("Incomplete frozen timing comparison")
        db_file.replace(target / "observations.sqlite3")
    proof = {"build": build, "purpose": "ungraded timing replay", "original_pre_isolation_pairs": boundary["common_before"],
             "lanes": lanes, "observations_sha256": digest(target / "observations.sqlite3"),
             "boundary_sha256": digest(assets / "isolation-boundary.json")}
    pending = target / "receipt.pending"
    pending.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    pending.replace(target / "receipt.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    snap = subs.add_parser("profile")
    snap.add_argument("destination", type=Path)
    snap.add_argument("boundary", type=Path)
    finish = subs.add_parser("seal")
    finish.add_argument("root", type=Path)
    finish.add_argument("assets", type=Path)
    finish.add_argument("build")
    capture = subs.add_parser("import-first-capture")
    capture.add_argument("root", type=Path)
    capture.add_argument("assets", type=Path)
    capture.add_argument("build")
    args = vars(parser.parse_args())
    command = args.pop("command")
    {"profile": profile, "seal": seal, "import-first-capture": import_first_capture}[command](**args)

"""Recheck a writer-only revision against previously PDF-verified lookup traces."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def digest(path):
    with path.open("rb") as stream:
        return sha256(stream.read()).hexdigest()


def records(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf8") as stream:
        yield from map(json.loads, stream)


def store(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Conflicting existing proof {path}")
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
    Path(temp.name).replace(path)


def payload(case):
    item = dict(case)
    item.pop("candidate")
    if isinstance(item.get("error"), dict):
        error = dict(item["error"])
        error.pop("timings", None)
        item["error"] = error
    return item


def verify(reference, replay, pdf, *, allow_unreviewed_changes=False):
    original_seal = reference / "근거검사-봉인.json"
    previous = json.loads(original_seal.read_bytes())
    if digest(pdf) != previous["official_pdf_sha256"]:
        raise ValueError("The reference is from a different handbook")
    for filename, expected in previous["files"].items():
        if Path(filename).name != filename or digest(reference / filename) != expected:
            raise ValueError(f"Reference evidence changed: {filename}")
    old_build = previous["build"]
    build = replay.name.removeprefix("source-coverage-")
    paths = sorted(p.name for p in reference.glob("*-lookups.jsonl.gz"))
    if not paths or paths != sorted(p.name for p in replay.glob("*-lookups.jsonl.gz")):
        raise ValueError("Unmatched replay sets")
    counts = Counter()
    deferred = []
    changed = []
    reference_files = [name for name in previous["files"]
                       if name not in paths and name not in ("complete.json", "실제의도분류-필요문항.json")]
    verified = {(row["id"],row["question"]) for name in reference_files for row in records(reference/name)}
    for name in paths:
        for before, after in zip(records(reference / name), records(replay / name), strict=True):
            inputs=("id","key","original","original_answer_sha256","question","primer","prior_keys","fixture","source_key")
            if (before["candidate"] != old_build or after["candidate"] != build or
                    any(before.get(k)!=after.get(k) for k in inputs)):
                raise ValueError(f"Historical input changed: {name} / {after['key']}")
            if payload(before) != payload(after):
                if not allow_unreviewed_changes or (after["id"],after["question"]) in verified:
                    raise ValueError(f"Recheck this case against the PDF: {name} / {after['key']}")
                changed.append({"suite":name,"key":after["key"],"id":after["id"],"question":after["question"],
                                "previous_status":before["status"],"status":after["status"]})
            counts[after["status"]] += 1
            if after["status"] == "requires_live_replay":
                deferred.append({k:after.get(k) for k in ("id","key","question","fixture","primer","error","original")})
    if (counts != json.loads((replay / "complete.json").read_bytes())
            or sum(counts.values()) != previous["sealed_inputs_checked"]):
        raise ValueError("Replay totals differ")
    # For the inspected questions, every row, packet, calculation, query and
    # original answer hash matched. Keep the PDF references on those questions.
    for name in reference_files:
        out = []
        for row in records(reference / name):
            field = "build" if "build" in row else "dir"
            if row[field] != old_build:
                raise ValueError(f"Unexpected source review build in {name}")
            row[field] = build
            out.append(json.dumps(row, ensure_ascii=False))
        data = ("\n".join(out) + "\n").encode()
        store(replay / name, gzip.compress(data, mtime=0) if name.endswith(".gz") else data)
    store(replay / "실제의도분류-필요문항.json", (json.dumps(deferred,ensure_ascii=False,indent=2)+"\n").encode())
    proof = dict(previous, build=build, reference_build=old_build,
                 reference_seal_sha256=digest(original_seal), identical_recorded_inputs=sum(counts.values())-len(changed),
                 writer_input=counts["writer_input"], requires_live_replay=counts["requires_live_replay"],
                 files={name:digest(replay / name) for name in previous["files"]})
    if changed:
        data = ("\n".join(json.dumps(row,ensure_ascii=False) for row in changed)+"\n").encode()
        report = replay / "달라진-조회-문항.jsonl.gz"
        store(report,gzip.compress(data,mtime=0))
        proof["changed_lookups"]={"count":len(changed),"file":report.name,"sha256":digest(report)}
    store(replay / "근거검사-봉인.json", (json.dumps(proof,ensure_ascii=False,indent=2)+"\n").encode())
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("reference","replay","pdf"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("--allow-unreviewed-changes",action="store_true",
                        help="Require identical evidence for all PDF-verified questions and list other changed lookups.")
    args = parser.parse_args()
    result = verify(args.reference, args.replay, args.pdf,allow_unreviewed_changes=args.allow_unreviewed_changes)
    print(result["build"], result["identical_recorded_inputs"], result["all_source_verified_questions"])

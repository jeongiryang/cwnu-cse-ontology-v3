"""Replay the lookup stage for every sealed question using its recorded room and workbook."""
import argparse
import asyncio
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile
from unittest.mock import patch

from room_evidence import RecordedPlanner, conversation, room_history


def contents(archive, name):
    return archive.extractfile(name).read()


async def run(args):
    release = args.release.resolve()
    sys.path.insert(0, str(release))
    from curriculum import chat
    from curriculum.query_trace import queries
    from curriculum.retrieval import Knowledge
    from curriculum.store import connection
    from curriculum.university_query import UniversityKnowledge
    from evaluation.grounded_writer.evidence import unpack_sheet

    if Path(chat.__file__).resolve().parents[1] != release:
        raise ValueError("Product release differs from the requested tree")
    target = args.output
    target.mkdir(parents=True, exist_ok=True)
    driver, database = connection()
    with driver, tarfile.open(args.archive) as archive:
        knowledge = Knowledge(driver, database)
        knowledge.university = UniversityKnowledge(knowledge)
        lanes = [name.rsplit("/", 1)[0] for name in archive.getnames()
                 if name.endswith(f"-{args.original}/cases.json")]
        counts = Counter()
        for lane in sorted(lanes):
            cases = json.loads(contents(archive, lane + "/cases.json"))
            sheets = json.loads(contents(archive, lane + "/sheets.json"))
            raw = contents(archive, lane + "/responses.jsonl")
            seal = json.loads(contents(archive, lane + "/capture-seal.json"))
            if hashlib.sha256(raw).hexdigest() != seal["sha256"] or len(cases) != seal["rows"]:
                raise ValueError(f"Original capture seal differs in {lane}")
            rows = {r["key"]: r for r in map(json.loads, raw.splitlines())}
            if list(rows) != [c["key"] for c in cases]:
                raise ValueError(f"Question keys or order differ in {lane}")
            lane_file = target / (lane.split(args.original)[0] + "lookups.jsonl.gz")
            if lane_file.exists():
                with gzip.open(lane_file, "rt", encoding="utf8") as handle:
                    saved = [json.loads(line) for line in handle]
                if ([row["key"] for row in saved] != list(rows)
                        or any(row["candidate"] != release.name or row["original"] != args.original
                               or row["original_answer_sha256"] != hashlib.sha256((rows[row["key"]]["answer"] or "").encode()).hexdigest()
                               or any(row.get(k) != case.get(k) for k in ("question","primer","fixture","cells","source_key","expected"))
                               for row,case in zip(saved,cases))):
                    raise ValueError(f"Conflicting earlier coverage in {lane_file}")
                counts.update(r["status"] for r in saved)
                continue
            ledgers = {}
            scratch = lane_file.with_suffix(".partial")
            with gzip.open(scratch, "wt", encoding="utf8") as out:
                for case in cases:
                    original = rows[case["key"]]
                    if any(case.get(k) != original.get(k) for k in ("question", "fixture", "primer")):
                        raise ValueError(f"Original inputs differ for {case['key']}")
                    item = dict(case)
                    item.update(original=args.original, candidate=release.name, lane=lane,
                                prior_keys=original.get("prior_keys", []),
                                original_answer_sha256=hashlib.sha256((original["answer"] or "").encode()).hexdigest())
                    async def capture(models, question, packet, pages, trace, *unused):
                        item.update(resolved=question, packet=packet, pages_used=pages, trace=dict(trace))
                        if False:
                            yield
                    calls = []
                    token = queries.set(calls)
                    issue = None
                    try:
                        turns = conversation(original, rows)
                        history = room_history(original, turns) if turns else []
                        fixture = original.get("fixture")
                        if fixture and fixture not in ledgers:
                            sheet = sheets[fixture]
                            base = release
                            if not (base / sheet["file"]).is_file():
                                base = release / "evaluation/additional_holdout"
                            ledgers[fixture] = unpack_sheet(base, args.data / lane, sheet, knowledge)
                        planner = RecordedPlanner(original.get("trace") or {})
                        with patch.object(chat, "generate_body", capture):
                            async for name, value in chat.answer(knowledge, planner, original["question"],
                                                                 ledgers.get(fixture), room_history=history):
                                if name == "error":
                                    issue = value
                    except (KeyError, ValueError, OSError) as exc:
                        issue = str(exc)
                    finally:
                        queries.reset(token)
                    item["queries"] = calls
                    item["error"] = issue
                    item["status"] = "writer_input" if "packet" in item and not issue else "requires_live_replay"
                    counts[item["status"]] += 1
                    out.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
            scratch.replace(lane_file)
            print(lane, len(cases), dict(counts), flush=True)
        if sum(counts.values()) != args.expected_count:
            raise ValueError(f"Expected {args.expected_count} cases, got {dict(counts)}")
        (target / "complete.json").write_text(json.dumps(counts), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--original", required=True)
    parser.add_argument("--expected-count", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))

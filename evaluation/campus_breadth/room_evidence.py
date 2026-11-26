"""Verify the writer's factual input against a closed recording, using its own release."""
import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch


def read(path):
    return json.loads(path.read_bytes())


def answer_hash(row):
    return sha256((row.get("answer") or "").encode()).hexdigest()


def conversation(row, previous):
    keys = row.get("prior_keys") or []
    if keys and row.get("prior"):
        raise ValueError("Conflicting sources for prior messages")
    turns = []
    for i, key in enumerate(keys):
        earlier = previous.get(key)
        if (earlier is None or earlier.get("prior_keys", []) != keys[:i]
                or any(earlier.get(k) != row.get(k) for k in ("scenario", "fixture", "build"))):
            raise ValueError("Prior message is outside the captured room, release or attachment")
        turns.append(earlier)
    if row.get("prior"):
        prior = row["prior"]
        if not row.get("primer") or (prior.get("question") and prior["question"] != row["primer"]):
            raise ValueError("Embedded primer has no matching question")
        turns.append({**prior, "question": row["primer"]})
    if row.get("primer") and not turns:
        raise ValueError("Original prior reply was not recorded")
    if any(not p.get("done") or not p.get("answer") or not isinstance(p.get("trace"), dict) for p in turns):
        raise ValueError("Prior reply or its trace was incomplete")
    return turns


def room_history(row, turns):
    from curriculum.chat_rooms import ChatRooms
    store = ChatRooms()
    room = None
    try:
        for turn in turns:
            ticket = store.begin(room, turn["question"], row.get("fixture"))
            store.finish(ticket, turn["question"], turn["answer"], turn["trace"])
            room = ticket.room
        target = store.begin(room, row["question"], row.get("fixture"))
        recorded_turn = (row.get("room_state") or {}).get("turns")
        if recorded_turn is not None and target.count + 1 != recorded_turn:
            raise ValueError("Reconstructed turn number differs from recording")
        return target.turns
    finally:
        store.close()


class RecordedPlanner:
    """Only the fields preserved by the original request may enter a replay."""
    def __init__(self, trace):
        self.trace = trace

    async def plan(self, question):
        return dict(self.trace.get("student") or {})

    async def generate(self, *args, **kwargs):
        raise ValueError("Model decision unavailable in recording")


async def observe(row, history, audit, knowledge):
    from curriculum import chat, writer_evidence
    from curriculum.conversation import interpret
    from curriculum.grounding import academic_focus
    raw = row.get("trace") or {}
    writer = row.get("writer") or raw.get("writer") or {}
    signature = writer.get("evidence_sha256")
    result = {"recorded_sha256": signature, "match": False}
    interrupted = not row.get("done") and (row.get("error") or {}).get("stage") == "한국어 답변"
    if not signature or not (row.get("done") or interrupted):
        return {**result, "reason": "No verifiable writer input signature"}
    if interrupted:
        result["stream_completed"] = False
    retrieved=raw.get("retrieved_evidence") or []
    retrieved_pages=sorted({r["page"] for r in retrieved if r.get("page")})

    def pages_match(pages):
        # A failed writer may precede the SSE sources event. The original input
        # signature still commits to its pages even when none were displayed.
        return (pages == row.get("source_pages") or retrieved and pages == retrieved_pages
                or interrupted and not row.get("source_pages"))
    context = raw.get("conversation") or {}
    routes = row.get("routes", raw.get("routes", []))
    ids = [r["id"] for r in raw.get("evidence", [])] if "evidence_ids" not in row else row["evidence_ids"]
    orders=[ids]
    if retrieved and (original_ids := [r["id"] for r in retrieved]) != ids:
        orders.append(original_ids)
    fields = row.get("fields", raw.get("fields", []))
    anchor = (row.get("prior") or {}).get("followup_anchor", "") if history is None else ""
    if history is not None and not set(context.get("turns") or []) <= {t["n"] for t in history}:
        return {**result, "reason": "A turn selected by the original router is missing"}

    def verify(question, packet, pages, refs, same_trace):
        presentation = context.get("presentation_request")
        if presentation:
            question += "\n현재 요청한 설명 방식: " + presentation
        digest = writer_evidence.evidence_signature(question, packet, pages, refs)
        result.update(observed_sha256=digest, match=digest == signature and same_trace)
        if result["match"]:
            result.pop("reason",None)
            result.update(packet=packet, writer_question=question, pages=pages)
        else:
            result["reason"] = "Writer input signature or recorded source selection differs"

    if "parameterized" in routes:
        question = context.get("lookup") or row["question"]
        _, question = interpret(knowledge, question, anchor, audit)
        focus = academic_focus(knowledge, question)
        intent = row.get("intent_route") or (raw.get("intent") or {}).get("route")
        for order in orders:
            facts = knowledge.fetch(order)
            packet, visible = writer_evidence.passage_packet(facts, intent == "document", focus.writing_sources)
            pages = sorted({r["page"] for r in visible if r["page"]})
            verify(question, packet, pages, raw.get("interview_refs", row.get("interview_refs")),
                   order == [r["id"] for r in visible] and pages_match(pages))
            if result["match"]:break
        result["lookup_basis"] = "recorded_selected_ids"
        return result

    async def original_context(*args, **kwargs):
        return deepcopy(context)

    async def intercept(models, question, packet, pages, trace, timings, elapsed):
        actual_ids = [r["id"] for r in trace.get("evidence", [])]
        same_metadata = (fields == trace.get("fields", []) and routes == trace.get("routes")
                         and pages_match(pages))
        verify(question, packet, pages, trace.get("interview_refs"), same_metadata and actual_ids in orders)
        if not result["match"]:
            result["observed_source_ids"] = actual_ids
        order=next((o for o in orders if len(o)==len(actual_ids)==len(set(o)) and set(o)==set(actual_ids)),None)
        if (not result["match"] and same_metadata and routes == ["conversation_evidence"]
                and order and actual_ids != order and len(packet.get("대화에 연결한 근거", [])) == len(order)):
            # Two identical editions can return index rows in a different order. Only
            # the recorded ordering is admissible and the complete input must still hash identically.
            by_id = dict(zip(actual_ids, packet["대화에 연결한 근거"], strict=True))
            ordered = {**packet, "대화에 연결한 근거": [by_id[k] for k in order]}
            first_digest = result["observed_sha256"]
            verify(question, ordered, pages, trace.get("interview_refs"), True)
            result["release_order_sha256"] = first_digest
            if result["match"]:
                result.pop("reason", None)
                result["used_recorded_order"] = True
        return
        yield

    with ExitStack() as stack:
        stack.enter_context(patch.object(chat, "generate_body", intercept))
        if context.get("action") and context.get("lookup"):
            stack.enter_context(patch.object(chat, "resolve_context", original_context))
        async for event, payload in chat.answer(knowledge, RecordedPlanner(raw), row["question"],
                                               audit, anchor, room_history=history):
            if event == "error":
                result.update(match=False, reason=payload.get("detail", "Evidence lookup failed"))
    result["lookup_basis"] = "recorded_context_decision" if context.get("lookup") else "release_routing"
    if not result["match"] and "reason" not in result:
        result["reason"] = "Release did not call the writer"
    return result


async def verify_directory(directory, build, fixtures, knowledge, include_keys=None):
    from curriculum.chat_rooms import RoomProblem
    from evaluation.grounded_writer.evidence import unpack_sheet
    cases = read(directory / "cases.json")
    path = directory / "responses.jsonl"
    seal_path = directory / "capture-seal.json"
    grades_path = directory / "judgments.json"
    if not seal_path.exists() and not grades_path.exists():
        raise ValueError(f"Unsealed and ungraded recording at {directory}")
    raw = path.read_bytes()
    if seal_path.exists():
        seal = read(seal_path)
        if seal["sha256"] != sha256(raw).hexdigest() or seal["rows"] != len(cases):
            raise ValueError("Capture seal differs")
    grades = read(grades_path) if grades_path.exists() else None
    keys = [c["key"] for c in cases]
    if len(set(keys)) != len(keys) or (grades is not None and set(keys) != set(grades)):
        raise ValueError("Incomplete or duplicate case/grade keys")
    health = read(directory / "health.json") if (directory / "health.json").exists() else {}
    if health.get("build", build) != build:
        raise ValueError("Health check records a different release")
    sheets = read(directory / "sheets.json") if (directory / "sheets.json").exists() else {}
    later = {k for c in cases for k in c.get("prior_keys", [])}
    previous, ledgers = {}, {}
    for line, case in zip(raw.splitlines(), cases, strict=True):
        row = json.loads(line)
        if (any(row.get(k) != case[k] for k in ("key", "id", "question", "fixture", "primer") if k in case)
                or row.get("prior_keys", []) != case.get("prior_keys", [])
                or ("scenario" in row and "scenario" in case and row["scenario"] != case["scenario"])):
            raise ValueError("Original question, order or dialogue conditions differ")
        if row.get("build", health.get("build")) != build:
            raise ValueError("Response records a different or unknown release")
        key = row["key"]
        if grades is not None and grades[key]["answer_sha256"] != answer_hash(row):
            raise ValueError("Grade bound to a different answer")
        selected = bool(row.get("primer") or row.get("prior") or row.get("prior_keys") or key in later)
        if include_keys is not None:
            selected |= key in include_keys
        if selected:
            record = {k: row.get(k) for k in ("key", "id", "question", "build", "fixture", "prior_keys")}
            trace = row.get("trace") or {}
            record.update(build=build, answer_sha256=answer_hash(row), source=directory.name,
                          captured_routes=trace.get("routes"), captured_context=trace.get("conversation"),
                          executed_cypher=trace.get("executed_cypher"), source_rows=trace.get("evidence"))
            try:
                turns = conversation(row, previous)
                record["prior_messages"] = [{"key": p.get("key"), "question": p["question"], "answer_sha256": answer_hash(p)} for p in turns]
                if row.get("done") or (row.get("error") or {}).get("stage")=="한국어 답변" and trace.get("writer",{}).get("evidence_sha256"):
                    history = room_history(row, turns) if row.get("room_state") is not None or row.get("prior_keys") else None
                    fixture = row.get("fixture")
                    if fixture and fixture not in ledgers:
                        sheet = sheets[fixture]
                        base = fixtures
                        if not (base / sheet["file"]).is_file() and (base / "evaluation/additional_holdout" / sheet["file"]).is_file():
                            base = base / "evaluation/additional_holdout"
                        ledgers[fixture] = unpack_sheet(base, directory, sheet, knowledge)
                    record.update(await observe(row, history, ledgers.get(fixture), knowledge))
                else:
                    record.update(match=False, reason="Student stream did not finish", original_error=row.get("error"))
            except (ValueError, KeyError, FileNotFoundError, RoomProblem) as exc:
                record.update(match=False, reason=str(exc))
            yield record
        if key in later:
            previous[key] = row


async def main(args):
    release = args.release.resolve()
    sys.path.insert(0, str(release))
    from curriculum import chat
    from curriculum.retrieval import Knowledge
    from curriculum.store import connection
    from curriculum.university_query import UniversityKnowledge
    if Path(chat.__file__).resolve().parent.parent != release:
        raise ValueError("Replay imported a different product release")
    destination = args.output
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(".pending")
    keys = set(read(args.only)) if args.only else None
    counts = Counter()
    driver, database = connection()
    with driver:
        knowledge = Knowledge(driver, database)
        knowledge.university = UniversityKnowledge(knowledge)
        with temp.open("wb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as out:
            for directory in args.directories:
                async for result in verify_directory(directory, args.build, args.fixtures, knowledge, keys):
                    counts["rows"] += 1
                    counts["matched"] += result["match"]
                    if result.get("prior_messages"):
                        counts["followups"] += 1
                        counts["matched_followups"] += result["match"]
                    out.write((json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    if destination.exists() and destination.read_bytes() != temp.read_bytes():
        raise ValueError("An earlier evidence report differs")
    temp.replace(destination)
    print(json.dumps(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--fixtures", required=True, type=Path)
    parser.add_argument("--build", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--also-keys", type=Path, dest="only",
                        help="Also replay these non-dialogue questions, for example the nonpass keys")
    parser.add_argument("directories", type=Path, nargs="+")
    asyncio.run(main(parser.parse_args()))

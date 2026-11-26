import asyncio
from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from evaluation.campus_breadth.room_evidence import conversation, room_history, verify_directory
from evaluation.internal_followup.reader_context import prepare


ARCHIVE = Path(__file__).resolve().parents[2] / "reports/university-2026/context/verified/attached"


class RecordedRoomTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(map(json.loads, (ARCHIVE / "responses.jsonl").read_bytes().splitlines()))

    def test_linked_and_embedded_restore_displayed_answer(self):
        first, second = self.rows[:2]
        turns = conversation(second, {first["key"]: first})
        linked = room_history(second, turns)
        embedded = {**second, "prior_keys": [], "primer": first["question"], "prior": first}
        self.assertEqual(room_history(embedded, conversation(embedded, {})), linked)
        self.assertTrue(first["answer"].startswith(linked[0]["a"].removesuffix("…")))
        self.assertEqual(linked[0]["n"], 1)

    def test_rejects_missing_or_cross_file_message(self):
        first, second = self.rows[:2]
        with self.assertRaises(ValueError):
            conversation(second, {})
        with self.assertRaises(ValueError):
            conversation(second, {first["key"]: {**first, "fixture": None}})
        with self.assertRaises(ValueError):
            conversation(second, {first["key"]: {**first, "done": False}})

    def test_reader_uses_original_answers_in_room_without_scenario_label(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            rows = [{k: v for k, v in r.items() if k != "scenario"} for r in self.rows]
            raw = b"".join((json.dumps(r) + "\n").encode() for r in rows)
            (folder / "responses.jsonl").write_bytes(raw)
            (folder / "capture-seal.json").write_text(json.dumps({"rows": len(rows), "sha256": sha256(raw).hexdigest()}))
            readers = list(map(json.loads, prepare(folder).read_bytes().splitlines()))
            self.assertEqual([p["실제 답변"] for p in readers[2]["primer"]], [r["answer"] for r in rows[:2]])
            self.assertEqual(raw, (folder / "responses.jsonl").read_bytes())

    def test_tampered_seal_or_graded_answer_fails_before_replay(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("cases.json", "judgments.json", "responses.jsonl", "health.json"):
                shutil.copyfile(ARCHIVE / name, folder / name)
            build = self.rows[0]["build"]
            async def first():
                await anext(verify_directory(folder, build, folder, None))
            file = folder / "responses.jsonl"
            lines = file.read_bytes().splitlines()
            lines[0] = json.dumps({**self.rows[0], "answer": ""}).encode()
            file.write_bytes(b"\n".join(lines) + b"\n")
            with self.assertRaisesRegex(ValueError, "different answer"):
                asyncio.run(first())
            (folder / "capture-seal.json").write_text(json.dumps({"rows": len(lines), "sha256": "invalid"}))
            with self.assertRaisesRegex(ValueError, "Capture seal"):
                asyncio.run(first())


if __name__ == "__main__":
    unittest.main()

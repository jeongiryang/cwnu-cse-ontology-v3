import hashlib
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from evaluation.campus_breadth.history_status import close
from evaluation.campus_breadth.paired_latency import collect, student_times, summary, verified_student_times
from evaluation.campus_breadth.course_assessment import archive_graded_rooms, prepare
from evaluation.campus_breadth.public_receipt import store
from evaluation.campus_breadth.publication import qualified, speed_findings
from evaluation.qa_ledger import SCHEMA, save as save_attempt
from ops.demo.resident_writer import MODEL, warm
from evaluation.public_demo.observed_courses import check_archived_rooms, inspect


BASE, BUILD = "a" * 40, "b" * 40


class PublicCourseChecks(unittest.TestCase):
    def test_replayed_public_course_answer_uses_the_room_and_source_review(self):
        with TemporaryDirectory() as temp:
            source=Path(temp);bank=source/"supplemental-observed-rooms.json"
            turns=[{"request_id":str(i),"question":q,"expected":gold} for i,(q,gold) in enumerate(
                (("단일전공은 몇 학점인가요?","해당 학점"),("그 과목도 들어야 해요?","해당 과목은 전공필수")))]
            save(bank,{"recorded":turns});notes=source/("extra-traffic-"+BUILD)/"source-reviews.json";notes.parent.mkdir()
            save(notes,[{"id":str(i),"question":t["question"],"expected":t["expected"],"grade":"P","answer_sha256":hashlib.sha256(t["expected"].encode()).hexdigest()} for i,t in enumerate(turns)])
            save(source/("clinical-qualification-"+BUILD+".json"),{"build":BUILD,"passed":True,"evidence":{
                path.relative_to(source).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in (bank,notes)}})
            def reply(text):return {"_room":"shared","answer":text,"done":True,"first_s":.5,"done_s":1.,"writer":{"source":"model_stream"}}
            with patch("evaluation.public_demo.observed_courses.ask",side_effect=[reply(t["expected"]) for t in turns]) as ask:
                check_archived_rooms(None,BUILD,source,source/"identical")
                self.assertEqual([c.kwargs["room_id"] for c in ask.call_args_list],[None,"shared"])
            with patch("evaluation.public_demo.observed_courses.ask",side_effect=[reply(turns[0]["expected"]),reply("0학점입니다.")]),patch(
                    "evaluation.public_demo.observed_courses.grade_new_wording",return_value={"0":{"grade":"P"},"1":{"grade":"S"}}):
                with self.assertRaisesRegex(ValueError,"differs from the source"):
                    check_archived_rooms(None,BUILD,source,source/"different")
                self.assertEqual(len((source/"different/responses.jsonl").read_bytes().splitlines()),2)

    def test_credit_unit_may_precede_a_catalogue_total(self):
        reference = {"졸업과목목록": {"전공필수명": ["전공세미나", "졸업논문"], "필수학점": 3}}
        text = "전공세미나와 졸업논문을 이수합니다. 이 과목들의 학점 합계는 3이며, 졸업논문은 0학점입니다."
        self.assertTrue(inspect({"answer": text}, "major", reference))
        for other in ("13", "3.5", "-3"):
            with self.subTest(other=other):
                self.assertFalse(inspect({"answer": text.replace("3이며", other + "이며")}, "major", reference))

    def test_graded_room_archive_keeps_each_builds_actual_prior_answer_and_query(self):
        with TemporaryDirectory() as temp, closing(sqlite3.connect(":memory:")) as db:
            folder=Path(temp)
            bank=folder/"bank.json"
            bank.write_text(json.dumps({"room":[["q1","first","fact A",[1]],["q2","next","fact B",[2]]]}))
            raw=folder/"first-responses.jsonl"
            builds=(BASE,BUILD)
            with raw.open("w",encoding="utf8") as f:
                for turn,word in enumerate(("first","next"),1):
                    for i,sha in enumerate(builds):
                        start=f"2026-10-01T01:00:0{2*turn+i}+00:00"
                        row={"scene":"room","turn":turn,"id":f"q{turn}","key":f"q{turn}","question":word,
                             "environment":"development","build":sha,"started_utc":start,"finished_utc":start,
                             "done":True,"answer":word+sha[0],"trace":{"executed_cypher":[{"cypher":"RETURN $turn","parameters":{"turn":turn}}]}}
                        f.write(json.dumps(row)+"\n")
            def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
            save(folder/"complete.json",{"inputs_sha256":digest(bank),"responses_sha256":digest(raw),"edition":"PDF","builds":builds})
            prepare(bank,folder)
            for sha in builds:
                marks={f"q{i}":{"grade":"P","reason":"ok","answer_sha256":hashlib.sha256((v+sha[0]).encode()).hexdigest()}
                       for i,v in enumerate(("first","next"),1)}
                save(folder/sha/"judgments.json",marks)
            db.executescript(SCHEMA)
            archive_graded_rooms(db,folder)
            archive_graded_rooms(db,folder)
            priors=db.execute("select primer, reference, utc from attempts where case_id='q2' order by build").fetchall()
            self.assertEqual(priors,[("first / firsta","fact B","2026-10-01T01:00:04+00:00"),
                                     ("first / firstb","fact B","2026-10-01T01:00:05+00:00")])
            for table in ("attempts","queries","reviews"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],4)

    def test_total_threshold_ending_in_zero_is_not_a_zero_shortfall(self):
        reference={"대학영어면제":{"교양":[32,34,2],"졸업총학점":[128,130,2]}}
        row={"fields":["general_total_credits","graduation_total_credits"],
             "answer":"교양은 인정 32학점/필요 34학점(부족 2학점), 졸업 총학점은 인정 128학점/필요 130학점(부족 2학점)입니다."}
        self.assertTrue(inspect(row,"waiver",reference))
        self.assertFalse(inspect({**row,"answer":"교양 2학점 부족이고 총학점은 0학점 부족입니다."},"waiver",reference))


def save(path, value):
    path.write_text(json.dumps(value), encoding="utf8")


def closed_study(root, *, timings_missing=False, replay=False, slow_reference_arm=False):
    (root / "reviewed-candidate").write_text(BUILD)
    for suite, prefix, n in (("historical", "history-comparison-", 6207), ("independent", "comparison-", 400)):
        folder = root / (prefix + BUILD)
        folder.mkdir()
        save(folder / (suite + "-review.json"), {"build": BUILD, "items": [], "functional": []})
        arms = {b: {"n": n, "full": n, "first_s": {"median": .6, "p95": 1.1, "n": n},
                    "done_s": {"median": 1.3, "p95": 2.8, "n": n}} for b in (BASE, BUILD)}
        if timings_missing:
            arms[BUILD]["first_s"]["n"] -= 1
        report = {"paired_latency": {"arms": arms}}
        if replay and suite == "historical":
            timed = json.loads(json.dumps(arms))
            timed[BASE]["full"] = None
            if slow_reference_arm:
                timed[BUILD]["done_s"]["p95"] = 4
            else:
                arms[BASE]["done_s"]["p95"] = .8
            report["isolated_hardware_latency"] = {"arms": timed}
        metrics = json.dumps(report).encode()
        index = {"builds": [BASE, BUILD], "members": {"metrics.json": {"sha256": hashlib.sha256(metrics).hexdigest()}}}
        path = folder / "delivery.tgz"
        with tarfile.open(path, "w:gz") as archive:
            for name, data in (("index.json", json.dumps(index).encode()), ("metrics.json", metrics)):
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, BytesIO(data))
        save(folder / "delivery.json", {"candidate": BUILD, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                        "size": path.stat().st_size})
    close(root, BUILD)


class QualifiedPublication(unittest.TestCase):
    def test_observed_baseline_timeout_is_retained_without_blocking_a_repaired_version(self):
        with TemporaryDirectory() as temp:
            arm=Path(temp)
            common={"question":"question","answer":"answer","build":BASE}
            rows=[{**common,"id":"a","key":"a","done":True,"first_s":1.0,"done_s":3.0},
                  {**common,"id":"b","key":"b","done":False,"first_s":None,"done_s":35.0}]
            (arm/"responses.jsonl").write_text("".join(json.dumps(row)+"\n" for row in rows))
            old=summary(collect([arm],BASE,None,timing_only=True))
            visible,counts=verified_student_times([arm],BASE,old,candidate=False)
            self.assertEqual((visible["done_s"]["n"],visible["done_s"]["p95"],counts["no_first_text"]),(1,3,1))
            with self.assertRaisesRegex(ValueError,"did not complete"):
                verified_student_times([arm],BASE,old,candidate=True)
            with self.assertRaisesRegex(ValueError,"differ"):
                verified_student_times([arm],BASE,{**old,"n":1},candidate=False)

    def test_deadline_counts_as_attempt_without_becoming_a_completed_answer(self):
        rows={"complete":{"done":True,"first_s":.5,"done_s":2},
              "partial":{"done":False,"first_s":1,"done_s":35},
              "silent":{"done":False,"first_s":None,"done_s":30}}
        observed,stats=student_times(rows)
        self.assertEqual((stats["attempts"],stats["finished"],stats["ended_without_completion"],stats["no_first_text"]),(3,1,2,1))
        self.assertEqual(stats["time_to_error_s"]["median"],32.5)
        self.assertEqual((observed["partial"]["first_s"],observed["partial"]["done_s"]),(1,None))
        self.assertIsNone(observed["silent"]["first_s"])
        self.assertEqual(rows["partial"]["done_s"],35)

    def test_consumes_closed_historical_and_independent_receipts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            closed_study(root)
            report = qualified(root)
            self.assertEqual(report["build"], BUILD)
            self.assertEqual(report["first_attempts"]["historical"][BUILD]["n"], 6207)
            self.assertEqual(report["first_attempts"]["independent"][BUILD]["n"], 400)
            (root / "reviewed-candidate").write_text(BASE)
            with self.assertRaises(ValueError):
                qualified(root)

    def test_missing_or_changed_evidence_cannot_select_a_release(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(FileNotFoundError):
                qualified(root)
            closed_study(root)
            path = root / ("comparison-" + BUILD) / "delivery.tgz"
            path.write_bytes(bytes(path.stat().st_size))
            with self.assertRaisesRegex(ValueError, "checksum"):
                qualified(root)

    def test_incomplete_single_user_timings(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            closed_study(root, timings_missing=True)
            with self.assertRaisesRegex(ValueError, "streaming times"):
                qualified(root)

    def test_hardware_change_keeps_original_grades_and_uses_the_replay_for_speed(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            save(root / "isolation-boundary.json", {})
            closed_study(root, replay=True)
            result = qualified(root)
            self.assertEqual(result["first_attempts"]["historical"][BASE]["full"], 6207)
            reference = result["same_hardware_latency"]["historical"]["arms"][BASE]
            self.assertIsNone(reference["full"])
            self.assertEqual(reference["done_s"]["p95"], 2.8)
        for replay, reason in ((False, "Missing timing replay"), (True, "latency needs remediation")):
            with self.subTest(replay=replay), TemporaryDirectory() as temp:
                root = Path(temp)
                save(root / "isolation-boundary.json", {})
                closed_study(root, replay=replay, slow_reference_arm=True)
                with self.assertRaisesRegex(ValueError, reason):
                    qualified(root)

    def test_published_receipt_matches_both_actual_streams(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            run = root / "attempt"
            run.mkdir()
            save(root / "qualified.json", {"build": BUILD, "evidence_sha256": "proof"})
            checks = [{"id": str(i), "question": f"q{i}", "answer": f"a{i}",
                       "coursework_status": status, "certification": "확인 필요"}
                      for i, status in enumerate(("충족", "미충족"))]
            result = {"url": "https://example.invalid", "build": BASE, "checks": checks}
            save(run / "public-check.json", result)
            with self.assertRaisesRegex(ValueError, "build"):
                store(root, run)
            result["build"] = BUILD
            save(run / "public-check.json", result)
            with closing(sqlite3.connect(root / "public-evaluation.sqlite3")) as db, db:
                db.executescript(SCHEMA)
                for position, row in enumerate(checks, 1):
                    save_attempt(db, "demo-attempt-public", position, {**row, "key": row["id"], "done": True, "build": BUILD})
            checks[0]["answer"] = "changed"
            save(run / "public-check.json", result)
            with self.assertRaisesRegex(ValueError, "archived streams"):
                store(root, run)
            marker = root / "published/delivery.json"
            self.assertFalse(marker.exists())
            checks[0]["answer"] = "a0"
            save(run / "public-check.json", result)
            store(root, run)
            proof = json.loads(marker.read_bytes())
            for name, sha in proof["members"].items():
                self.assertEqual(hashlib.sha256((marker.parent / BUILD / name).read_bytes()).hexdigest(), sha)

    def test_latency_comparison_uses_relative_and_absolute_change(self):
        arms = {b: {"first_s": {"median": .5, "p95": 1}, "done_s": {"median": 2, "p95": 5}} for b in (BASE, BUILD)}
        arms[BUILD]["first_s"]["median"] = .6
        arms[BUILD]["done_s"]["p95"] = 5.6
        self.assertEqual(speed_findings(arms, BASE, BUILD), [])
        arms[BUILD]["first_s"]["p95"] = 1.4
        self.assertEqual(len(speed_findings(arms, BASE, BUILD)), 1)

    def test_preloads_only_a_cold_writer_without_submitting_a_student_request(self):
        requests = []
        running = []

        def handle(request):
            if request.url.path == "/api/ps":
                return httpx.Response(200, json={"models": running})
            self.assertEqual((request.method, request.url.path), ("POST", "/api/generate"))
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], MODEL)
            self.assertNotIn("prompt", payload)
            self.assertNotIn("messages", payload)
            self.assertEqual(payload["keep_alive"], -1)
            requests.append(payload)
            running.append({"name": MODEL, "size_vram": 100})
            return httpx.Response(200, json={"done": True, "response": ""})

        with httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(handle)) as client:
            self.assertEqual(warm(client), "loaded")
            self.assertEqual(warm(client), "resident")
        self.assertEqual(len(requests), 1)


if __name__ == "__main__":
    unittest.main()

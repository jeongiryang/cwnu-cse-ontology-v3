"""Run a registered question set through the student API, keeping every first response."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from statistics import median
from time import perf_counter
import unicodedata
from uuid import uuid4
from datetime import datetime, timezone

import httpx

from curriculum.answer_claims import labelled_credits_match, teaching_hours_match, zero_credit_titles_match
from curriculum.catalogue_writer import ledger_statement_matches


def now():
    return datetime.now(timezone.utc).isoformat()


def compact(text):
    return re.sub(r"[\s*]+", "", unicodedata.normalize("NFKC", str(text)).casefold())


def asks_for_missing_student_input(text):
    """Accept a request for evidence or the department needed to establish personal audit scope."""
    value=compact(text)
    if re.search(r"(?:제출|첨부|업로드|제공)(?:할)?필요(?:가|는)?없|졸업(?:요건|조건)?(?:을|은|이)?(?:이미)?충족(?:했습니다|하였습니다|합니다|해요|했어요|됩니다|입니다|했으며|했고|되었습니다)|졸업(?:이)?가능(?:합니다|해요)|졸업(?:을)?할수있습니다",value):
        return False
    subject=r"성적표|이수(?:과목|내역|목록)|수강(?:내역|이력|목록)|엑셀|이수기록|학과|소속"
    action=(r"제공(?:해|하여|부탁|이필요)|보내(?:주|세)|올려|업로드(?:해|하여|가필요)|첨부(?:해|하여|가필요)|"
            r"입력(?:해|하여|이필요)|제출(?:해|하여|이필요)|알려(?:주|줘)|필요|있어야|없(?:어|으니|어서)|"
            r"확인(?:이필요|해주)|어느|어떤|무엇")
    return any(re.search(action,clause) and re.search(subject,clause)
               for clause in re.split(r"[.!?。！？\n]",value))


def matches_term(term, value):
    expected = compact(term)
    number = re.fullmatch(r"(\d+)(학점|시간|시수)", expected)
    if not number:
        return expected in value
    amount, unit = number.groups()
    digits = r"(?<![\d.])" + amount + r"(?:\.0+)?(?!\d|\.\d)"
    return bool(re.search(digits + unit, value) or
                re.search(unit + r"[)\]]?(?:란|값)?(?:은|는|이|가|:|=)*" + digits + r"(?:점)?", value))


def capture(client, body):
    start = perf_counter()
    row = dict(answer="", first_s=None, done_s=None, sources={}, trace={}, timings={}, error=None,
               deltas=0, request_id=None, when=now())
    room = None
    event = ""
    try:
        with client.stream("POST", "/api/chat", json=body) as response:
            row["request_id"] = response.headers.get("x-cwnu-request-id")
            response.raise_for_status()
            for line in response.iter_lines():
                if line.startswith("event:"):
                    event = line.partition(":")[2].strip()
                elif line.startswith("data:"):
                    value = json.loads(line.partition(":")[2])
                    elapsed = perf_counter() - start
                    if event == "conversation":
                        room = value["id"]
                    elif event == "delta":
                        piece = value["text"]
                        row["answer"] += piece
                        row["deltas"] += 1
                        if piece.strip() and row["first_s"] is None:
                            row["first_s"] = elapsed
                    elif event == "sources":
                        row["sources"] = value
                    elif event in ("done", "error"):
                        row["done_s"] = elapsed
                        row["trace"] = value.get("trace", {})
                        row["timings"] = value.get("timings", {})
                        if event == "error":
                            row["error"] = value.get("detail") or value.get("message") or value.get("code") or "stream error"
                            row["error_stage"] = value.get("stage")
                            row["error_type"] = value.get("type")
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        row["error"] = str(exc)
    if row["done_s"] is None or row["first_s"] is None:
        row["error"] = row["error"] or "stream incomplete"
        row["done_s"] = row["done_s"] or perf_counter() - start
    return row, room


def evaluate(case, row):
    if row["error"]:
        return "error", [row["error"]], "전송·생성"
    expect = case.get("expect")
    if not expect:
        return "review", [], "원문 대조 필요"
    value = compact(row["answer"])
    missing = []
    if expect.get("missing_audit_input") and (row.get("upload") or not asks_for_missing_student_input(row["answer"])):
        missing.append("개인 판정에 필요한 성적표·소속 요청")
    for group in expect.get("terms", []):
        options = group if isinstance(group, list) else [group]
        if not any(matches_term(s, value) for s in options):
            missing.append("누락 " + " / ".join(options))
    for phrase in expect.get("forbidden", []):
        if compact(phrase) in value:
            missing.append("상충 " + phrase)
    for pattern in expect.get("patterns", []):
        if not re.search(pattern, value):
            missing.append("값과 항목 연결 " + pattern)
    resolution = row["trace"].get("department_resolution") or {}
    if "department_method" in expect and resolution.get("method") != expect["department_method"]:
        missing.append("학과 확인 경로 " + str(resolution.get("method")))
    if "department_id" in expect and resolution.get("selected") != expect["department_id"]:
        missing.append("학과 ID " + str(resolution.get("selected")))
    if limits := expect.get("credit_gaps"):
        gaps = {field:max(0, rule["required"] - rule["earned"]) for field, rule in limits.items()}
        if not labelled_credits_match(gaps, row["answer"], shortfall=True):
            missing.append("항목별 부족학점 " + str(gaps))
    if totals := expect.get("credit_targets"):
        if not labelled_credits_match(totals,row["answer"]):
            missing.append("항목별 기준학점 " + str(totals))
    if hours:=expect.get("teaching_hours"):
        if not teaching_hours_match(hours,row["answer"]):
            missing.append("이론·실기 열과 시수 불일치")
    if not zero_credit_titles_match(expect.get("zero_credit_titles", []),row["answer"]):
        missing.append("0학점 필수과목과 편성학점 연결")
    if decisions := expect.get("answer_decisions"):
        if not ledger_statement_matches({"판정 항목별 결과":decisions},row["answer"]):
            missing.append("답변의 이수요건·졸업인증 판정 불일치")
    pages = set(row["sources"].get("pages", []))
    want = set(expect.get("pages", []))
    source_issue = bool(want-pages) or (expect.get("no_pages") and bool(pages)) or (
        expect.get("only_pages") and pages != want)
    if expect.get("document") and row["sources"].get("document") != expect["document"]:
        source_issue = True
    if refs := expect.get("source_rows"):
        cited = {(e.get("id"),e.get("page")) for e in row["trace"].get("evidence", [])}
        if any((item["id"],item["page"]) not in cited or item["page"] not in pages for item in refs):
            missing.append("답변을 뒷받침하는 그래프 행·쪽 불일치")
            source_issue = True
    if source_issue:
        missing.append(f"근거 쪽 {sorted(pages)}")
    if expect.get("no_history") and row["trace"].get("conversation", {}).get("turns"):
        missing.append("이전 턴 참조")
    if expect.get("coursework"):
        uploaded = row.get("upload") or {}
        if (uploaded.get("coursework_status"), uploaded.get("certification")) != (
                expect["coursework"], expect["certification"]):
            missing.append("성적표 계산 결과")
    if not missing:
        return "pass", [], ""
    trace = row["trace"]
    if trace.get("query_error"):
        stage = "Cypher 실행"
    elif "이전 턴 참조" in missing or "conversation_evidence" in trace.get("routes", []):
        stage = "대화 근거 선택"
    elif source_issue:
        stage = "조회·출처 선택 검토"
    elif "성적표 계산 결과" in missing:
        stage = "이수내역 계산"
    else:
        stage = "조회값·작성 결과 대조 필요"
    return "review", missing, stage


def rank95(values):
    return sorted(values)[math.ceil(len(values) * .95) - 1]


def input_signatures(cases, fixtures):
    """Include preceding turns, intake settings and workbook bytes in the comparison identity."""
    items = {}
    result = {}
    previous = None
    for case in cases:
        inputs = [case["question"],case.get("previous_question",""),previous if case.get("same_room") else None]
        if case.get("fixture"):
            if not items:
                items = {v["id"]:v for v in json.loads((fixtures/"cases.json").read_bytes())}
            f=items[case["fixture"]]
            inputs.extend([f["form"],hashlib.sha256((fixtures/f["file"]).read_bytes()).hexdigest()])
        previous=hashlib.sha256(json.dumps(inputs,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        result[case["id"]]=previous
    return result


def reference_grades(db, build, bank, cases, signatures, previous_root=None):
    """Regrade a complete deployed run under today's rubric without touching its records."""
    legacy={}
    if previous_root and (source:=Path(previous_root)/"evaluation/question_sets"/bank.name).is_file():
        prior_cases=json.loads(source.read_bytes())
        legacy=input_signatures(prior_cases,Path(previous_root)/"evaluation/transcripts")
        record=db.execute("SELECT r.id FROM runs r JOIN cases c ON c.run=r.id WHERE build=? AND suite=? "
                          "AND arm='promotion' AND bank_hash=? GROUP BY r.id HAVING count(*)=? "
                          "ORDER BY r.started DESC LIMIT 1",
                          (build,bank.name,hashlib.sha256(source.read_bytes()).hexdigest(),len(prior_cases))).fetchone()
    else:
        record=db.execute("SELECT id FROM runs WHERE build=? AND suite=? AND arm='promotion' "
                          "ORDER BY started DESC LIMIT 1",(build,bank.name)).fetchone()
    if not record:
        return {}
    cases_by_id={case["id"]:case for case in cases}
    result={}
    for case_id, data in db.execute("SELECT id,data FROM cases WHERE run=?", record):
        case=cases_by_id.get(case_id)
        prior=json.loads(data)
        if case and prior.get("input_sha256",legacy.get(case_id))==signatures[case_id]:
            result[case_id]=evaluate(case,prior)[0]
    return result


def blocked_cases(cases, rows):
    critical = {c["id"] for c in cases if c.get("expect",{}).get("critical")}
    return [r["id"] for r in rows if r["error"] or
            (r["grade"]!="pass" and (r["id"] in critical or r.get("previous_grade")=="pass"))]


def run(args):
    bank_path = Path(args.bank).resolve()
    cases = json.loads(bank_path.read_bytes())
    if not isinstance(cases, list) or not cases or len({v["id"] for v in cases}) != len(cases):
        raise ValueError("A question set must contain distinct case IDs")
    run_id = args.run or uuid4().hex
    url = args.url or "http://localhost"
    transport = httpx.HTTPTransport(uds=args.socket) if args.socket else None
    with httpx.Client(base_url=url, transport=transport, timeout=80, trust_env=False) as client, sqlite3.connect(args.db) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, suite TEXT, bank_hash TEXT, build TEXT, arm TEXT, started TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS cases(run TEXT, id TEXT, position INTEGER, grade TEXT, data TEXT, PRIMARY KEY(run,id))")
        health = client.get("/api/health")
        health.raise_for_status()
        build = health.json()["build"]
        if args.build and args.build != build:
            raise ValueError("Deployment identity differs from frozen version")
        fixtures = Path(args.fixtures)
        signatures = input_signatures(cases,fixtures)
        old = reference_grades(db,args.compare_build,bank_path,cases,signatures,args.previous_root) if getattr(args,"compare_build",None) else {}
        compare = args.compare
        if compare=="latest":
            found=db.execute("SELECT r.id FROM runs r JOIN cases c ON c.run=r.id WHERE r.suite=? "
                             "AND r.bank_hash=? GROUP BY r.id HAVING count(*)=? ORDER BY r.started DESC LIMIT 1",
                             (bank_path.name,hashlib.sha256(bank_path.read_bytes()).hexdigest(),len(cases))).fetchone()
            compare=found[0] if found else None
        if compare:
            old = dict(db.execute("SELECT id,grade FROM cases WHERE run=?", (compare,)))
            if not old:
                raise ValueError("Previous run does not exist")
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?)", (run_id,bank_path.name,hashlib.sha256(bank_path.read_bytes()).hexdigest(),build,args.arm,now()))
        db.commit()
        room = None
        rows = []
        with Path(args.output).open("x", encoding="utf8", buffering=1) as file:
            for i, case in enumerate(cases, 1):
                if not case.get("same_room"):
                    room = None
                ticket = None
                upload = None
                if case.get("fixture"):
                    inputs = json.loads((fixtures/"cases.json").read_bytes())
                    item = next(x for x in inputs if x["id"] == case["fixture"])
                    raw = (fixtures/item["file"]).read_bytes()
                    result = client.post("/api/audit", data={**item["form"], "department":"컴퓨터공학과"},
                                         files={"workbook":(item["file"],raw,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
                    result.raise_for_status()
                    data = result.json()
                    ticket = data["audit_id"]
                    upload = {"coursework_status":data.get("coursework_status"),"certification":data.get("graduation_certification",{}).get("status"),
                              "sha256":hashlib.sha256(raw).hexdigest(),"request_id":result.headers.get("x-cwnu-request-id")}
                row, updated = capture(client, {"question":case["question"], "conversation_id":room,
                                                 "audit_id":ticket, "previous_question":case.get("previous_question","")})
                if updated:
                    room = updated
                row.update(id=case["id"], question=case["question"], run=run_id, arm=args.arm, build=build,
                           position=i, upload=upload, input_sha256=signatures[case["id"]])
                row["grade"], row["differences"], row["inspect"] = evaluate(case, row)
                row["previous_grade"] = old.get(case["id"])
                serialized = json.dumps(row, ensure_ascii=False)
                db.execute("INSERT INTO cases VALUES(?,?,?,?,?)", (run_id,case["id"],i,row["grade"],serialized))
                db.commit()
                file.write(serialized+"\n")
                rows.append(row)
    times = {}
    for key in ("first_s","done_s"):
        v = [q[key] for q in rows if q[key] is not None]
        times[key] = {"measured":len(v),"median":median(v) if v else None,"p95":rank95(v) if v else None}
    blocked = blocked_cases(cases, rows)
    print(json.dumps({"run":run_id,"blocked":blocked,"count":len(rows),"pass":sum(v["grade"]=="pass" for v in rows),
                      "errors":sum(bool(v["error"]) for v in rows),"timing":times,
                      "review":[v["id"] for v in rows if v["grade"]=="review"],
                      "regressions":[v["id"] for v in rows if v["previous_grade"]=="pass" and v["grade"]!="pass"]}, ensure_ascii=False),flush=True)
    return not blocked


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bank")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--url")
    g.add_argument("--socket")
    for name in ("db","output","arm"):
        p.add_argument("--"+name,required=True)
    p.add_argument("--fixtures",default="evaluation/transcripts")
    p.add_argument("--build")
    p.add_argument("--run")
    previous = p.add_mutually_exclusive_group()
    previous.add_argument("--compare")
    previous.add_argument("--compare-build")
    p.add_argument("--previous-root")
    p.add_argument("--enforce",action="store_true")
    args = p.parse_args()
    ok = run(args)
    if args.enforce and not ok:
        raise SystemExit(1)

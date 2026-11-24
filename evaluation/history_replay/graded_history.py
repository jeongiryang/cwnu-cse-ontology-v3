"""Compare archived item-level judgments to later sealed first answers on identical conditions."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from evaluation.additional_holdout.report import pairs
from evaluation.history_replay.inventory import REPORTS, write
from evaluation.history_replay.reconcile import read, rows
from evaluation.qa_reviews import decision


def lines(file, values):
    with gzip.open(file, "wt", encoding="utf8", newline="\n") as out:
        for v in values:
            out.write(json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n")


def index(database, coverage):
    links = {(run, pos):(kind, key, digest) for run, pos, kind, key, digest in rows(coverage/"attempt-links.jsonl.gz")}
    counts = Counter()
    labels = defaultdict(set)
    misses = defaultdict(list)
    historic = []
    evidence_types = Counter()
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        sql = """SELECT a.run, a.position, a.case_id, a.question, a.answer, a.answer_sha256, a.system, a.build, a.utc,
                        a.reference, a.pages_json, a.outcome, a.original_json, a.trace_status,
                        r.grade, r.reason, r.answer_sha256 AS reviewed_sha
                 FROM attempts a LEFT JOIN reviews r ON (r.run=a.run AND r.position=a.position AND r.reader='final')
                 WHERE json_extract(a.original_json,'$.record_key') IS NOT NULL OR r.reader='final'
                 ORDER BY a.run,a.position"""
        db.execute("BEGIN")
        for a in db.execute(sql):
            kind, key, stored_hash = links[a["run"],a["position"]]
            if kind == "upload":
                continue
            raw = json.loads(a["original_json"])
            if raw.get("use_in_scores") is False:
                counts["excluded_by_original_protocol"] += 1
                continue
            if a["system"] not in ("우리","11월 시연"):
                counts["other_system"] += 1
                continue
            mark = {}
            if a["grade"]:
                mark = {"grade":a["grade"], "reason":a["reason"], "answer_sha256":a["reviewed_sha"]}
            elif raw.get("record_key"):
                mark = decision(raw) or {}
            grade = mark.get("grade")
            method = "당시 문항 판정"
            if grade is None and a["outcome"] in ("error","incomplete"):
                grade = "E"
                method = "미완료 또는 오류 기록"
            if grade not in ("P","S","F","E","H"):
                counts["without_item_grade"] += 1
                continue
            answer = a["answer"] or ""
            digest = sha256(answer.encode()).hexdigest()
            if a["answer_sha256"] != stored_hash or any(v and v != digest for v in
                    (stored_hash, raw.get("raw_answer_sha256") if isinstance(raw.get("answer"),str) else None, mark.get("answer_sha256"))):
                raise ValueError(f"Answer no longer matches its source or grade at {a['run']}:{a['position']}")
            labels[key].add(grade)
            counts[grade] += 1
            binding = "원답 해시가 있는 판정" if mark.get("answer_sha256") else "원 실행 파일과 문항·회차"
            evidence_types[binding] += 1
            record = dict(key=key, run=a["run"], position=a["position"], id=a["case_id"], build=a["build"],
                          system=a["system"], grade=grade, question=a["question"], answer_sha256=digest,
                          binding=binding, reason=mark.get("reason") or "", stage=mark.get("stage"),
                          method=mark.get("method") or method)
            historic.append(record)
            if grade != "P":
                misses[key].append(dict(record, answer=answer, reference=a["reference"], pages=json.loads(a["pages_json"] or "[]"),
                                        trace_status=a["trace_status"]))
    target = coverage/"historic-grades"
    target.mkdir(exist_ok=True)
    lines(target/"judgments.jsonl.gz", historic)
    lines(target/"past-nonpass.jsonl.gz", (r for group in misses.values() for r in group))
    result = {"archived_grades_by_record":dict(counts),"binding":dict(evidence_types),
              "distinct_graded_conditions":len(labels), "with_a_past_pass":sum("P" in v for v in labels.values()),
              "with_a_past_nonpass":len(misses), "past_partial_wrong_or_incomplete":sum(bool(v&{"S","F","E"}) for v in labels.values()),
              "only_human_review_besides_pass":sum(v=={"P","H"} or v=={"H"} for v in labels.values()),
              "with_both":sum("P" in grades and len(grades)>1 for grades in labels.values()),
              "historical_source":"판정을 저장한 실행에서만 수집. 문항·성적표·앞선 대화가 같은 조건으로 연결한다."}
    write(target/"inventory.json",result)
    return result


def attach(database, coverage):
    """Preserve recovered source grades next to their immutable original capture."""
    material=coverage/"historic-grades/judgments.jsonl.gz"
    empty=sha256(b"").hexdigest()
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=rw",uri=True,timeout=90)) as db,db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TEMP TABLE recovered(run,position,reader,grade,reason,answer_sha256,PRIMARY KEY(run,position,reader))")
        db.executemany("INSERT INTO recovered VALUES(?,?,?,?,?,?)",
                       ((r["run"],r["position"],"archived-source",r["grade"],r["reason"],r["answer_sha256"]) for r in rows(material)))
        orphan=db.execute("""SELECT r.run,r.position FROM recovered r LEFT JOIN attempts a USING(run,position)
                             WHERE a.run IS NULL OR r.answer_sha256!=coalesce(a.answer_sha256,?) LIMIT 1""",(empty,)).fetchone()
        conflict=db.execute("""SELECT r.run,r.position FROM recovered r JOIN reviews b USING(run,position,reader)
                               WHERE (b.grade,b.reason,b.answer_sha256) IS NOT (r.grade,r.reason,r.answer_sha256) LIMIT 1""").fetchone()
        if orphan or conflict:raise ValueError("Unbound or conflicting archival grade at "+str(orphan or conflict))
        db.execute("INSERT OR IGNORE INTO reviews SELECT * FROM recovered")
        return {"verified_source_links":db.execute("SELECT count(*) FROM recovered").fetchone()[0]}


def directory_grades(run_dirs):
    for run in run_dirs:
        manifest=run/"cases.json"
        if not manifest.exists() and run.parent.resolve()==(REPORTS/"grounded-writer").resolve():
            manifest=REPORTS/"history-replay/manifest.json.gz"
        cases = {c["key"]:c for c in read(manifest)}
        actual = list(rows(run/"responses.jsonl"))
        judgments = read(run/"judgments.json")
        if len(actual)!=len(cases) or list(cases)!=[x["key"] for x in actual] or set(cases)!=set(judgments):
            raise ValueError("Incomplete capture or grading in "+str(run))
        for x in actual:
            c=cases[x["key"]]
            if any(c.get(f)!=x.get(f) for f in ("question","fixture","primer","prior_keys")):
                raise ValueError("Different original student input")
            yield c, x, judgments[x["key"]]


def delivered_grades(coverage, delivery, arm, overlay=None):
    index=read(delivery/"contents.json")
    left,right=index["builds"]
    fixed=index["mode"]=="retest"
    builds=(left,right)
    database=delivery/"evaluation.sqlite3"
    from evaluation.internal_followup.archive import digest
    if index["members"][database.name]["sha256"]!=digest(database):
        raise ValueError("Delivered QA ledger changed")
    conditions={r["key"]:r for r in read(coverage/"frozen-conditions.json")}
    changed={};criteria={}
    if overlay:
        changed=read(overlay/"judgments.json");criteria={v["key"]:v for v in read(overlay/"cases.json")}
        if len(changed)!=17 or changed.keys()!=criteria.keys():raise ValueError("Incomplete policy overlay")
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        sql="""SELECT a.original_json,a.reference,r.grade,r.reason,r.answer_sha256 FROM attempts a
               JOIN reviews r USING(run,position) WHERE a.run=? AND r.reader='final' ORDER BY a.position"""
        observed=set()
        for label,dirs,n in pairs(delivery,left,right,retest=fixed,include_internal=True):
            batch=db.execute(sql,(dirs[arm].name,)).fetchall()
            if len(batch)!=n:raise ValueError("Unfinished judgments for "+label)
            for raw,reference,grade,reason,answer_hash in batch:
                x=json.loads(raw); key=x["key"]; original=conditions[key]
                history=[conditions[k]["question"] for k in x["prior_keys"]] if "prior_keys" in x else ([x["primer"]] if x.get("primer") else [])
                if (x["build"]!=builds[arm] or x["id"]!=original["id"] or x["fixture"]!=original["fixture"]
                        or history!=original["history"] or key in observed):
                    raise ValueError("Changed historical condition at "+key)
                observed.add(key)
                if sha256((x["answer"] or "").encode()).hexdigest()!=answer_hash:raise ValueError("Invalid original grade")
                yield ({**original,"expected":reference}|criteria.get(key,{}),x,
                       changed.get(key,{"grade":grade,"reason":reason,"answer_sha256":answer_hash}))
        if observed!=conditions.keys() or not changed.keys()<=observed:raise ValueError("Incomplete full replay")


def comparison(coverage, samples, output):
    history = defaultdict(list)
    for x in rows(coverage/"historic-grades/judgments.jsonl.gz"):
        history[x["key"]].append(x)
    stats = Counter()
    details = []
    current = set()
    builds = set()
    for c,x,mark in samples:
        key=x["key"]
        if key in current:raise ValueError("Duplicate comparative condition "+key)
        current.add(key)
        builds.add(x["build"])
        if c["question"]!=x["question"] or mark["answer_sha256"]!=sha256((x["answer"] or "").encode()).hexdigest():
            raise ValueError("Question or actual answer differs from its judgment")
        old = history.get(key, [])
        passed = any(r["grade"]=="P" for r in old)
        missed = any(r["grade"] in ("S","F","E") for r in old)
        if mark["grade"]=="P":
            if missed:stats["now_passed_after_old_miss"] += 1
            continue
        if passed:stats["now_nonpass_after_old_pass"] += 1
        if missed:stats["still_nonpass_after_old_miss"] += 1
        if not old:stats["now_nonpass_without_historic_grade"] += 1
        details.append(dict(key=key, id=x["id"], build=x["build"], question=x["question"], fixture=x.get("fixture"),
                            primer=x.get("primer"), prior_keys=x.get("prior_keys",[]), answer=x["answer"],
                            expected=c.get("expected") or c.get("rubrics"), pages=c.get("pages"), grade=mark,
                            trace=x.get("trace"),timings=x.get("timings"), first_s=x.get("first_s"), done_s=x.get("done_s"),
                            past_judgments=old))
    if len(builds)!=1:raise ValueError("Different product builds in one comparison")
    output.mkdir(parents=True,exist_ok=True)
    lines(output/"historical-comparison.jsonl.gz",details)
    result={"build":next(iter(builds)),"compared":len(current),"current_nonpass":len(details),**stats}
    write(output/"historical-summary.json",result)
    return result


def transitions(coverage,run_dirs,output):
    return comparison(coverage,directory_grades(run_dirs),output)


def delivered(coverage,delivery,arm,output,overlay=None):
    return comparison(coverage,delivered_grades(coverage,delivery,arm,overlay),output)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    command=p.add_subparsers(dest="action",required=True)
    for action in ("index","attach"):
        sub=command.add_parser(action)
        sub.add_argument("database",type=Path);sub.add_argument("coverage",type=Path)
    sub=command.add_parser("compare")
    sub.add_argument("coverage",type=Path);sub.add_argument("output",type=Path)
    sub.add_argument("run_dirs",type=Path,nargs="+")
    sub=command.add_parser("delivered")
    for field in ("coverage","delivery","output"):sub.add_argument(field,type=Path)
    sub.add_argument("arm",type=int,choices=(0,1));sub.add_argument("--overlay",type=Path)
    args=vars(p.parse_args())
    func={"index":index,"attach":attach,"compare":transitions,"delivered":delivered}[args.pop("action")]
    print(json.dumps(func(**args),ensure_ascii=False))

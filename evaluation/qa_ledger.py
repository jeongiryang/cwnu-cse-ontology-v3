"""Rebuild or append the privately held evaluation ledger from immutable captured runs."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parents[1]
ARCHIVE=ROOT/"reports"/"qa-history"


def packed(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")) if value is not None else None


def rows(path):
    with (gzip.open(path,"rt",encoding="utf8") if path.suffix==".gz" else path.open(encoding="utf8")) as f:
        for line in f:
            if line.strip():yield json.loads(line)


SCHEMA="""
CREATE TABLE IF NOT EXISTS runs(name TEXT PRIMARY KEY,metadata_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(
    run TEXT NOT NULL, position INTEGER NOT NULL, case_id TEXT, condition_key TEXT,
    system TEXT, build TEXT, utc TEXT, question TEXT NOT NULL, answer TEXT, answer_sha256 TEXT,
    reference TEXT, outcome TEXT, first_ms REAL, complete_ms REAL, fixture TEXT, primer TEXT,
    stages_json TEXT, trace_json TEXT, trace_status TEXT NOT NULL, pages_json TEXT, model_json TEXT,
    original_json TEXT NOT NULL, PRIMARY KEY(run,position));
CREATE INDEX IF NOT EXISTS condition_lookup ON attempts(condition_key,case_id);
CREATE INDEX IF NOT EXISTS question_lookup ON attempts(question);
CREATE TABLE IF NOT EXISTS queries(run TEXT, position INTEGER, ordinal INTEGER, cypher TEXT NOT NULL,
    parameters_json TEXT, status TEXT, PRIMARY KEY(run,position,ordinal),
    FOREIGN KEY(run,position) REFERENCES attempts(run,position));
CREATE TABLE IF NOT EXISTS reviews(run TEXT,position INTEGER,reader TEXT,grade TEXT,reason TEXT,
    answer_sha256 TEXT NOT NULL,PRIMARY KEY(run,position,reader),
    FOREIGN KEY(run,position) REFERENCES attempts(run,position));
CREATE TABLE IF NOT EXISTS workbooks(run TEXT,id TEXT,digest TEXT,form_json TEXT,expected TEXT,actual_json TEXT,differences_json TEXT,
    PRIMARY KEY(run,id));
CREATE TABLE IF NOT EXISTS workbook_queries(
    run TEXT NOT NULL, workbook TEXT NOT NULL, ordinal INTEGER NOT NULL, cypher TEXT NOT NULL,
    parameters_json TEXT, status TEXT, PRIMARY KEY(run,workbook,ordinal),
    FOREIGN KEY(run,workbook) REFERENCES workbooks(run,id));
"""


def historical_trace(item,raw):
    if isinstance(item.get("trace"),dict):return item["trace"]
    if isinstance(raw.get("trace"),dict):return raw["trace"]
    fields=("routes","intent_route","fields","source_ids","evidence_ids","interview_refs",
            "validation","planner","writer","query","query_error","followup_anchor")
    observed={k:source[k] for source in (raw,item) for k in fields if k in source and source[k] is not None}
    return observed or None


def save(db,run,pos,item,legacy=False,raw=None):
    raw=raw or {}
    if legacy:
        ans=item.get("answer");q=item.get("input","");key=item.get("attempt_key")
        trace=historical_trace(item,raw)
        time=item.get("first_ms"),item.get("complete_ms")
        args=(item.get("system"),item.get("product"),item.get("utc"),item.get("expected"),item.get("outcome"))
    else:
        ans=item.get("answer");q=item["question"];key=item["key"];trace=historical_trace(item,raw)
        time=tuple(None if item.get(k) is None else round(item[k]*1000,3) for k in ("first_s","done_s"))
        args=("우리",item.get("build"),item.get("recorded_utc"),item.get("expected"),"done" if item.get("done") else "error")
    sys,build,utc,ref,outcome=args
    digest=hashlib.sha256(ans.encode()).hexdigest() if isinstance(ans,str) and ans else None
    executed=trace.get("executed_cypher") if isinstance(trace,dict) else None
    status=("실행 조회 기록" if executed else "요청 중 DB 조회 없음") if executed is not None else "과거 실행 조회 미기록"
    values=(run,pos,item.get("id"),key,sys,build,utc,q,ans,digest,ref,outcome,*time,item.get("fixture") or item.get('workbook'),item.get("primer") or item.get('previous_input'),
            packed(item.get("timings") or raw.get("timings")),packed(trace),status,packed(item.get("source_pages",item.get("pages"))),
            packed(item.get("models") or item.get("writer")),packed(item))
    values=tuple(packed(v) if isinstance(v,(dict,list)) else v for v in values)
    old=db.execute("SELECT original_json FROM attempts WHERE run=? AND position=?",(run,pos)).fetchone()
    if old:
        if old[0]!=values[-1]:raise ValueError(f"Immutable run changed at {run} row {pos}")
        db.execute("UPDATE attempts SET trace_json=?, fixture=?, primer=? WHERE run=? AND position=? AND trace_json IS NULL",
                   (packed(trace),values[14],values[15],run,pos))
        return
    db.execute("INSERT INTO attempts VALUES("+",".join("?" for _ in values)+")",values)
    for i,query in enumerate(executed or []):
        db.execute("INSERT INTO queries VALUES(?,?,?,?,?,?)",(run,pos,i,query["cypher"],packed(query.get("parameters")),query.get("error_type","executed")))


def history(db):
    for f in json.loads((ARCHIVE/"index.json").read_bytes())["runs"]:
        db.execute("INSERT OR IGNORE INTO runs VALUES(?,?)",(f["raw"],packed(f)))
        archive=ARCHIVE/f["archive"]
        original=ROOT/f["raw"];raw={}
        if original.suffix==".jsonl" and original.is_file():
            for i,v in enumerate(rows(original),1):raw[i]=v
        for pos,item in enumerate(rows(archive),1):
            v=raw.get(item.get("line"),{})
            # Nested runs can share a physical line. Join traces only when the actual answer agrees.
            if not isinstance(v,dict) or not isinstance(item.get("answer"),str) or v.get("answer")!=item["answer"]:v={}
            save(db,f["raw"],pos,item,True,v)


def current(db,path,run):
    source=next((p for p in (path/"responses.jsonl",path/"responses.jsonl.gz") if p.exists()),None)
    if not source and not any((path/name).is_file() for name in ("workbooks.jsonl","workbooks.jsonl.gz")):
        raise FileNotFoundError(path)
    metadata={f.stem:json.loads(f.read_bytes()) for f in (path/"health.json",path/"manifest.json",path/"run-info.json",path/"reference-errata.json") if f.is_file()}
    db.execute("INSERT OR REPLACE INTO runs VALUES(?,?)",(run,packed(metadata)))
    cases_path=path/("grading-cases.json" if (path/"grading-cases.json").exists() else "cases.json")
    cases={case["key"]:case for case in json.loads(cases_path.read_bytes())} if cases_path.is_file() else {}
    for pos,item in enumerate(rows(source) if source else (),1):
        save(db,run,pos,item)
        case=cases.get(item["key"])
        if case:
            if any(item[field]!=case[field] for field in ("question","fixture","primer")):
                raise ValueError(f"Reference belongs to different conditions in {item['id']}")
            expected=case.get("expected") or case.get("rubrics")
            if expected:
                reference=expected if isinstance(expected,str) else packed(expected)
                db.execute("UPDATE attempts SET reference=? WHERE run=? AND position=?",
                           (reference,run,pos))
        if item.get("prior"):
            prior={**item["prior"],"id":item["id"],"key":item["key"],"question":item["primer"],"fixture":item["fixture"],"build":item["build"]}
            save(db,run+"/primer",pos,prior)
    for candidate in (path/"workbooks.jsonl",path/"workbooks.jsonl.gz"):
        if candidate.exists():
            for item in rows(candidate):
                recorded=(run,item["id"],item["sha256"],packed(item["form"]),item["expected"],packed(item["actual"]),packed(item["differences"]))
                previous=db.execute("SELECT digest,form_json,expected,actual_json,differences_json FROM workbooks WHERE run=? AND id=?",recorded[:2]).fetchone()
                if previous is not None and previous!=recorded[2:]:
                    raise ValueError(f"Captured workbook changed in {run}/{item['id']}")
                db.execute("INSERT OR IGNORE INTO workbooks VALUES(?,?,?,?,?,?,?)",recorded)
                audit_trace=item["actual"].get("audit_trace") or {}
                for ordinal,query in enumerate(audit_trace.get("executed_cypher",[])):
                    db.execute("INSERT OR IGNORE INTO workbook_queries VALUES(?,?,?,?,?,?)",
                               (run,item["id"],ordinal,query["cypher"],packed(query.get("parameters")),query.get("error_type","executed")))
            break
    rejections=path/"rejections.jsonl"
    if rejections.is_file():
        denied_run=run+"/http"
        db.execute("INSERT OR IGNORE INTO runs VALUES(?,?)",(denied_run,packed({"kind":"recorded_http_decisions","source":run})))
        for pos,item in enumerate(rows(rejections),1):
            detail=item["response"]["detail"]
            record={**item,"key":hashlib.sha256((item["id"]+detail["code"]).encode()).hexdigest()[:20],
                    "answer":detail["message"],"done":False,"done_s":item["elapsed_s"],"fixture":None,"primer":"",
                    "trace":{"http_status":item["status"],"server_code":detail["code"]}}
            save(db,denied_run,pos,record)
            db.execute("UPDATE attempts SET outcome=? WHERE run=? AND position=?",(detail["code"],denied_run,pos))
    for reader,filename in (("reader4","reader4.jsonl"),("reader27","reader27.jsonl"),("final","judgments.json")):
        document=path/filename
        if not document.is_file():
            continue
        grades=(json.loads(document.read_bytes()).items() if reader=="final" else
                ((row["key"],row) for row in rows(document)))
        for key,grade in grades:
            match=db.execute("SELECT position,answer FROM attempts WHERE run=? AND condition_key=?",(run,key)).fetchone()
            if not match or hashlib.sha256((match[1] or "").encode()).hexdigest()!=grade["answer_sha256"]:
                raise ValueError(f"{reader} judgment / answer hash mismatch in {key}")
            db.execute("INSERT OR REPLACE INTO reviews VALUES(?,?,?,?,?,?)",(run,match[0],reader,grade["grade"],grade.get("reason",""),grade["answer_sha256"]))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("database",type=Path);p.add_argument("--history",action="store_true")
    p.add_argument("--run",nargs=2,action="append",metavar=("NAME","PATH"))
    args=p.parse_args();args.database.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(args.database) as db:
        db.execute("PRAGMA foreign_keys=ON");db.executescript(SCHEMA)
        if args.history:history(db)
        for name,path in args.run or []:current(db,Path(path),name)
        print(dict(zip(("attempts","answers","queries","reviews","workbooks"),[db.execute(q).fetchone()[0] for q in (
            "SELECT count(*) FROM attempts","SELECT count(*) FROM attempts WHERE answer_sha256 IS NOT NULL","SELECT count(*) FROM queries",
            "SELECT count(*) FROM reviews","SELECT count(*) FROM workbooks")])))
        if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise RuntimeError("Evaluation ledger integrity check failed")


if __name__=="__main__":main()

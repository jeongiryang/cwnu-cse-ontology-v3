"""Copy complete journal lines into a verified private snapshot and append them to the QA ledger."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tarfile
from tempfile import TemporaryDirectory

PREVIOUS="7a07f95aba2c9fdf89a41816cced4a3e41231825"
CANDIDATE="a38889cbee4aa19a17962972451c120c8fde25df"
RUNS=[f"{lane}-{build}" for build,lanes in (
    (PREVIOUS,("rooms-legacy","rooms-independent","audit-fresh","audit-extra","internal","historic-rooms","historic-boundary")),
    (CANDIDATE,("audit-legacy","audit-prepared","audit-fresh","audit-extra","internal","historic-rooms","historic-boundary"))) for lane in lanes]
NAMES=("cases.json","sheets.json","health.json","manifest.json","issued.jsonl","responses.jsonl","workbooks.jsonl","capture-seal.json","rejections.jsonl","result.json")
REVIEWS=("grading-cases.json","judgments.json","reader4.jsonl","reader27.jsonl")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def add(tar,name,data):
    entry=tarfile.TarInfo(name)
    entry.size=len(data)
    entry.mode=0o600
    tar.addfile(entry,io.BytesIO(data))


def snapshot(root,archive,graded=False):
    meta={"created_utc":datetime.now(timezone.utc).isoformat(),"runs":{},"members":{}}
    temp=archive.with_suffix(".pending")
    with tarfile.open(temp,"w:gz",compresslevel=3) as tar:
        for run in RUNS:
            directory=root/run
            if not (directory/"responses.jsonl").is_file():continue
            data=(directory/"responses.jsonl").read_bytes()
            saved=data[:data.rfind(b"\n")+1]
            meta["runs"][run]=saved.count(b"\n")
            if graded and (directory/"capture-seal.json").is_file():
                judgments=json.loads((directory/"judgments.json").read_bytes())
                if len(judgments)!=meta["runs"][run]:raise ValueError("Incomplete final grades at "+run)
            for name in (NAMES+REVIEWS if graded else NAMES):
                file=directory/name
                if not file.is_file():continue
                value=saved if name=="responses.jsonl" else file.read_bytes()
                if name.endswith(".jsonl"):value=value[:value.rfind(b"\n")+1]
                if name=="capture-seal.json" and json.loads(value)["sha256"]!=digest(saved):continue
                member=run+"/"+name
                meta["members"][member]=digest(value)
                add(tar,member,value)
        add(tar,"checkpoint.json",json.dumps(meta,ensure_ascii=False).encode())
    temp.replace(archive)
    print("Snapshot of",sum(meta["runs"].values()),"student first attempts in",len(meta["runs"]),"arms")


def ingest(archive,db_path):
    from evaluation.qa_ledger import SCHEMA,current
    with TemporaryDirectory(prefix="curriculum-qa-checkpoint-") as temp,tarfile.open(archive,"r:gz") as tar:
        root=Path(temp);meta=json.load(tar.extractfile("checkpoint.json"))
        members={m.name:m for m in tar.getmembers()}
        if set(members)!=(set(meta["members"])|{"checkpoint.json"}) or not set(meta["runs"])<=set(RUNS):
            raise ValueError("Unexpected checkpoint members or runs")
        for name,expected in meta["members"].items():
            run,file=name.split("/")
            if run not in meta["runs"] or file not in NAMES+REVIEWS or not members[name].isfile():
                raise ValueError("Unexpected file in checkpoint")
            data=tar.extractfile(members[name]).read()
            if digest(data)!=expected:raise ValueError("Checkpoint digest mismatch")
            (root/run).mkdir(exist_ok=True)
            (root/run/file).write_bytes(data)
        with closing(sqlite3.connect(db_path,timeout=60)) as db,db:
            db.execute("PRAGMA foreign_keys=ON");db.executescript(SCHEMA)
            for run,n in meta["runs"].items():
                if n!=(root/run/"responses.jsonl").read_bytes().count(b"\n"):raise ValueError("Checkpoint count mismatch")
                has_final=db.execute("SELECT 1 FROM reviews WHERE run=? AND reader='final' LIMIT 1",(run,)).fetchone()
                if has_final and not (root/run/"judgments.json").is_file():
                    continue
                current(db,root/run,run)
            if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("SQLite verification failed")
            params=tuple(meta["runs"])
            filters=",".join("?" for _ in params)
            counts=[db.execute(f"SELECT COUNT(*) FROM {table} WHERE run IN ({filters})",params).fetchone()[0]
                    for table in ("attempts","queries","workbooks","workbook_queries")]
        print("Verified ledger. First attempts, executed queries, uploads and upload queries:",counts)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=("snapshot","ingest"));p.add_argument("source",type=Path);p.add_argument("target",type=Path)
    args=p.parse_args()
    (snapshot if args.action=="snapshot" else ingest)(args.source,args.target)

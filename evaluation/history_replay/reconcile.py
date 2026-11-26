"""Link every saved attempt to the full replay, including primer-only and upload-only checks."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from evaluation.history_replay.inventory import ROOT, build, write


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def rows(path):
    op = gzip.open if path.suffix == ".gz" else open
    with op(path, "rt", encoding="utf8") as source:
        yield from (json.loads(line) for line in source if line.strip())


def form_key(form):
    # FastAPI's omitted checkbox and department defaults on the historic CSE form.
    defaults = {"complete":"true","english_exempt":"false","international":"false","department":"컴퓨터공학과"}
    return json.dumps({**defaults, **{k:str(v).lower() if isinstance(v,bool) else str(v) for k,v in form.items()}},
                      ensure_ascii=False, sort_keys=True)


def inventory():
    reports = ROOT / "reports"
    folders = [ROOT/"evaluation"/name for name in ("university","audit_split","additional_holdout","internal_followup")]
    room_root = reports/"university-2026/context/verified"
    material = [("legacy",reports/"history-replay/manifest.json.gz"),
                *((p.name,p/"cases.json") for p in folders),
                *(("room",room_root/s/"cases.json") for s in ("development","retest","attached"))]
    cases = {}
    for group, path in material:
        for r in read(path):
            if r["key"] in cases:raise ValueError("Ambiguous corpus key "+r["key"])
            cases[r["key"]] = {**r, "suite":group}
    if len(cases)!=6207:raise ValueError("Incorrect frozen denominator")
    books = {}
    for path in [reports/"history-replay/workbooks.json.gz",*(p/"sheets.json" for p in folders),
                 folders[0]/"file-dialogues-sheets.json",room_root/"day-night/sheets.json"]:
        data = read(path)
        for spec in data.values() if isinstance(data,dict) else data:
            ident = spec["id"]
            if ident in books and (books[ident]["sha256"],form_key(books[ident]["form"])) != (spec["sha256"],form_key(spec["form"])):
                raise ValueError("Conflicting historical workbook "+ident)
            books[ident] = spec
    return cases,books


def history(c, all_cases):
    if "prior_keys" in c:
        return tuple(all_cases[key]["question"] for key in c["prior_keys"])
    return (c["primer"],) if c.get("primer") else ()


def reconcile(database, output):
    output.mkdir(parents=True, exist_ok=True)
    original = output/"original-index"
    build(original)
    cases,books = inventory()
    # The original index reconstructs attachment and primer choices from the raw transport records.
    linked = {}
    for row in rows(original/"attempts.jsonl.gz"):
        if row.get("record_key"):
            identity = (row["source"],row["line"],row["record_key"],row["id"],row["input"])
            if identity in linked:raise ValueError("Duplicate historical attempt "+str(identity[:3]))
            linked[identity] = row["key"]
    covered = {}
    primer_hosts = defaultdict(list)
    for key,c in cases.items():
        covered[c["question"],c.get("fixture"),history(c,cases)] = key
        if c.get("primer") and "prior_keys" not in c:
            primer_hosts[c["primer"],c.get("fixture")].append(key)
    supplement = []
    for (q,fx),hosts in primer_hosts.items():
        if (q,fx,()) not in covered:
            key = "primer-"+sha256(json.dumps([q,fx],ensure_ascii=False).encode()).hexdigest()[:20]
            supplement.append({"key":key,"question":q,"fixture":fx,"primer":"","hosts":hosts})
            covered[q,fx,()] = key
    expansion = ROOT/"evaluation/campus_breadth/cases.json"
    if expansion.exists():
        for c in read(expansion):
            sequence=(c["primer"],) if c.get("primer") else ()
            covered.setdefault((c["question"],c.get("fixture"),sequence),c["key"])
            if sequence:
                covered.setdefault((c["primer"],c.get("fixture"),()),"campus-first-"+c["key"])
    replacements=ROOT/"evaluation/university/unseen-replacements.json"
    if replacements.is_file():
        for c in read(replacements):
            covered.setdefault((c["question"],c.get("fixture"),()),c["key"])
    rejected = []
    counts = Counter()
    example = {}
    boundary = ROOT/"reports/university-2026/context/boundary"
    boundary_rows = {r["question"] for p in ("responses.jsonl","rejections.jsonl") for r in rows(boundary/p)}
    conditions = {k:{"question":c["question"],"id":c["id"],"fixture":c.get("fixture"),
                     "history":history(c,cases),"suite":c["suite"],"key":k} for k,c in cases.items()}
    used_books = {c.get("fixture") for c in cases.values()} - {None}
    source_db = database.resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(source_db,uri=True)) as db, gzip.open(output/"attempt-links.jsonl.gz","wt",encoding="utf8") as links:
        db.execute("BEGIN")
        sql = """SELECT run,position,case_id,condition_key,fixture,question,primer,outcome,answer_sha256,
                   json_extract(original_json,'$.record_key'),json_extract(original_json,'$.source'),
                   json_extract(original_json,'$.line'),json_extract(original_json,'$.prior_keys') FROM attempts ORDER BY run,position"""
        for run,pos,item,key,fx,q,prior,outcome,answer_hash,raw_id,src,line,keys in db.execute(sql):
            fx = Path(fx).stem if fx else None
            old_key = linked.get((src,line,raw_id,item,q))
            if old_key:
                target = old_key
                if cases[target]["question"]!=q:raise ValueError("Original question changed")
                kind = "archived_question"
            elif outcome=="file_result" or fx and (not q or "/workbooks.jsonl" in run or (item or "").endswith(("/file","-file"))):
                target = fx
                kind = "upload"
                if fx not in books:rejected.append([run,pos,"unknown_workbook",fx])
            elif ("-limit" in run or "-boundary-" in run) and q in boundary_rows:
                target = item
                kind = "room_limit" if outcome=="room_limit" else "room_boundary_turn"
            else:
                if keys is not None:
                    sequence = tuple(cases[k]["question"] for k in json.loads(keys))
                else:
                    sequence = (prior,) if prior else ()
                target = covered.get((q,fx,sequence))
                kind = "primer" if run.endswith("/primer") or (item or "").endswith("/prior") else "matched_question"
                if kind=="primer" and key in cases and key!=target and (cases[key].get("primer")!=q or cases[key].get("fixture")!=fx):
                    rejected.append([run,pos,"different_parent_primer",key,target])
                if key in cases and kind!="primer" and (target != key or history(cases[key],cases)!=sequence):
                    rejected.append([run,pos,"condition_key_mismatch",key,target])
                if not target:rejected.append([run,pos,"missing_condition",q,fx,sequence])
            counts[kind] += 1
            example.setdefault(target,[run,pos])
            links.write(json.dumps([run,pos,kind,target,answer_hash],ensure_ascii=False,separators=(",",":"))+"\n")
        for run,ident,digest,form in db.execute("SELECT run,id,digest,form_json FROM workbooks"):
            book=books.get(ident)
            if not book or book["sha256"]!=digest or form_key(book["form"])!=form_key(json.loads(form)):
                rejected.append([run,ident,"workbook_bytes_or_form_mismatch"])
        attempts,distinct = db.execute("SELECT count(*),count(distinct question) FROM attempts").fetchone()
        captures = db.execute("SELECT count(*) FROM workbooks").fetchone()[0]
        assert sum(counts.values()) == attempts
    supplementary_books = {k:v for k,v in books.items() if k not in used_books}
    for x in supplement:x["first_saved_location"]=example.get(x["key"])
    write(output/"primer-review.json",supplement)
    write(output/"extra-upload-checks.json",supplementary_books)
    write(output/"frozen-conditions.json",list(conditions.values()))
    write(output/"unmatched.json",rejected)
    result={"saved_attempts":attempts,"distinct_input_strings_including_upload_metadata":distinct,"attempts_by_kind":dict(counts),
            "full_study":len(cases),"standalone_primer_checks":len(supplement),"recorded_workbook_results":captures,
            "known_workbooks":len(books),"supplementary_uploads":len(supplementary_books),"original_archive_links":len(linked),
            "unmatched_records":len(rejected)}
    write(output/"coverage.json",result)
    print(json.dumps(result,ensure_ascii=False))
    if rejected:raise ValueError("Unmatched original conditions; see unmatched.json")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database",type=Path);parser.add_argument("output",type=Path)
    reconcile(**vars(parser.parse_args()))

"""Reuse an evaluator vote only for byte-identical answers, reference packets and workbook decisions."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

from evaluation.grounded_writer.review import grade_input, read_jsonl, references
from evaluation.audit_split.thesis_references import RULES as THESIS_ERRATA
from evaluation.history_replay.replay import append


def compact(item):
    return json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def workbooks(d):
    result={}
    for row in read_jsonl(d/"workbooks.jsonl"):
        decision={k:v for k,v in row["actual"].items() if k!="audit_trace"}
        result[row["id"]]=sha256(compact([row["sha256"],row["form"],decision])).hexdigest()
    return result


def independent_references(path):
    return {r["key"]:{"references":[r["expected"]],"after":{"current":r["expected"]}} for r in json.loads(path.read_bytes())}


def reuse(run, archives, cases=None):
    refs=independent_references(cases) if cases else references();source=read_jsonl(run/"responses.jsonl");books=workbooks(run)
    filled={reader:{r["key"] for r in read_jsonl(run/f"{reader}.jsonl")} if (run/f"{reader}.jsonl").exists() else set()
            for reader in ("reader4","reader27")}
    audit=[]
    for archive in archives:
        previous={r["key"]:r for r in read_jsonl(archive/"responses.jsonl")}
        old_books=workbooks(archive)
        if cases:
            previous_refs=independent_references(archive/"grading-cases.json")
        else:previous_refs=refs
        if (archive/"assessment.json.gz").is_file():
            records=json.loads(gzip.decompress((archive/"assessment.json.gz").read_bytes()))
        else:
            records={f"{reader}.jsonl":read_jsonl(archive/f"{reader}.jsonl") for reader in filled}
        votes={reader:{r["key"]:r for r in records[f"{reader}.jsonl"]} for reader in filled}
        for row in source:
            key=row["key"]
            # Earlier votes do not identify the rubric used for the corrected thesis questions.
            if key in THESIS_ERRATA:continue
            old=previous.get(key)
            if not old or not row.get("done") or not old.get("done"):continue
            if any(row[f]!=old[f] for f in ("id","question","primer","fixture","answer")):continue
            if row["fixture"] and books.get(row["fixture"])!=old_books.get(row["fixture"]):continue
            if row["primer"] and (row.get("prior") or {}).get("answer")!=(old.get("prior") or {}).get("answer"):continue
            if (row.get("trace") or {}).get("document","excerpt")!=(old.get("trace") or {}).get("document","excerpt"):continue
            packet=grade_input(row,refs[key])
            if key not in previous_refs or packet!=grade_input(old,previous_refs[key]):continue
            answer_sha=sha256(row["answer"].encode()).hexdigest()
            for reader,done in filled.items():
                v=votes[reader].get(key)
                if key in done or not v or v["answer_sha256"]!=answer_sha:continue
                append(run/f"{reader}.jsonl",{**v,"reused_from":archive.name,
                       "identical_grading_packet_sha256":sha256(compact(packet)).hexdigest()})
                done.add(key);audit.append((reader,key))
    print("Identical historical review packets reused",len(audit))


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("run",type=Path)
    parser.add_argument("archives",type=Path,nargs="+");parser.add_argument("--cases",type=Path)
    a=parser.parse_args();reuse(a.run,a.archives,a.cases)

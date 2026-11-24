"""Compute a truly unseen stratum while preserving the original 500-question result."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
from evaluation.university.report import read, read_jsonl, summary, write

ROOT=Path(__file__).resolve().parents[2]


def combine(bank,extra,out):
    sealed=read(ROOT/"evaluation/university/unseen-manifest.json")
    rows=[];marks={};input_text=set()
    for path,wanted in ((bank,sealed["original_bank_sha256"]),(extra,sealed["cases_sha256"])):
        if sha256((path/"cases.json").read_bytes()).hexdigest()!=wanted:raise ValueError("Sealed input hash mismatch")
        cases=read(path/"cases.json");seen=read_jsonl(path/"responses.jsonl");g=read(path/"judgments.json")
        if [r["key"] for r in cases]!=[r["key"] for r in seen] or len(cases)!=len(g):raise ValueError("Incomplete stratum")
        for case,r in zip(cases,seen):
            if case["id"] in sealed["previously_exercised_in_room_limit_test"]:continue
            for field in ("key","question","fixture","primer"):
                if case[field]!=r[field]:raise ValueError("Student condition changed")
            if r["question"] in input_text or r["key"] in marks:raise ValueError("Duplicate question")
            if g[r["key"]]["answer_sha256"]!=sha256(r["answer"].encode()).hexdigest():raise ValueError("Answer hash mismatch")
            input_text.add(r["question"]);marks[r["key"]]=g[r["key"]];rows.append(r)
    by_key={r["key"]:r for r in rows}
    if len(rows)!=500 or len({r["build"] for r in rows})!=1:raise ValueError("Unseen stratum mixes builds or changed size")
    write(out,{"build":rows[0]["build"],"basis":sealed,"overall":summary(list(by_key),by_key,marks,by_key),
          "sources":dict(Counter("additional" if r["id"].startswith("UNSEEN-") else "original" for r in rows)),
          "errors":[{"id":r["id"],"question":r["question"],"answer":r["answer"],"judgment":marks[r["key"]]} for r in rows if marks[r["key"]]["grade"]!="P"]})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for arg in ("bank","extra","out"):parser.add_argument(arg,type=Path)
    a=parser.parse_args();combine(a.bank,a.extra,a.out)

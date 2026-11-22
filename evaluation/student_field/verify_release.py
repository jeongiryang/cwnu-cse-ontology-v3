"""Cross-check sealed student UI results, reviewed scores and archived actual answers."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import subprocess

from evaluation.qa_history import HISTORY,archived
from .assess import loadrun
from .teacher import HERE,OUT,ROOT,read,save


BANKS={"630":"legacy630","common":"common40","500":"first500","100":"blind100",
       "50":"confirmation50","20":"external20","8":"unseen8","6":"challenge6","noise":"ambiguity48","bounds":"boundaries24",
       "terms":"department-terms12","repeat":"repetition24"}


def verify(tag,revision,banks):
    index={r["raw"]:r for r in read(HISTORY/"index.json")["runs"]}
    result={};workbooks=set()
    for suffix in banks:
        bank=BANKS[suffix];run=tag+"-"+suffix
        questions,rows=loadrun(run,bank)
        marks=read(OUT/(run+"-judgments.json"));report=read(OUT/(run+"-summary.json"))
        meta=read(OUT/(run+"-run.json"));raw=OUT/(run+".jsonl")
        assert meta["product"]==revision and report["product"]==revision
        catalog=ROOT/"evaluation/benchmark630/cases.json" if suffix=="630" else ROOT/"evaluation/policy_compare/holdout.json" if suffix=="common" else HERE/(bank+".json")
        assert sha256(catalog.read_bytes()).hexdigest()==meta["bank_hash"]
        assert len(rows)==meta["n"]==report["n"] and set(rows)==set(marks)
        assert dict(Counter(v["grade"] for v in marks.values()))==report["grades"]
        captured=list(archived(HISTORY/index[raw.relative_to(ROOT).as_posix()]["archive"]))
        chat={r["id"]:r for r in captured if not r["id"].endswith(("/prior","/file"))}
        assert set(chat)==set(rows)
        for q in questions:
            r=rows[q["id"]];a=chat[q["id"]]
            assert q["question"]==r["question"]==a["input"] and a.get("answer")==r.get("text")
            if r["outcome"]=="done":
                assert r["wire_matches_ui"] and r["text"].strip() and 0<=r["first_text_ms"]<=r["total_client_ms"]
            if r.get("audit"):
                book=r['audit']['fixture'];workbooks.add(book)
                assert any(x['id']==r['id']+'/file' for x in captured)
        result[suffix]=dict(attempts=len(rows),grades=report["grades"],archived_chat=len(chat),file_submissions=report["file_uploads"])
    vocabulary=subprocess.check_output(["git","show",revision+":data/query-vocabulary.json"],cwd=ROOT)
    version=json.loads(vocabulary)["revision"]
    graph=read(OUT/f"graph-verification-v{version}.json")
    assert graph["vocabulary_sha256"]==sha256(vocabulary).hexdigest()
    audit=OUT/f"graph-path-audit-v{version}.json"
    cells=read(audit if audit.exists() else OUT/"graph-path-audit.json")
    assert graph["source_links"]==cells["total"]==cells["matched"] and all(x["matched"] for x in cells["rows"])
    overlap=read(OUT/"isolation.json");assert all(not q["exact_normalized_overlaps"] for q in overlap["banks"].values())
    assert all(not read(OUT/(key+'-source.json'))["differences"] for key in overlap["banks"])
    result=dict(product=revision,runs=result,first_attempts=sum(r['attempts'] for r in result.values()),
                distinct_uploaded_fixtures=len(workbooks),pdf_checked_links=cells["matched"])
    save(OUT/(tag+"-verification.json"),result)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("prefix");p.add_argument("revision");p.add_argument("banks",nargs="*")
    a=p.parse_args()
    if set(a.banks)-BANKS.keys():p.error("Unknown question bank")
    print(verify(a.prefix,a.revision,a.banks or BANKS))

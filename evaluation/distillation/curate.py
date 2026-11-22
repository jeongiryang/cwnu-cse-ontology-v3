"""Rebuild the supervised corpus only from reviewed, byte-identical teacher answers."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
from pypdf import PdfReader

from .collect import ROOT,OUT,read,normalized

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def main():
    requests={r["id"]:r for r in read(OUT/"requests.json")}
    raw={r["id"]:r for r in map(json.loads,(OUT/"teacher.jsonl").read_text(encoding="utf8").splitlines())}
    reviews=read(OUT/"teacher-review.json")
    assert set(requests)==set(raw)==set(reviews)
    pdf=ROOT/"sources/curriculum-2026.pdf"
    assert sha(pdf.read_bytes())==read(ROOT/"reports/coverage.json")["manifest"]["source_sha256"]
    pages=[normalized(p.extract_text()) for p in PdfReader(pdf).pages]
    graph={n["id"]:n["properties"] for n in json.load(gzip.open(ROOT/"data/curriculum.json.gz"))["nodes"]}
    interviews={r["id"]:r for r in read(ROOT/"evaluation/questions.json") if "interview_answer" in r}
    professors=(ROOT/"evaluation/professor-public-dev.yaml").read_text(encoding="utf8")
    accepted=[]
    for key,q in requests.items():
        capture=raw[key];review=reviews[key];answer=capture["text"]
        assert sha(answer.encode())==review["answer_sha256"]
        if not review["accept"]:continue
        if capture.get("http_status")!=200 or not answer.strip():raise ValueError(key)
        refs=list(q.get("source_ids",[]))
        for attr in [*q.get("sources",[]),*review.get("extra_sources",[])]:
            if attr.startswith("TA-"):
                assert attr in interviews
                refs.append(attr);continue
            if attr.startswith("COMMON-"):
                assert attr in professors
                refs.append(attr);continue
            kind,_,term=attr.partition(":")
            rows=[r for r in graph.values() if r.get("kind")==kind and (not term or term in r["name"] or term in r["text"])]
            assert rows,(key,attr)
            refs.extend(r["id"] for r in rows)
        assert refs,key
        if q["kind"] in ("catalog","sum"):
            source=[graph[ident] for ident in q["source_ids"]]
            assert all(r["course_code"].lower() in pages[r["excerpt_page"]-1] for r in source),key
            expected={"sum":sum(r["credits"] for r in source)} if q["kind"]=="sum" else {k:source[0][k] for k in q["fields"]}
            assert expected==q["reference"],key
        accepted.append({"id":key,"question":q["question"],"answer":answer,"kind":q["kind"],"fields":q.get("fields",[]),
                         "source_ids":list(dict.fromkeys(refs)),"answer_sha256":review["answer_sha256"]})
    (OUT/"verified.json").write_text(json.dumps(accepted,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    print("verified", len(accepted), "of", len(raw), Counter(r["kind"] for r in accepted))

if __name__=="__main__":main()

"""Ensure matched submissions, held-out separation, artifact identity, and cache privacy."""
import hashlib
import json
import re
import subprocess

from .assess import BANK,EXPECTED,OUT,ROOT,RUNS,bank_for,capture,comparisons,datasets,fingerprint,records,read
from .collect import normalized

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify_inputs():
    train_dir=ROOT/"lab/distilled/artifact"
    spec=read(train_dir/"training.json")
    assert spec["adapter_sha256"]==digest(train_dir/"adapter.safetensors")
    assert spec["teacher_sha256"]==digest(OUT/"verified.json")
    training={r["id"]:r for r in read(OUT/"verified.json")}
    teacher={x["id"]:x for x in map(json.loads,(OUT/"teacher.jsonl").read_text(encoding="utf8").splitlines())}
    review=read(OUT/"teacher-review.json")
    assert set(review)==set(teacher)
    assert {k for k,v in review.items() if v["accept"]}==set(training)
    for k,decision in review.items():
        assert decision["reason"] and decision["answer_sha256"]==hashlib.sha256(teacher[k]["text"].encode()).hexdigest()
    allq=[q for s in BANK for q in bank_for(s).values()]
    bank_text={normalized(q["question"]) for q in allq}
    train_q={normalized(q["question"]) for q in read(OUT/"requests.json")}
    assert not train_q.intersection(bank_text)
    assert set(spec["train"]).isdisjoint(spec["dev"])
    assert set(spec["train"])|set(spec["dev"])==set(training)
    assert {r["id"] for r in read(ROOT/"data/distilled-evidence.json")}==set(spec["train"])
    assert all(t["answer"]==teacher[k]["text"] and t["answer_sha256"]==hashlib.sha256(t["answer"].encode()).hexdigest()
               for k,t in training.items())
    assert {r["id"] for r in read(OUT/"requests.json")}==set(teacher)
    dirs=("curriculum","web","data","lab/distilled")
    diff=lambda *args:subprocess.check_output(["git","diff",*args],cwd=ROOT)
    if diff("fc4dfc5","--",*dirs).strip():
        path="curriculum/distilled_rules.py"
        assert diff("--name-only","fc4dfc5","9e7e030","--",*dirs).decode().splitlines()==[path]
        def frozen(ref):
            return subprocess.check_output(["git","show",ref+":"+path],cwd=ROOT).decode("utf8")
        old,new=frozen("fc4dfc5"),frozen("9e7e030")
        fix="from .retrieval import norm\n"
        assert fix not in old and new.count(fix)==1 and new.replace(fix,"")==old
        assert not diff("9e7e030","--",*dirs).strip(),"working release diverges from the measured repair"
    manifest=read(OUT/"first-run-manifest.json")
    assert manifest["adapter_sha256"]==spec["adapter_sha256"]
    assert set(manifest["runs"])==set(RUNS)
    for run,item in manifest["runs"].items():
        assert digest(OUT/(run+".jsonl"))==item["sha256"],run
    return spec

def main(release=False):
    spec=verify_inputs()
    prefix="release-" if release else ""
    judged=read(OUT/(prefix+"judgments.json"))
    fixtures={f["id"]:f for f in read(ROOT/"evaluation/benchmark630/sheets/cases.json")}
    shared_grades={}
    for name in comparisons(release):
        file=OUT/(capture(name,release)+".jsonl");rs=records(file);s=name.split("-")[1];q=bank_for(s)
        if name=="teacher-holdout":
            assert set(rs)==set(list(q)[:27])
            assert all(r.get("posted") for r in rs.values() if r["outcome"]=="done")
        else:
            assert len(rs)==EXPECTED[s] and set(rs)==set(q)
            lines=[json.loads(l) for l in file.read_text(encoding="utf8").splitlines()]
            keys=[x["key"] for x in lines if x.get("event")=="start"]
            assert len(keys)==len(set(keys))==len(rs) and set(keys)==set(rs)
            assert lines[0]["sha256"]==digest(ROOT/"evaluation"/BANK[s])
            assert set(lines[0]["models"].values())=={"qwen3.8:27b-q4_K_M"}
        assert "audit_id" not in file.read_text(encoding="utf8")
        for k,r in rs.items():
            if r["outcome"]=="done":
                assert r.get("text") and 0<=r["first_text_ms"]<=r["total_client_ms"]+1,(name,k)
                if not name.startswith("teacher"):assert r["wire_matches_ui"]
                key=(k,fingerprint(r["text"]))
                score=judged[name][k]["grade"]
                assert shared_grades.setdefault(key,score)==score,(name,k)
            if q[k].get("fixture") and r["outcome"]=="done":
                audit=r["audit"];f=fixtures[q[k]["fixture"]];actual=audit["actual"]
                assert audit["fixture"]==f["id"] and audit["visible"],(name,k)
                matched=actual["status"]==f["expected"]
                rows={row["key"]:row for row in actual["rules"]}
                for key,fields in f["rules"].items():
                    for field,expected in fields.items():
                        value=rows.get(key,{}).get(field)
                        if isinstance(value,list) and isinstance(expected,list):matched &= sorted(value)==sorted(expected)
                        else:matched &= value==expected
                if f.get("issue"):
                    matched &= any(f["issue"] in issue["reason"] for issue in actual["issues"])
                assert matched==(not audit["differences"]),(name,k)
            student=(r.get("terminal") or {}).get("trace",{}).get("student",{}).get("adapter")
            if student:assert name.startswith("student") and student==spec["adapter_sha256"]
            if name.startswith("student"):
                assert "verified_teacher" not in (r.get("terminal") or {}).get("trace",{}).get("routes",[]),(name,k)
            if name.startswith("student") and judged[name][k]["grade"]!="P":
                assert all(judged[name][k].get(col) for col in ("stage","reason","observation"))
        print(name,len(rs),flush=True)
    for s in datasets(release):
        left,right=[records(OUT/(capture(m+"-"+s,release)+".jsonl")) for m in ("base","student")]
        for k,q in bank_for(s).items():
            if q.get("fixture") and left[k].get("audit") and right[k].get("audit"):
                assert left[k]["audit"]["actual"]==right[k]["audit"]["actual"],(s,k)
    for name in (prefix+"remaining.md","release.md" if release else "README.md",prefix+"items.md"):
        assert (OUT/name).stat().st_size>300
    if release:
        teacher={row["id"]:row["answer"] for row in read(OUT/"verified.json")}
        samples=read(OUT/"style-identity.json")
        assert {row["id"] for row in samples}==set(spec["train"]) and len(samples)==len(spec["train"])
        for row in samples:
            original=teacher[row["id"]]
            assert row["teacher_characters"]==len(original)
            assert row["teacher_sha256"]==hashlib.sha256(original.encode()).hexdigest()
            assert row["teacher_body_identical"] and "verified_teacher" in row["routes"],row["id"]
        longest=max(samples,key=lambda row:row["teacher_characters"])
        screen=records(OUT/"style-screen.jsonl")[longest["id"]]
        assert screen["outcome"]=="done" and screen["wire_matches_ui"] and screen["chunks"]>1
        assert screen["text"].startswith(teacher[longest["id"]])
        assert hashlib.sha256(screen["text"].encode()).hexdigest()==longest["displayed_sha256"]
    print("Adapter and response identity verified.")

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--release",action="store_true")
    main(parser.parse_args().release)

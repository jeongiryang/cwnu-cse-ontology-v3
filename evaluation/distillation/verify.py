"""Ensure matched submissions, held-out separation, artifact identity, and cache privacy."""
import hashlib
import json
import re
import subprocess

from .assess import BANK,EXPECTED,OUT,ROOT,RUNS,bank_for,records,read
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
    for attr in ("curriculum","web","data","lab/distilled"):
        assert not subprocess.check_output(["git","diff","fc4dfc5","--",attr],cwd=ROOT).strip(),attr
    return spec

def main():
    spec=verify_inputs()
    judged=read(OUT/"judgments.json")
    fixtures={f["id"]:f for f in read(ROOT/"evaluation/benchmark630/sheets/cases.json")}
    for name in RUNS:
        file=OUT/(name+".jsonl");rs=records(file);s=name.split("-")[1];q=bank_for(s)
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
    for s in BANK:
        left,right=[records(OUT/(m+"-"+s+".jsonl")) for m in ("base","student")]
        for k,q in bank_for(s).items():
            if q.get("fixture") and left[k].get("audit") and right[k].get("audit"):
                assert left[k]["audit"]["actual"]==right[k]["audit"]["actual"],(s,k)
    for name in ("remaining.md","README.md","items.md"):
        assert (OUT/name).stat().st_size>300
    print("Adapter and response identity verified.")

if __name__=="__main__":main()

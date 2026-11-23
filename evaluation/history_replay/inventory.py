"""Recover executed prompts, their input files and previous turns from the frozen QA archive."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
ARCHIVE = REPORTS / "qa-history/runs"
def read(path):
    return json.loads(path.read_bytes())
def signature(question, fixture, primer):
    raw=json.dumps([question, fixture, primer], ensure_ascii=False, separators=(",",":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:20]
def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8", newline="\n")
def rows(path):
    if path.suffix == ".json":
        data = read(path)
        return dict(enumerate(data if isinstance(data,list) else [data],1))
    with path.open("rb") as f:
        return {i: json.loads(line) for i,line in enumerate(f,1) if line.strip()}
def fixtures():
    files = [ROOT/"evaluation/benchmark630/sheets/cases.json",*sorted((ROOT/"evaluation/student_field/sheets").glob("*-cases.json"))]
    out = {}
    for source in files:
        for r in read(source):
            path=(source.parent/r["file"]).resolve()
            out[r["id"]] = {**r,"file":path.relative_to(ROOT).as_posix(),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
    for row in read(ROOT/"evaluation/public_demo/sheets.json"):
        origin = out[row["canonical"]]
        path=ROOT/"evaluation/public_demo/sheets"/(row["id"]+".xlsx")
        out[row["id"]] = {**origin, **row, "file":path.relative_to(ROOT).as_posix(),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
    portal = read(REPORTS/"student-field/teacher-personal-scenarios.json")
    for scenario in portal:
        ident=scenario["id"]
        path=ROOT/"evaluation/history_replay/fixtures"/(ident+".xlsx")
        total=sum(row[2] for row in scenario["rows"] if row[3] not in ("F","수강중"))
        grade="확인 필요" if not scenario["complete"] else scenario["expected"][0].split(".")[0]
        form={**out["XLS-01"]["form"],"complete":str(scenario["complete"]).lower()}
        out[ident]=dict(id=ident,title=scenario["title"],form=form,expected=grade,rules={"total":{"earned":total}},
                        file=path.relative_to(ROOT).as_posix(),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),reconstructed=True)
    return out
def load_banks():
    from evaluation.qa_history import banks
    byid,_=banks()
    return byid
def build(target, index_path=None):
    target.mkdir(parents=True,exist_ok=True)
    index_path=index_path or REPORTS/"history-replay/archive-index.json.gz"
    index_bytes=index_path.read_bytes()
    if index_path.suffix==".gz":index_bytes=gzip.decompress(index_bytes)
    index=json.loads(index_bytes)
    bank=load_banks(); books=fixtures(); cases={}; counts=Counter(); upload_history=Counter()
    def include(question,fixture,primer,ident,record,raw):
        if not isinstance(question,str) or not question.strip():raise ValueError(f"Missing recorded question {ident}")
        if fixture and fixture not in books:raise ValueError(f"Unknown workbook {fixture}")
        sig=signature(question,fixture,primer)
        item=cases.setdefault(sig,dict(key=sig,id=ident,question=question,fixture=fixture,primer=primer,ids=[],sources=[],seen=0,systems=[],rubrics=[]))
        assert (question,fixture,primer)==(item["question"],item["fixture"],item["primer"])
        if ident not in item["ids"]:item["ids"].append(ident)
        if record["system"] not in item["systems"]:item["systems"].append(record["system"])
        group=record["source"].split("/");group=group[1] if len(group)>2 else "초기 평가"
        if group not in item["sources"]:item["sources"].append(group)
        item["seen"]+=1
        spec=bank.get(ident,{}).get(question,{})
        expected=spec.get("gold") or spec.get("reference") or record.get("expected") or raw.get("reference")
        if expected and expected not in item["rubrics"]:item["rubrics"].append(expected)
        return sig
    with gzip.open(target/"attempts.jsonl.gz","wt",encoding="utf-8",newline="\n") as refs:
        for entry in sorted(index["runs"],key=lambda entry:entry["archive"]):
            f=REPORTS/"qa-history"/entry["archive"]
            if hashlib.sha256(f.read_bytes()).hexdigest()!=entry["sha256"]:raise ValueError(f"Archived run changed: {f}")
            if f.relative_to(ARCHIVE).parts[0]=="history-replay":continue
            with gzip.open(f,"rt",encoding="utf-8") as stream:
                originals=None
                for line in stream:
                    a=json.loads(line); ident=a["id"];counts["archived"]+=1
                    if originals is None:originals=rows(ROOT/a["source"])
                    raw=originals[a["line"]]
                    fx=Path(a["workbook"]).stem if a.get("workbook") else None
                    if a.get("outcome")=="file_result" or ident.endswith("/file"):
                        if fx not in books:raise ValueError(f"Missing file form: {fx}")
                        upload_history[fx]+=1;continue
                    audit=raw.get("audit") or {}
                    if audit.get("fixture"):fx=Path(audit["fixture"]).stem
                    if a["system"]=="팀원" and not audit:fx=None
                    if raw.get("case") in books and str(raw.get("case")).startswith("PORT-"):
                        fx=raw["case"]
                    prior=raw.get("prior") or {}
                    primer=prior.get("question","") if isinstance(prior,dict) and not ident.endswith("/prior") else ""
                    sig=include(a["input"],fx,primer,ident,a,raw)
                    counts["archived_utterances"]+=1
                    refs.write(json.dumps({"key":sig,**a},ensure_ascii=False,separators=(",",":"))+"\n")
        for extra in read(ROOT/"evaluation/history_replay/recorded-smoke.json"):
            rec={"system":"우리","outcome":"done","purpose":"공개 배포 복구 점검","line":1,**extra}
            sig=include(rec["input"],None,"",rec["id"],rec,{})
            refs.write(json.dumps({"key":sig,**rec},ensure_ascii=False,separators=(",",":"))+"\n")
            counter="additional_pilot_attempts" if rec["id"]=="probe" else "additional_logged_smoke"
            counts[counter]+=1
    used=set(upload_history)|{x["fixture"] for x in cases.values() if x["fixture"]}
    write(target/"cases.json",list(cases.values()))
    write(target/"sheets.json",{key:books[key] for key in sorted(used)})
    write(target/"inventory.json",{**counts,"unique_questions":len({x["question"] for x in cases.values()}),
          "unique_scenarios":len(cases),"with_file":sum(bool(x["fixture"]) for x in cases.values()),
          "with_primer":sum(bool(x["primer"]) for x in cases.values()),"distinct_workbooks":len(used),
          "archived_workbook_events":sum(upload_history.values()),"source_index_sha256":hashlib.sha256(index_bytes).hexdigest()})
    print((target/"inventory.json").read_text(encoding="utf-8"))

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("target",type=Path);parser.add_argument("--archive-index",type=Path)
    args=parser.parse_args();build(args.target,args.archive_index)

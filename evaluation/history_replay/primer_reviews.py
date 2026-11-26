"""Grade the real first turn of each previously unscored two-turn scenario against original PDF cells."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from evaluation.additional_holdout.reference import Source, compact, write
from evaluation.history_replay.reconcile import inventory, rows

SUITES = {"audit_split":"fresh","additional_holdout":"extra","internal_followup":"internal"}


def references(directory):
    cases,_=inventory()
    source=Source()
    index=defaultdict(list)
    for (p,j),grid in source.tables.items():
        heads={compact(value):col for (row,col),(_,_,value) in grid.items() if row==0}
        if not {"과목명","학수번호"}<=heads.keys():continue
        codecol,namecol=heads["학수번호"],heads["과목명"]
        for (r,c),(_,_,v) in grid.items():
            if c==codecol and re.fullmatch(r"[A-Z]{2,6}\d{3,5}",compact(v)) and (r,namecol) in grid:
                index[p,compact(v)].append(((p,j,r,c),(p,j,r,namecol)))
    output=[]
    for s in json.loads((directory/"primer-review.json").read_bytes()):
        host=cases[s["hosts"][0]];suite=host["suite"]
        q=s["question"]; cells=[]
        if suite=="audit_split":
            facts=[]
            for code in host["source_key"][1:]:
                choices=[pair for p in sorted(set(host["pages"])) for pair in index[p,code]]
                names={compact(source.value(pair[1])) for pair in choices}
                if len(names)!=1:raise ValueError((code,choices))
                code_ref,name_ref=choices[0];cells.extend([code_ref,name_ref])
                facts.append(code+" "+source.value(name_ref).replace("\n"," "))
            expected="질문의 학수번호 순서대로 "+", ".join(facts)+"."
        elif suite=="additional_holdout":
            a=host["source_key"][1]
            code=next(tuple(ref) for ref in host["cells"] if compact(source.value(ref))==a)
            p,j,r,c=code
            grid=source.tables[p,j];head={compact(v):col for (row,col),(_,_,v) in grid.items() if row==0}
            name=(p,j,r,head["과목명"]);cells=[code,name]
            if "이론 시수" in q:
                ref=(p,j,r,head["학점/시수"]+1);cells.append(ref)
                expected=source.value(name)+" 이론 "+source.value(ref)+"시수."
            elif "편성 학점" in q:
                ref=(p,j,r,head["학점/시수"]);cells.append(ref)
                expected=source.value(name)+" 편성 "+source.value(ref)+"학점."
            else:expected=a+"의 정식 과목명은 "+source.value(name)+"."
        elif suite=="internal_followup":
            if host["source_key"][0]=="MD":
                name,credit,*_=map(tuple,host["cells"])
                cells=[name,credit];expected=source.value(name)+" 마이크로디그리 이수학점 "+source.value(credit)+"학점."
            else:
                name,year,*_,total=map(tuple,host["cells"])
                if compact(source.value(year))!=str(host["source_key"][2]):raise ValueError("Different admission year")
                cells=[name,year,total]
                expected=f"{host['source_key'][2]}학번 {host['source_key'][1]} 졸업학점 {source.value(total)}학점."
        else:raise ValueError("Unexpected ungraded primer "+suite)
        output.append({**s,"id":"FIRST-"+host["id"],"suite":suite,"expected":expected,
                       "pages":sorted({c[0] for c in cells}),"cells":cells})
    bad=source.verify({tuple(v) for r in output for v in r["cells"]},{})
    if bad:raise ValueError(("PDF read-back mismatch",bad[:5]))
    write(directory/"primer-cases.json",output)
    print(len(output),"first-turn reference answers",len({tuple(v) for r in output for v in r["cells"]}),"verified PDF cells")


def extract(root, bank, output, build, retest=False):
    specs=json.loads(bank.read_bytes())
    runs={}
    for category,lane in SUITES.items():
        prefix="retest-" if retest else "" if lane=="internal" else "audit-"
        d=root/(prefix+lane+"-"+build)
        seal=json.loads((d/"capture-seal.json").read_bytes())
        if seal["sha256"]!=sha256((d/"responses.jsonl").read_bytes()).hexdigest():raise ValueError("Parent capture seal")
        runs[category]={r["key"]:r for r in rows(d/"responses.jsonl")}
    output.mkdir(parents=True,exist_ok=True)
    samples=[]
    for spec in specs:
        host=runs[spec["suite"]][spec["hosts"][0]]
        if host["primer"]!=spec["question"] or host["fixture"]!=spec["fixture"] or host["build"]!=build:
            raise ValueError("The measured primer did not match the original input")
        prior=host.get("prior")
        if prior is None:
            # Preserve an unavailable first attempt; never fill the gap with a retry or its follow-up answer.
            prior={"answer":"","first_s":None,"done_s":None,"done":False,"error":{"stage":"선행 대화","type":"unobserved"}}
        samples.append({**prior,**{k:spec[k] for k in ("id","key","fixture","question","primer")},
                        "build":build,"host_key":host["key"]})
    data="".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in samples).encode()
    log=output/"responses.jsonl"
    if log.exists() and log.read_bytes()!=data:raise ValueError("First-turn archive changed")
    log.write_bytes(data);write(output/"cases.json",specs);write(output/"sheets.json",{})
    write(output/"capture-seal.json",{"rows":len(samples),"sha256":sha256(data).hexdigest()})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);cmd=parser.add_subparsers(dest="cmd",required=True)
    a=cmd.add_parser("references");a.add_argument("directory",type=Path)
    a=cmd.add_parser("extract")
    for k in ("root","bank","output"):a.add_argument(k,type=Path)
    a.add_argument("build");a.add_argument("--retest",action="store_true")
    args=vars(parser.parse_args());task=args.pop("cmd")
    (references if task=="references" else extract)(**args)

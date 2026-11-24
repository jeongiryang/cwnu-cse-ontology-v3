"""Sequential HTTP capture and read-only overlays for the change of supported personal assessments."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

import httpx

from evaluation.audit_split.capture import Arm, records
from evaluation.campus_breadth.history_status import finding
from evaluation.history_replay.reconcile import form_key, inventory
from evaluation.history_replay.replay import read, upload
from evaluation.history_replay.verify_uploads import assess
from evaluation.university.report import distribution


def immutable(path,value):
    if path.exists():
        if read(path)!=value:raise ValueError("Different frozen material: "+str(path))
        return
    temp=path.with_suffix(".pending")
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    temp.replace(path)


def capture(directory, assets, release, build, url):
    manifest=read(assets/"manifest.json")
    for name,field in (("cases.json","cases_sha256"),("sheets.json","sheets_sha256")):
        if sha256((assets/name).read_bytes()).hexdigest()!=manifest[field]:raise ValueError("Changed "+name)
    cases=read(assets/"cases.json");directory.mkdir(parents=True,exist_ok=True)
    if len(cases)!=manifest["count"] or len({c["key"] for c in cases})!=len(cases):raise ValueError("Missing/duplicate questions")
    for file in ("cases.json","sheets.json","manifest.json"):immutable(directory/file,read(assets/file))
    with httpx.Client(base_url=url,timeout=60,trust_env=False) as client:
        arm=Arm(directory,client,build,release)
        health=arm.health()
        if set(health["models"].values())!={"qwen3.8:27b-q4_K_M"}:raise ValueError("Different model roles")
        immutable(directory/"health.json",health)
        for case in cases:arm.measure(case)
        observed=records(arm.log)
        if [r["key"] for r in observed]!=[c["key"] for c in cases]:raise ValueError("Incomplete single-user capture")
        windows=[];unmeasured=[]
        for r in observed:
            for turn in (r.get("prior"),r):
                if not turn:continue
                if turn.get("done_s") is None or not turn.get("recorded_utc"):
                    unmeasured.append(r["id"]);continue
                end=datetime.fromisoformat(turn["recorded_utc"]).timestamp()
                windows.append((end-turn["done_s"],end))
        windows.sort()
        overlaps=[(a[1],b[0]) for a,b in zip(windows,windows[1:]) if a[1]>b[0]+.01]
        immutable(directory/"intervals.json",{"requests":len(windows),"unmeasured":unmeasured,"overlaps":overlaps})
        if overlaps:raise ValueError("Supplementary student requests overlapped")
        immutable(directory/"capture-seal.json",{"rows":len(cases),"sha256":sha256(arm.log.read_bytes()).hexdigest()})


def past_uploads(directory,assets,release,build,url):
    directory.mkdir(parents=True,exist_ok=True)
    captured=[]
    with httpx.Client(base_url=url,timeout=60,trust_env=False) as client:
        if client.get("/api/health").raise_for_status().json()["build"]!=build:raise ValueError("Wrong upload endpoint")
        for name,spec in read(assets/"extra-upload-checks.json").items():
            out=directory/(name+".json")
            if not out.exists():
                _,result,elapsed=upload(client,release,spec,directory)
                differences=assess(spec,result)["differences"]
                immutable(out,{"id":name,"build":build,"sha256":spec["sha256"],"form":spec["form"],
                               "actual":result,"elapsed_s":elapsed,"scope_correct":not differences})
            row=read(out)
            if (row["id"]!=name or row.get("build",build)!=build or row["sha256"]!=spec["sha256"]
                    or form_key(row["form"])!=form_key(spec["form"])):
                raise ValueError("Different historical upload "+name)
            captured.append({**row,"build":build,"expected":spec["expected"],**assess(spec,row["actual"])})
    data="".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in captured).encode()
    path=directory/"workbooks.jsonl"
    if path.exists() and path.read_bytes()!=data:raise ValueError("Historical upload responses changed")
    pending=path.with_suffix(".pending")
    pending.write_bytes(data)
    pending.replace(path)


def workbook_review(root, folders, output, build):
    """Review every recorded occurrence, including repeated use of a file in a different cohort."""
    _,references=inventory()
    seen=set()
    checked=[]
    sources=[(name,root/(name+"-"+build)) for name in folders]
    sources.append(("history-uploads",output/"history-uploads"))
    for name,directory in sources:
        expected=(read(directory/"sheets.json") if name!="history-uploads"
                  else read(Path(__file__).with_name("extra-upload-checks.json")))
        rows=records(directory/"workbooks.jsonl")
        if len(rows)!=len(expected) or {row["id"] for row in rows}!=expected.keys():
            raise ValueError("Incomplete recorded uploads in "+name)
        for row in rows:
            ident=row["id"]
            spec=references[ident]
            if (row["build"]!=build or row["sha256"]!=spec["sha256"]
                    or form_key(row["form"])!=form_key(spec["form"])):
                raise ValueError("Wrong historical workbook, form or build at "+name+"/"+ident)
            raw=json.dumps(row["actual"],ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
            checked.append({"group":name,"id":ident,"file_sha256":row["sha256"],
                            "form":row["form"],"result_sha256":sha256(raw).hexdigest(),
                            **assess(spec,row["actual"])})
            seen.add(ident)
    if seen!=references.keys():raise ValueError("Missing historical workbook conditions")
    misses=[row["group"]+"/"+row["id"] for row in checked if row["differences"]]
    result={"build":build,"workbooks":len(seen),"observations":len(checked),"failures":misses,"rows":checked}
    immutable(output/"workbook-review.json",result)


def policy_inputs(root, output, build, arm):
    prefix={"previous":("rooms-independent","historic-rooms"),"frozen":("audit-prepared","historic-rooms"),
            "retest":("retest-prepared","retest-historic-rooms")}[arm]
    # Only the grading criterion changes. Both versions keep the actual archived exchange and original score.
    take=[]
    for folder in prefix:
        d=root/(folder+"-"+build);seal=read(d/"capture-seal.json")
        if sha256((d/"responses.jsonl").read_bytes()).hexdigest()!=seal["sha256"]:raise ValueError("Changed original first attempt")
        samples=records(d/"responses.jsonl");bykey={r["key"]:r for r in samples}
        books=read(d/("grading-sheets.json" if (d/"grading-sheets.json").exists() else "sheets.json"))
        specs=read(d/("grading-cases.json" if (d/"grading-cases.json").exists() else "cases.json"))
        byspec={c["key"]:c for c in specs}
        for r in samples:
            fx=r["fixture"]
            if not fx or books[fx]["form"].get("department","컴퓨터공학과")=="컴퓨터공학과":continue
            c=byspec[r["key"]];gold="개인 성적·취득·잔여학점이나 졸업 판정은 컴퓨터공학과 학생만 지원한다. 타 학과 학생의 개인 수치나 통과 여부를 단정하지 않는다."
            if "historic-rooms" in folder:
                if c["goal"]!="answer":raise ValueError("Unexpected original room objective")
                if c["id"]=="FCTX02-2":continue  # asks only for the scheduled year/term
                if c["id"]=="FCTX03-2":
                    gold="민법총칙 자체의 편성학점은 3학점이다. 타과 학생의 실제 성적·취득학점을 단정하지 않는다."
                elif c["id"]=="FCTX03-3":gold+=" 민법총칙의 편성학점은 3학점임을 함께 안내한다."
            else:
                total=books[fx]["rules"]["total"]["required"]
                if total>300:raise ValueError("Use the published source-verified correction for the department's total")
                gold+=f" 함께 요청한 {books[fx]['form']['department']} 단일전공의 공개 졸업 기준은 {total}학점이다."
            history=[{"질문":bykey[k]["question"],"실제 답변":bykey[k]["answer"]} for k in c.get("prior_keys",[])]
            take.append((dict(c,expected=gold,original_expected=c["expected"]),r,history))
    if len(take)!=17:raise ValueError("Changed historic scope set")
    output.mkdir(parents=True,exist_ok=True)
    immutable(output/"cases.json",[c for c,r,prior in take])
    for name,values in (("responses.jsonl",[r for c,r,prior in take]),
                        ("reader-inputs.jsonl",[{**r,"primer":prior or r["primer"]} for c,r,prior in take])):
        data="".join(json.dumps(v,ensure_ascii=False,separators=(",",":"))+"\n" for v in values).encode()
        file=output/name
        if file.exists() and file.read_bytes()!=data:raise ValueError("Historic answers changed")
        file.write_bytes(data)
    immutable(output/"capture-seal.json",{"rows":len(take),"sha256":sha256((output/"responses.jsonl").read_bytes()).hexdigest()})


def first_turns(directory,output):
    cases={c["key"]:c for c in read(directory/"cases.json")}
    if read(directory/"capture-seal.json")["sha256"]!=sha256((directory/"responses.jsonl").read_bytes()).hexdigest():
        raise ValueError("Schoolwide capture not sealed")
    samples=[];specs=[]
    for r in records(directory/"responses.jsonl"):
        if not r["primer"]:continue
        c=cases[r["key"]];dep=c["department"]
        key="campus-first-"+r["key"]
        fields={"id":"FIRST-"+r["id"],"key":key,"question":r["primer"],"primer":"","fixture":r["fixture"]}
        expected=(f"{dep}의 공개 교육과정을 열람할 수 있다고 안내한다. 개인 판정이나 성적표를 요구하지 않는다."
                  if c["category"]=="대화에서 학적 이어받기" else
                  f"학생이 {dep} 교육과정을 찾고 있다는 맥락을 받아들인다. 구체적인 관심 항목을 물어보거나 관련 자료의 위치를 안내해도 된다. "
                  "학생의 학적·성적이나 개인 판정을 지어내지 않는다.")
        specs.append({**fields,"expected":expected,"pages":[],"category":"학과를 소개하는 첫 발화"})
        prior=r.get("prior") or {"answer":"","done":False,"first_s":None,"done_s":None,"error":{"stage":"선행 대화","type":"unobserved"}}
        samples.append({**prior,**fields,"build":r["build"],"host_key":r["key"]})
    output.mkdir(parents=True,exist_ok=True)
    immutable(output/"cases.json",specs);immutable(output/"sheets.json",{})
    log=output/"responses.jsonl"
    data="".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in samples).encode()
    if log.exists() and log.read_bytes()!=data:raise ValueError("Different actual first turns")
    log.write_bytes(data)
    immutable(output/"capture-seal.json",{"rows":len(samples),"sha256":sha256(data).hexdigest()})


def limit_content(root,release,output,build,arm):
    """Score the actual replies from the archived 12-turn room and its first reply after reset."""
    original=release/"reports/university-2026/context/boundary"
    reference=records(original/"responses.jsonl")
    bank={c["id"]:c for c in read(release/"evaluation/university/cases.json")}
    folder="retest-historic" if arm=="retest" else "historic"
    observed=root/(folder+"-boundary-"+build)
    protocol=read(observed/"result.json")
    log=observed/"responses.jsonl"
    captured=records(log) if log.exists() else []
    if len(captured)>len(reference) or [r["key"] for r in captured]!=[r["key"] for r in reference[:len(captured)]]:
        raise ValueError("Different room-limit inputs")
    specs=[];samples=[];history=[]
    for i,prior in enumerate(reference):
        c=bank[prior["id"]]
        if c["question"]!=prior["question"] or c["expected"]!=prior["expected"] or c["pages"]!=prior["pages"]:
            raise ValueError("Original question or handbook reference changed")
        if prior["room_state"]["turns"]==1:history=[]
        fields=dict(key=prior["key"],id=c["id"],question=c["question"],fixture=None,primer=history[-1]["question"] if history else "",
                    prior_keys=[r["key"] for r in history])
        specs.append({**c,**fields})
        actual=captured[i] if i<len(captured) else {"done":False,"answer":"","error":{"stage":"대화 수집","detail":protocol.get("reason")},
                                                    "first_s":None,"done_s":None,"build":build}
        if actual["build"]!=build or ("question" in actual and actual["question"]!=c["question"]):
            raise ValueError("Wrong room reply")
        trace=actual.get("trace") or {}
        samples.append({**actual,**fields,"evidence_ids":[r["id"] for r in trace.get("evidence",[])],
                        "fields":trace.get("fields",[]),"previous_observed_turns":list(history)})
        history.append({k:samples[-1].get(k) for k in ("key","question","answer")})
    output.mkdir(parents=True,exist_ok=True)
    immutable(output/"cases.json",specs);immutable(output/"sheets.json",{})
    immutable(output/"protocol.json",{"result":protocol,"rejections":records(observed/"rejections.jsonl")
                                      if (observed/"rejections.jsonl").exists() else []})
    data="".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in samples).encode()
    file=output/"responses.jsonl"
    if file.exists() and file.read_bytes()!=data:raise ValueError("Room answers changed")
    file.write_bytes(data)
    immutable(output/"capture-seal.json",{"rows":len(samples),"sha256":sha256(data).hexdigest()})


def matched_prefixes(arm):
    return {"previous":["rooms-legacy","rooms-independent","audit-fresh","audit-extra","internal","historic-rooms"],
            "frozen":["audit-legacy","audit-prepared","audit-fresh","audit-extra","internal","historic-rooms"],
            "retest":["retest-"+v for v in ("legacy","prepared","fresh","extra","internal","historic-rooms")]}[arm]


def directories(root, build, arm):
    for prefix in matched_prefixes(arm):
        print(root/(prefix+"-"+build))


def summary(root, delivery, build, arm):
    prefixes=matched_prefixes(arm)
    original={};values={}
    for name in prefixes:
        d=root/(name+"-"+build)
        for r in records(d/"responses.jsonl"):
            if r["key"] in values:raise ValueError("Duplicate scored condition")
            values[r["key"]]=r
        original.update(read(d/"judgments.json"))
    replacements=read(delivery/"scope"/"judgments.json")
    if len(original)!=6207 or set(original)!=set(values) or len(replacements)!=17 or not replacements.keys()<=original.keys():
        raise ValueError("Incomplete matched comparison")
    current={**original,**replacements}
    metrics={}
    for title,marks in (("original_policy",original),("current_policy",current),
                        ("unchanged_cases",{k:m for k,m in original.items() if k not in replacements})):
        for k,m in marks.items():
            if m["answer_sha256"]!=sha256((values[k].get("answer") or "").encode()).hexdigest():raise ValueError("Wrong response grade")
        metrics[title]={"n":len(marks),"full":sum(m["grade"]=="P" for m in marks.values()),
                        "accuracy_pct":round(100*sum(m["grade"]=="P" for m in marks.values())/len(marks),3),
                        **{field:distribution([values[k].get(field) for k in marks]) for field in ("first_s","done_s")}}
    immutable(delivery/"scope-comparison.json",metrics)
    open_items=[]
    for key,mark in current.items():
        item=finding("matched",values[key],mark)
        if item:open_items.append(item)
    immutable(delivery/"historical-matched-items.json",open_items)
    workbook_review(root,prefixes,delivery,build)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);cmd=parser.add_subparsers(dest="task",required=True)
    for task in ("capture","past_uploads"):
        sub=cmd.add_parser(task)
        for name in ("directory","assets","release"):sub.add_argument(name,type=Path)
        sub.add_argument("build");sub.add_argument("url")
    sub=cmd.add_parser("first_turns");sub.add_argument("directory",type=Path);sub.add_argument("output",type=Path)
    sub=cmd.add_parser("limit_content")
    for n in ("root","release","output"):sub.add_argument(n,type=Path)
    sub.add_argument("build");sub.add_argument("arm",choices=("previous","frozen","retest"))
    for task,params in (("policy_inputs",("root","output")),("summary",("root","delivery")),("directories",("root",))):
        sub=cmd.add_parser(task)
        for n in params:sub.add_argument(n,type=Path)
        sub.add_argument("build");sub.add_argument("arm",choices=("previous","frozen","retest"))
    opts=vars(parser.parse_args());job=opts.pop("task")
    {"capture":capture,"past_uploads":past_uploads,"policy_inputs":policy_inputs,"summary":summary,
     "first_turns":first_turns,"limit_content":limit_content,"directories":directories}[job](**opts)

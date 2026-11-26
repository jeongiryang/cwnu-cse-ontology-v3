"""Publish first-attempt metrics and item-level evidence without collapsing later attempts into the first one."""
import argparse
from collections import Counter
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path

from evaluation.additional_holdout.report import spreadsheet_value
from evaluation.audit_split.capture import records
from evaluation.campus_breadth.campaign import immutable, matched_prefixes
from evaluation.campus_breadth import paired_latency
from evaluation.campus_breadth.isolated_timing import layout
from evaluation.campus_breadth.publication import speed_findings
from evaluation.campus_breadth.history_status import finding
from evaluation.history_replay.replay import read
from evaluation.history_replay.verify_uploads import assess
from evaluation.university.report import distribution, primary_stage, summary


def compare(assets,left,right,history_only=False):
    names=(left,right);info={};anomalies=[]
    base=assets/"runs"
    independent={build:({}, {}) for build in names}
    independent_findings=[]
    for build in names:
        if not (base/build/("history-complete" if history_only else "complete")).exists():raise ValueError("Supplementary checks are still open")
    collections=("primers","scope","room-limit") if history_only else ("breadth","replacements","primers","breadth-primers","scope","room-limit")
    for suite in collections:
        dirs=[base/build/suite for build in names]
        rows=[records(p/"responses.jsonl") for p in dirs]
        specs=[read(p/"cases.json") for p in dirs]
        if specs[0]!=specs[1]:raise ValueError("Changed evaluation criterion")
        marks=[read(p/"judgments.json") for p in dirs]
        for directory,arm in zip(dirs,rows):
            seal=read(directory/"capture-seal.json")
            if seal["rows"]!=len(arm) or seal["sha256"]!=sha256((directory/"responses.jsonl").read_bytes()).hexdigest():
                raise ValueError("Different sealed responses")
        group={}
        for j,arm in enumerate(rows):
            grades=marks[j];build=names[j]
            counters=Counter(m["grade"] for m in grades.values())
            if len(arm)!=sum(counters.values()):raise ValueError("Incomplete scores")
            clocks={f:distribution([r.get(f) for r in arm]) for f in ("first_s","done_s")}
            group[build]={"n":len(arm),"complete":counters["P"],"accuracy_pct":round(100*counters["P"]/len(arm),3),
                          "grades":counters,"completed_streams":sum(bool(r["done"]) for r in arm),**clocks}
            for case,a,b in zip(specs[j],rows[0],rows[1],strict=True):
                r=(a,b)[j]
                if (any(a[field]!=b[field] or a[field]!=case[field] for field in ("key","id","question","primer","fixture"))
                        or a.get("prior_keys",[])!=b.get("prior_keys",[]) or a.get("prior_keys",[])!=case.get("prior_keys",[])):
                    raise ValueError("Different channel inputs")
                m=grades[r["key"]]
                if m["answer_sha256"]!=sha256((r.get("answer") or "").encode()).hexdigest():raise ValueError("Answer changed")
                if suite in ("breadth","replacements"):
                    responses,labels=independent[build]
                    if r["key"] in responses:raise ValueError("Overlapping independent banks")
                    responses[r["key"]]=r
                    labels[r["key"]]=m
                if build==right and suite in ("breadth","replacements","breadth-primers"):
                    item=finding(suite,r,m)
                    if item:independent_findings.append(item)
                slow=[f for f in clocks if r.get(f) is not None and r[f]>=clocks[f]["p95"]]
                if m["grade"]=="P" and not slow:continue
                t=r.get("timings",{});trace=r.get("trace") or {}
                anomalies.append({"문항군":suite,"빌드":build,"문항":r["id"],"질문":r["question"],"앞선 질문":r["primer"],
                    "대화 순서":r.get("prior_keys",[]),"첨부":r["fixture"],"실제 답변":r.get("answer") or "",
                    "기준":case["expected"],"근거면":case.get("pages",[]),"판정":m["grade"],"채점 사유":m["reason"],
                    "원인 단계":m.get("stage"),"원인 근거":m.get("cause"),"진단 방식":m.get("stage_method"),
                    "첫 글자 초":r.get("first_s"),"완료 초":r.get("done_s"),"지연 지표":slow,
                    "첫 글자 전 최장 단계":primary_stage(t,True),"완료 전 최장 단계":primary_stage(t),
                    "본문 글자 수":len(r.get("answer") or ""),"근거 행 개수":len(r.get("evidence_ids",[])),
                    "실행 경로":r.get("routes",[]),"단계별 시간":t,"실행 쿼리":trace.get("executed_cypher",[]),
                    "근거 ID":r.get("evidence_ids",[])})
        info[suite]=group
    if not history_only:
        first=(assets/"first-independent-candidate").read_text().strip()
        info["independent_basis"]={"first_corrected_build":first,"current_corrected_build":right,
                                   "current_first_exposure":first==right}
        info["independent_pooled"]={build:summary(list(rows),rows,marks,rows)
                                    for build,(rows,marks) in independent.items()}
    info["matched_6207"]={b:read(base/b/"scope-comparison.json") for b in names}
    info["historical_workbooks"]={b:{k:v for k,v in read(base/b/"workbook-review.json").items() if k!="rows"}
                                  for b in names}
    info["room_limit_protocol"]={b:read(base/b/"room-limit/protocol.json") for b in names}
    changes=[]
    workbook_issues=[]
    for b in names:
        supplement=read(base/b/"breadth/sheets.json") if not history_only else {}
        uploaded=set()
        for r in ([] if history_only else records(base/b/"breadth/workbooks.jsonl")):
            ident=r["id"]
            spec=supplement[ident]
            if ident in uploaded or r["build"]!=b or (r["sha256"],r["form"])!=(spec["sha256"],spec["form"]):
                raise ValueError("Different independent workbook, form or build")
            uploaded.add(ident)
            if b==right and assess(spec,r["actual"])["differences"]:
                workbook_issues.append("workbook/"+ident)
            if r["form"].get("department","컴퓨터공학과")!="컴퓨터공학과":
                a=r["actual"];changes.append({"build":b,"id":r["id"],"supported":a.get("supported"),
                    "correct":a.get("code")=="audit_department_scope" and a.get("supported") is False and not a.get("rules"),
                    "department":r["form"]["department"]})
        if uploaded!=supplement.keys():raise ValueError("Independent workbook inputs are incomplete")
        for file in (base/b/"history-uploads").glob("shift-*.json"):
            r=read(file);changes.append({"build":b,"id":r["id"],"correct":r["scope_correct"],"department":r["form"]["department"]})
    info["non_cse_upload_checks"]=changes
    out=assets/(("history-comparison-" if history_only else "comparison-")+right);out.mkdir(exist_ok=True)
    if history_only:
        closed=[]
        for build, arm in ((left,"frozen"),(right,"retest")):
            matched=[assets.parent.parent/(prefix+"-"+build) for prefix in matched_prefixes(arm)]
            closed.append(paired_latency.collect(matched,build,base/build/"scope/judgments.json"))
    else:
        closed=[paired_latency.collect([base/b/"breadth",base/b/"replacements"],b,None) for b in names]
    info["paired_latency"]=paired_latency.compare(*closed,left,right,out/"paired-latency.jsonl.gz")
    timing=info["paired_latency"]
    if history_only and (assets/"isolation-boundary.json").exists():
        replay=assets/("isolated-timing-"+left)
        receipt=read(replay/"receipt.json")
        if (receipt["build"]!=left or receipt["boundary_sha256"]!=sha256((assets/"isolation-boundary.json").read_bytes()).hexdigest()
                or sum(lane["size"] for lane in receipt["lanes"].values())!=6207):
            raise ValueError("Wrong frozen same-hardware reference")
        hardware=[read(folder/name) for folder in (replay,base/right/"timing-hardware") for name in ("start.json","end.json")]
        if any(layout(item)!=layout(hardware[0]) for item in hardware[1:]):
            raise ValueError("Different GPU placement or CPU affinity between the timed releases")
        reference_dirs=[assets.parent.parent/(prefix+"-"+left) for prefix in matched_prefixes("retest")]
        for folder in reference_dirs:
            if receipt["lanes"][folder.name]["responses_sha256"]!=sha256((folder/"responses.jsonl").read_bytes()).hexdigest():
                raise ValueError("Closed reference timings changed")
        reference=paired_latency.collect(reference_dirs,left,None,timing_only=True)
        timing=paired_latency.compare(reference,closed[1],left,right,out/"isolated-paired-latency.jsonl.gz")
        info["isolated_hardware_latency"]={**timing,"reference":"ungraded frozen replay","profile":layout(hardware[0]),
                                            "original_pre_isolation_pairs":receipt["original_pre_isolation_pairs"]}
    slower=["latency/"+v for v in speed_findings(timing["arms"],left,right)]
    if history_only:
        pending=list(read(base/right/"historical-matched-items.json"))
        for suite in ("primers","room-limit"):
            folder=base/right/suite
            grades=read(folder/"judgments.json")
            for row in records(folder/"responses.jsonl"):
                item=finding(suite,row,grades[row["key"]])
                if item:pending.append(item)
        functional=list(slower)
        if not info["room_limit_protocol"][right]["result"]["passed"]:functional.append("room-limit")
        functional.extend("workbook/"+key for key in info["historical_workbooks"][right]["failures"])
        immutable(out/"historical-review.json",{"build":right,"items":pending,"functional":functional})
    else:
        immutable(out/"independent-review.json",{"build":right,"items":independent_findings,"functional":[*workbook_issues,*slower]})
    (out/"metrics.json").write_text(json.dumps(info,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    with gzip.open(out/"item-evidence.jsonl.gz","wt",encoding="utf8") as fd:
        for row in anomalies:fd.write(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
    if anomalies:
        fields=[k for k in anomalies[0] if k not in ("단계별 시간","실행 쿼리","근거 ID")]
        with (out/"오답과-지연.csv").open("w",encoding="utf-8-sig",newline="") as fd:
            w=csv.DictWriter(fd,fieldnames=fields);w.writeheader()
            for r in anomalies:w.writerow({k:spreadsheet_value(r[k]) for k in fields})
    return out


if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("assets",type=Path);ap.add_argument("left");ap.add_argument("right")
    ap.add_argument("--history-only",action="store_true")
    print(compare(**vars(ap.parse_args())))

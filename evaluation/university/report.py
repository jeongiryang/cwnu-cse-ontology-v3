"""Build source-linked, single-student reports from sealed first attempts and bound judgments."""
import argparse
from collections import Counter,defaultdict
import gzip
import json
from math import ceil
from pathlib import Path
from statistics import median

from evaluation.grounded_writer.metrics import verify_inputs,verify_sheets
from evaluation.grounded_writer.review import digest, read_jsonl, references
from evaluation.history_replay.inventory import signature
from evaluation.history_replay.replay import compare_sheet

ROOT=Path(__file__).resolve().parents[2]
LATENCY=("first_s","done_s")


def read(path):
    return json.loads(path.read_bytes())


def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")


def distribution(values):
    found=sorted(v for v in values if v is not None)
    return {"n":len(found),"median":median(found) if found else None,
            "p95":found[ceil(len(found)*.95)-1] if found else None}


def summary(keys,observations,judgments,measured):
    counts=Counter(judgments[k]["grade"] for k in keys)
    return {"conditions":len(keys),"grades":dict(counts),"full":counts["P"],
            "accuracy_pct":round(100*counts["P"]/len(keys),3) if keys else None,
            "finished":sum(bool(observations[k].get("done")) for k in keys),
            "timings_s":{f:distribution([measured[k].get(f) for k in keys]) for f in LATENCY}}


def primary_stage(timings,first=False):
    parts={"문맥 해석":timings.get("context_ms",0),
           "질의 의도":max(0,timings.get("intent_ms",0)-timings.get("context_ms",0)),
           "Cypher":timings.get("cypher_ms",0),"지식그래프":timings.get("db_ms",0),
           "모델 대기":timings.get("model_queue_ms",0),
           "한국어 첫 출력" if first else "한국어 답변":timings.get("answer_first_ms" if first else "answer_ms",0)}
    name=max(parts,key=parts.get)
    return f"{name} {parts[name]/1000:.3f}초" if parts[name] else "세부 시간 미기록"


def clean(text):
    return str(text or "").replace("|"," / ").strip()


def publish(run,out,legacy=False):
    case_file = next(path for path in (run/"source-checked-cases.json", run/"grading-cases.json", run/"cases.json") if path.is_file())
    cases = read(case_file)
    gold=references() if legacy else {}
    source=read_jsonl(run/"responses.jsonl")
    by_key={r["key"]:r for r in source}
    marks=read(run/"judgments.json")
    if len(source)!=len(by_key) or [r["key"] for r in source]!=[r["key"] for r in cases] or set(by_key)!=set(marks):
        raise ValueError("Incomplete or unpaired qualification")
    for case,r in zip(cases,source):
        if any(case[f]!=r[f] for f in ("id","question","fixture","primer")):
            raise ValueError(f"Input or attachment changed: {case['id']}")
        if marks[r["key"]]["answer_sha256"]!=digest(r.get("answer","")):
            raise ValueError(f"Judgment for another response: {case['id']}")
    measured=dict(by_key);repeat_keys=set()
    overlap=run/"timing-overlap.json"
    if overlap.is_file():
        repeat_keys=set(read(overlap)["keys"])
        repeat=read_jsonl(run/"uncontended.jsonl")
        if {x["key"] for x in repeat}!=repeat_keys or len(repeat_keys)!=len(repeat):
            raise ValueError("Overlapping requests require separate serial measurements")
        for item in repeat:
            first=by_key[item["key"]]
            if any(item[k]!=first[k] for k in ("build","question","fixture","primer")):raise ValueError("Different timing scenario")
            measured[item["key"]]=item
    groups=defaultdict(list)
    for case in cases:
        key=case["key"];groups["전체"].append(key)
        if category:=case.get("category") or case.get("perspective"):groups[category].append(key)
        if case.get("fixture"):groups["첨부 성적표 질문"].append(key)
        if case.get("primer"):groups["이전 발화가 있는 질문"].append(key)
    if legacy:
        bank=read(ROOT/"evaluation/benchmark630/cases.json")
        for case in bank:
            key=signature(case["question"],case.get("fixture"),"")
            groups["기존 630"].append(key)
            if case["group"] in ("교수","조교"):groups["교수·조교"].append(key)
    stats={name:summary(keys,by_key,marks,measured) for name,keys in groups.items()}
    result={"build":source[0]["build"],"groups":stats,"accuracy_basis":"original_first_attempt",
            "latency_basis":"all available client observations, including terminal errors; separate serial measurements for documented overlaps only",
            "separate_timing_count":len(repeat_keys),
            "qualifying_model_writers":dict(Counter((r.get("writer") or {}).get("model") for r in source if (r.get("writer") or {}).get("chunks")))}
    if (run/"reference-errata.json").is_file():result["source_reference_errata"]=read(run/"reference-errata.json")
    result["first_attempt_timings_s"]={f:distribution([r.get(f) for r in source]) for f in LATENCY}
    out.mkdir(parents=True,exist_ok=True)
    if (run/"workbooks.jsonl").is_file():
        books=read_jsonl(run/"workbooks.jsonl")
        spec=read(run/("grading-sheets.json" if (run/"grading-sheets.json").exists() else "sheets.json"))
        if len(books)!=len(spec) or {r["id"] for r in books}!=set(spec):raise ValueError("Incomplete workbook coverage")
        if legacy:
            baseline=ROOT/"reports/history-replay/after"
            verified=verify_sheets(spec,read_jsonl(baseline/"workbooks.jsonl"),books)
        else:
            verified={}
            for row in books:
                expected=spec[row["id"]]
                if row["sha256"]!=expected["sha256"] or row["form"]!=expected["form"]:raise ValueError("Workbook inputs changed")
                verified[row["id"]]={"status":row["actual"]["status"],"key_differences":compare_sheet(expected,row["actual"]),
                                      "rules":len(row["actual"]["rules"])}
        write(out/"workbook-judgments.json",verified)
        result["workbooks"]={"total":len(verified),"correct":sum(not b["key_differences"] for b in verified.values()),
                             "rule_decisions":sum(b["rules"] for b in verified.values())}
    if legacy:
        earlier=ROOT/"reports/grounded-writer/optimized"
        baseline=read_jsonl(earlier/"responses.jsonl");verify_inputs(baseline,source)
        prior=read(earlier/"judgments.json")
        result["previous_natural_version"]=summary(groups["전체"],{r["key"]:r for r in baseline},prior,{r["key"]:r for r in baseline})
        result["grade_changes"]=dict(Counter(prior[k]["grade"]+"→"+marks[k]["grade"] for k in by_key))
    slow_limits={f:stats["전체"]["timings_s"][f]["p95"] for f in LATENCY}
    detail=[];slow=[];pairs=[]
    for case,r in zip(cases,source):
        k=r["key"];mark=marks[k];obs=measured[k]
        known=gold[k]["after"]["current"] if legacy else case["expected"]
        pages=gold[k]["after"].get("pages",[]) if legacy else case.get("pages",[])
        reasonsrc="검증된 발췌본 PDF 면" if legacy else "원본 PDF 면"
        rubric=gold[k]["references"] if legacy else [known]
        pair={"id":r["id"],"key":k,"question":r["question"],"fixture":r["fixture"],"previous":r["primer"],
              "expected":known,"original_rubric":rubric,"reference_pages":pages,"reference_edition":reasonsrc,
              "actual":r["answer"],"verdict":mark,"response_pages":r.get("source_pages",[]),"routes":r.get("routes",[]),
              "source_document":(r.get("trace") or {}).get("document","excerpt"),"interview_refs":r.get("interview_refs",[]),
              "first_s":r.get("first_s"),"done_s":r.get("done_s"),"measured_first_s":obs.get("first_s"),"measured_done_s":obs.get("done_s")}
        pairs.append(pair)
        if mark["grade"]!="P":
            detail.extend([f"## {r['id']} · {mark['grade']}","",r["question"],"",
                f"- 실제 답변 · {clean(r['answer']) or '완료한 본문 없음'}",f"- 기준 답변 · {clean(known)}",
                f"- 기준 근거 · {reasonsrc} {pages}" if pages else "- 기준 근거 · 해당 질문의 서비스·개인 자료 또는 인터뷰 기준",
                f"- 입력 조건 · {r['fixture'] or '첨부 없음'} / {r['primer'] or '이전 발화 없음'}",
                f"- 불일치 · {clean(mark.get('reason'))}",f"- 최초 확인 단계 · {mark.get('stage','판단 보류')} / {mark.get('cause') or '단계를 확인할 근거 부족'}",""])
        high=[f for f in LATENCY if slow_limits[f] is not None and obs.get(f) is not None and obs[f]>=slow_limits[f]]
        if high:slow.append((obs.get("done_s") or 0,r,obs))
    lines=["# 응답 시간이 상위 5%에 든 문항","","첫 글자 또는 완료 시간이 각각의 95백분위 이상인 문항을 모두 포함한다.","",
           "| 문항 | 학생 질문 | 첫 글자(초) | 완료(초) | 첫 글자 전 가장 긴 단계 | 완료까지 가장 긴 단계 |","|---|---|---:|---:|---|---|"]
    for _,r,obs in sorted(slow,key=lambda x:-x[0]):
        ms=obs.get("timings",{})
        lines.append(f"| {r['id']} | {clean(r['question'])} | {obs.get('first_s')} | {obs.get('done_s')} | {primary_stage(ms,True)} | {primary_stage(ms)} |")
    (out/"slow.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    (out/"differences.md").write_text("# 문항별 불일치\n\n"+"\n".join(detail if detail else ["모든 문항이 완전정답이다."]).rstrip()+"\n",encoding="utf8")
    (out/"comparisons.json.gz").write_bytes(gzip.compress(json.dumps(pairs,ensure_ascii=False,separators=(",",":")).encode(),mtime=0))
    write(out/"summary.json",result)
    print(stats["전체"],result.get("workbooks",{}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("run",type=Path);p.add_argument("out",type=Path);p.add_argument("--legacy",action="store_true")
    a=p.parse_args();publish(a.run,a.out,a.legacy)

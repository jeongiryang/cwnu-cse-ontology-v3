"""Publish sealed existing-question comparisons after all judgments are available."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from shutil import copyfile

from curriculum.writer_evidence import calculated_value, contains_lookup_value, lookup_value, selected_value

from evaluation.history_replay.inventory import signature
from .metrics import distribution,summarize,verify_sheets
from .review import ROOT,read_jsonl,references,digest


def encoded(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf8")


def markdown_value(value):
    return str(value).replace("\n"," ").replace("|"," / ")


def publish(args):
    ref=references()
    baseline=ROOT/"reports/history-replay/after"
    base=read_jsonl(baseline/"responses.jsonl")
    rows=read_jsonl(args.run/"responses.jsonl");books=read_jsonl(args.run/"workbooks.jsonl")
    marked=json.loads(args.judgments.read_bytes())
    for row in rows:
        if marked[row["key"]]["answer_sha256"]!=digest(row["answer"]):raise ValueError("Graded answer differs")
    metrics=summarize(base,rows,marked)
    sheets=json.loads((args.run/"sheets.json").read_bytes())
    checked=verify_sheets(sheets,read_jsonl(baseline/"workbooks.jsonl"),books)
    metrics["workbooks"]={"submitted":len(checked),"same":sum(x["matches_full_baseline"] for x in checked.values()),
                          "correct":sum(not x["key_differences"] for x in checked.values()),"rules":sum(x["rules"] for x in checked.values())}
    benchmark=json.loads((ROOT/"evaluation/benchmark630/cases.json").read_bytes())
    for title, group in [("630",benchmark),("교수·조교",[v for v in benchmark if v["group"] in ("교수","조교")])]:
        keys=[signature(v["question"],v.get("fixture"),"") for v in group]
        if not set(keys)<=set(marked):raise ValueError("Legacy benchmark mapping")
        distinct = set(keys)
        subset = [r for r in rows if r["key"] in distinct]
        metrics[title] = {"total": len(keys), "full": sum(marked[k]["grade"] == "P" for k in keys),
                          "unique_conditions": len(distinct),
                          "timing": {f: distribution(subset, f) for f in ("first_s","done_s")}}
    out=args.destination;out.mkdir(parents=True,exist_ok=True)
    for name in ("responses.jsonl","workbooks.jsonl"):copyfile(args.run/name,out/name)
    copyfile(args.judgments,out/"judgments.json")
    (out/"workbook-judgments.json").write_bytes(encoded(checked)+b"\n")
    decisions={}
    for name in ("reader4.jsonl","reader27.jsonl","manual.json","explicit.json","flagged.json","diagnoses.jsonl"):
        path=args.run/name
        if path.is_file():
            decisions[name]=read_jsonl(path) if path.suffix==".jsonl" else json.loads(path.read_bytes())
    (out/"assessment.json.gz").write_bytes(gzip.compress(encoded(decisions),mtime=0))
    all_ev=args.run/"all-evidence.jsonl"
    evidence=all_ev if all_ev.is_file() else args.run/"evidence.jsonl"
    if evidence.is_file():
        traces = read_jsonl(evidence)
        source = {e["key"]: e for e in traces}
        if len(source) != len(traces) or (evidence == all_ev and set(source) != set(marked)):
            raise ValueError("Reconstructed evidence covers different input conditions")
        metrics["evidence_verification"] = {
            "replayed": len(source), "matched": sum(bool(e.get("match")) for e in traces),
            "methods": dict(Counter(e.get("verification", "unavailable") for e in traces)),
        }
        misses = []
        guard_counts = Counter()
        guard_prefix = {"10자 이하": [], "11~25자": [], "26자 이상": []}
        retry_reasons = Counter()
        for row in rows:
            key = row["key"]
            writer = row.get("writer") or {}
            recorded = source.get(key)
            retry = writer.get("lookup_retry")
            if retry:
                retry_reasons[retry["reason"]] += 1
            if writer.get("guard") == "first_source_value":
                if not recorded or not recorded.get("match"):
                    raise ValueError(f"Unverified lookup evidence for {row['id']}")
                packet = recorded["packet"]
                trace = {"routes": row["routes"], "fields": row["fields"],
                         "evidence": [{"id": item} for item in row["evidence_ids"]]}
                question = recorded["question_after_routing"]
                selection = (lookup_value(packet, trace) or calculated_value(question, packet, trace)
                             or selected_value(question, packet, trace))
                if not selection:
                    raise ValueError(f"Cannot reconstruct the lookup writer input for {row['id']}")
                _, value, data, mode = selection
                if mode != writer["lookup_kind"] or not contains_lookup_value(value, row["answer"], finished=True):
                    raise ValueError(f"Lookup writer and submitted value differ for {row['id']}")
                guard_counts[mode] += 1
                answer = row["answer"]
                minimum = next(end for end in range(1, len(answer) + 1)
                               if contains_lookup_value(value, answer[:end], finished=(end == len(answer))))
                bucket = "10자 이하" if minimum <= 10 else "11~25자" if minimum <= 25 else "26자 이상"
                guard_prefix[bucket].append(row)
                recorded = {**recorded, "lookup_writer_data": data, "verified_lookup_value": value}
            if marked[key]["grade"] != "P":
                if row.get("done") and recorded is None:
                    raise ValueError(f"Missing evidence for {row['id']}")
                misses.append(recorded or {"key": key, "id": row["id"], "match": False, "error": row.get("error")})
        metrics["lookup_verification"] = {"checked": sum(guard_counts.values()), "kinds": dict(guard_counts),
                                          "fallbacks": dict(retry_reasons),
                                          "wire_by_minimum_verifiable_prefix_chars": {
                                              label: {f: distribution(items, f) for f in ("first_s", "done_s")}
                                              for label, items in guard_prefix.items() if items}}
        (out/"failure-evidence.json.gz").write_bytes(gzip.compress(encoded(misses),mtime=0))
    (out/"metrics.json").write_bytes(encoded(metrics)+b"\n")
    info = {"purpose": "동일 기존 질문·첨부·대화 조건에서 LLM 스트리밍 비교", "build": rows[0]["build"], "use_in_scores": True}
    capture = args.run / "capture.json"
    if capture.exists():
        clock = json.loads(capture.read_bytes())
        info.update(run_completed_utc=clock["run_completed_utc"], completion_source=clock["completion_source"])
    (out/"run-info.json").write_bytes(encoded(info)+b"\n")
    details=["# 문항별 불일치","","각 항목은 동일한 파일과 이전 발화로 얻은 첫 답변이다. S는 부분정답, F는 오답, E는 응답 오류다.",""]
    slow=["# 첫 글자 또는 완료 시간이 95백분위 이상인 문항","","같은 질문과 파일을 제출한 단일 사용자의 HTTP 시간이다. 첫 글자까지의 단계와 답변 완료까지의 단계를 서버 계측값으로 비교했다.","",
          "| 문항 | 질문 | 해당 지표 | 첫 글자(초) | 완료(초) | 첫 글자까지 가장 긴 단계 | 완료까지 가장 긴 단계 |",
          "|---|---|---|---:|---:|---|---|"]
    pair=[]; causes=Counter()
    for r0,r in zip(base,rows):
        key=r["key"];g=marked[key];gold=ref[key]
        pair.append({"key":key,"id":r["id"],"question":r["question"],"fixture":r["fixture"],"primer":r["primer"],
                     "reference":gold["references"],"baseline":r0["answer"],"candidate":r["answer"],"grade":g["grade"],"reason":g["reason"],
                     "stage":g.get("stage"),"cause":g.get("cause"),"pages":r.get("source_pages",[]),"interview":r.get("interview_refs",[]),
                     "baseline_first_s":r0["first_s"],"baseline_done_s":r0["done_s"],"first_s":r.get("first_s"),"done_s":r.get("done_s")})
        if g["grade"]!="P":
            evidence=", ".join([*(str(p)+"쪽" for p in r.get("source_pages",[])),*r.get("interview_refs",[])])
            reference_sources=[str(p)+"쪽" for p in gold["after"].get("pages",[])]
            if "[조교 인터뷰]" in gold["after"]["current"]:reference_sources.append("조교 인터뷰")
            rubric=" / ".join(markdown_value(v) for v in gold["references"] if v)
            inputs=" / ".join(v for v in (r["fixture"],r["primer"]) if v)
            details.extend([f"## {r['id']} · {g['grade']}","",r["question"],"",f"- 실제 답변 · {markdown_value(r['answer']) or '응답 오류'}",
                 f"- 검증된 기준답변 · {markdown_value(gold['after']['current'])}",
                 f"- 기준 근거 · {', '.join(reference_sources) or '서비스·제출 자료'}"+(f" / 원래 채점 기준 · {rubric}" if rubric else ""),
                 f"- 이번 답변에 표시된 근거 · {evidence or '서비스·제출 자료'}"+(f" / 입력 조건 · {inputs}" if inputs else ""),
                 f"- 판정 · {g['reason']}",f"- 첫 불일치 단계 · {g.get('stage','판단 보류')} / {g.get('cause',g['reason'])} ({g.get('stage_method','기록 대조')})",""])
            causes[g.get("stage","판단 보류")]+=1
    limits={k:metrics["candidate"][k]["p95"] for k in ("first_s","done_s")}
    for r in sorted((r for r in rows if r.get("done")),key=lambda x:-x["done_s"]):
        labels=[name for name,k in [("첫 글자","first_s"),("완료","done_s")] if r[k]>=limits[k]]
        if not labels:continue
        times=r.get("timings",{})
        shared={label:times.get(k,0) for k,label in (("intent_ms","의도"),("cypher_ms","Cypher"),("db_ms","근거 조회"),("model_queue_ms","대기"))}
        before={**shared,"한국어 첫 출력":times.get("answer_first_ms",0)}
        through={**shared,"한국어 생성":times.get("answer_ms",0)}
        first_phase=max(before,key=before.get)
        final_phase=max(through,key=through.get)
        slow.append(f"| {r['id']} | {markdown_value(r['question'])} | {'·'.join(labels)} | {r['first_s']:.3f} | {r['done_s']:.3f} | {first_phase} ({before[first_phase]/1000:.3f}초) | {final_phase} ({through[final_phase]/1000:.3f}초) |")
    (out/"differences.md").write_text("\n".join(details).rstrip("\n")+"\n",encoding="utf8",newline="\n")
    (out/"slow.md").write_text("\n".join(slow)+"\n",encoding="utf8",newline="\n")
    (out/"comparisons.json.gz").write_bytes(gzip.compress(encoded(pair),mtime=0))
    print(json.dumps(metrics,ensure_ascii=False),dict(causes))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("run","judgments","destination"):parser.add_argument(name,type=Path)
    publish(parser.parse_args())

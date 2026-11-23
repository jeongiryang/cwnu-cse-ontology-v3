"""Publish sealed existing-question comparisons after all judgments are available."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from shutil import copyfile

from evaluation.history_replay.inventory import signature
from .metrics import summarize,verify_sheets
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
        metrics[title]=dict(total=len(keys),full=sum(marked[k]["grade"]=="P" for k in keys))
    out=args.destination;out.mkdir(parents=True,exist_ok=True)
    for name in ("responses.jsonl","workbooks.jsonl"):copyfile(args.run/name,out/name)
    copyfile(args.judgments,out/"judgments.json")
    (out/"metrics.json").write_bytes(encoded(metrics)+b"\n")
    (out/"workbook-judgments.json").write_bytes(encoded(checked)+b"\n")
    (out/"run-info.json").write_bytes(encoded({"purpose":"동일 기존 질문·첨부·대화 조건에서 LLM 스트리밍 비교","build":rows[0]["build"],"use_in_scores":True})+b"\n")
    details=["# 문항별 불일치","","각 항목은 동일한 파일과 이전 발화로 얻은 첫 답변이다.",""]
    slow=["# 완료 지연 상위 5%","","같은 질문과 파일을 제출한 단일 사용자의 HTTP 시간이다. 가장 긴 내부 단계는 서버가 기록한 의도·Cypher·DB·답변 시간으로 결정했다.","",
          "| 문항 | 질문 | 첫 글자(초) | 완료(초) | 가장 긴 단계 | 그 단계(초) |",
          "|---|---|---:|---:|---|---:|"]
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
                 f"- 판정 · {g['reason']}",f"- 첫 불일치 단계 · {g.get('stage','판단 보류')} / {g.get('cause',g['reason'])}",""])
            causes[g.get("stage","판단 보류")]+=1
    for r in sorted((r for r in rows if r.get("done") and r.get("done_s",0)>=metrics["candidate"]["done_s"]["p95"]),key=lambda x:-x["done_s"]):
        spans={name:r.get("timings",{}).get(k,0) for k,name in (("intent_ms","의도"),("cypher_ms","Cypher 생성"),("db_ms","근거 조회"),("answer_ms","한국어 생성"))}
        top=max(spans,key=spans.get)
        slow.append(f"| {r['id']} | {markdown_value(r['question'])} | {r['first_s']:.3f} | {r['done_s']:.3f} | {top} | {spans[top]/1000:.3f} |")
    (out/"differences.md").write_text("\n".join(details)+"\n",encoding="utf8",newline="\n")
    (out/"slow.md").write_text("\n".join(slow)+"\n",encoding="utf8",newline="\n")
    (out/"comparisons.json.gz").write_bytes(gzip.compress(encoded(pair),mtime=0))
    print(json.dumps(metrics,ensure_ascii=False),dict(causes))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("run","judgments","destination"):parser.add_argument(name,type=Path)
    publish(parser.parse_args())

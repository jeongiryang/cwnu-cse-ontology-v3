"""Bind before/after grades, API audit fields, queries and client timings to the original first responses."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
from .capture import matched_dirs, records
from evaluation.university.report import distribution, primary_stage
from evaluation.qa_ledger import SCHEMA, current


def read(path):
    return json.loads(path.read_bytes())


def summarize(root,previous,candidate,out):
    out.mkdir(parents=True,exist_ok=True)
    allrows=[[],[]];allgrades=[Counter(),Counter()]
    data={};anomalies=[]
    with sqlite3.connect(out/"evaluation.sqlite3") as ledger:
        ledger.execute("PRAGMA foreign_keys=ON");ledger.executescript(SCHEMA)
        for cohort,dirs in zip(("기존 3,443","준비 500","독립 1,000"),matched_dirs(root,previous,candidate)):
            rows=[records(d/"responses.jsonl") for d in dirs]
            keys=[r["key"] for r in rows[0]]
            if keys!=[r["key"] for r in rows[1]]:raise ValueError("Unpaired student cases")
            grades=[read(d/"judgments.json") for d in dirs]
            paired=read(dirs[1]/"report/paired-comparison.json")
            data[cohort]={"paired":paired["groups"]["전체"],"changes":paired["grade_changes"]}
            with gzip.open(dirs[1]/"report/comparisons.json.gz","rt",encoding="utf8") as fh:
                references={v["key"]:v for v in json.load(fh)}
            for at,(items,marks,directory) in enumerate(zip(rows,grades,dirs)):
                seal=read(directory/"capture-seal.json")
                if seal["sha256"]!=hashlib.sha256((directory/"responses.jsonl").read_bytes()).hexdigest():
                    raise ValueError("First-response archive changed")
                allrows[at].extend(items);allgrades[at].update(m["grade"] for m in marks.values())
                current(ledger,directory,directory.name)
            cut={f:distribution([r.get(f) for r in rows[1]])["p95"] for f in ("first_s","done_s")}
            for a,b in zip(*rows):
                k=b["key"];mark=grades[1][k]
                lag=[f for f in cut if cut[f] is not None and b.get(f) is not None and b[f]>=cut[f]]
                if mark["grade"]=="P" and not lag:continue
                trace=b.get("trace") or {};ms=b.get("timings") or {}
                anomalies.append({"cohort":cohort,"id":b["id"],"key":k,"question":b["question"],
                    "fixture":b["fixture"],"primer":b["primer"],"prior_actual":a["answer"],"actual":b["answer"],
                    "reference_record":references[k],"grade":mark["grade"],"prior_grade":grades[0][k]["grade"],
                    "grading_reason":mark.get("reason"),"cause_stage":mark.get("stage"),"cause":mark.get("cause"),
                    "cause_basis":mark.get("stage_method"),"slow_clocks":lag,"cutoffs_s":cut,
                    "first_s":b.get("first_s"),"done_s":b.get("done_s"),
                    "prior_first_s":a.get("first_s"),"prior_done_s":a.get("done_s"),
                    "largest_pre_first_stage":primary_stage(ms,True),"largest_total_stage":primary_stage(ms),
                    "timings_ms":ms,"trace":trace,"error":b.get("error")})
            if cohort=="독립 1,000":
                specs=read(dirs[1]/"sheets.json")
                for label,d in zip(("previous_workbooks","candidate_workbooks"),dirs):
                    checked=[]
                    for r in records(d/"workbooks.jsonl"):
                        s=specs[r["id"]];actual=r["actual"]
                        checked.append({"id":r["id"],"previous_status_field":actual["status"],
                           "coursework":actual.get("coursework_status"),"expected_coursework":s["coursework_status"],
                           "certification":(actual.get("graduation_certification") or {}).get("status"),
                           "expected_certification":s["certification_status"],"workbook_differences":r["differences"]})
                    data[cohort][label]={"n":len(checked),"separate_fields_correct":sum(
                        v["coursework"]==v["expected_coursework"] and v["certification"]==v["expected_certification"] for v in checked),
                        "rows_with_differences":[v for v in checked if v["workbook_differences"]]}
    for i,name in enumerate(("previous","candidate")):
        if len(allrows[i])!=4943 or sum(allgrades[i].values())!=4943:raise ValueError("Incomplete cohort")
        data[name]={"build":(previous,candidate)[i],"first_attempts":len(allrows[i]),"grades":dict(allgrades[i]),
            "complete_rate":allgrades[i]["P"]/len(allrows[i]),"first_s":distribution([r.get("first_s") for r in allrows[i]]),
            "done_s":distribution([r.get("done_s") for r in allrows[i]]),"completed":sum(r.get("done",False) for r in allrows[i])}
    data["per_item_count"]=len(anomalies)
    (out/"comparison.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    (out/"per-item.jsonl.gz").write_bytes(gzip.compress("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in anomalies).encode(),mtime=0))
    lines=["# 첫 시도 비교", "", "한 번에 학생 한 명의 요청만 전송했다. 각 문항에서 두 버전의 순서를 번갈아 측정했다. 첫 글자는 화면용 본문의 첫 글자이고 완료는 스트림 종료 시점이다.", "",
           "| 문항군 | 버전 | 완전정답 | 첫 글자 중앙값 / P95(초) | 완료 중앙값 / P95(초) |",
           "|---|---|---:|---:|---:|"]
    for cohort in ("기존 3,443","준비 500","독립 1,000"):
        for arm,tag in (("before","변경 전"),("after","변경 후")):
            g=data[cohort]["paired"][arm];t=g["timings_s"]
            lines.append(f"| {cohort} | {tag} | {g['full']} / {g['conditions']} | {t['first_s']['median']:.2f} / {t['first_s']['p95']:.2f} | {t['done_s']['median']:.2f} / {t['done_s']['p95']:.2f} |")
    lines.extend(["","문항군별 첫 글자 또는 완료 시간이 95백분위 이상인 문항과 모든 오답의 실제 답변, 근거, 실행 쿼리와 단계별 시간은 문항별 기록에 담았다. 첫 글자 전에 끝난 실패는 정답률 분모에 포함한다."])
    (out/"README.md").write_text("\n".join(lines)+"\n",encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path);p.add_argument("previous");p.add_argument("candidate");p.add_argument("out",type=Path)
    a=p.parse_args();summarize(a.root,a.previous,a.candidate,a.out)

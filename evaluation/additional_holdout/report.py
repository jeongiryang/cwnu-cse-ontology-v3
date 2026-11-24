"""Bind evaluation cohorts to original student submissions for both accuracy and timing."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3

from evaluation.qa_ledger import SCHEMA, current
from evaluation.university.report import distribution, primary_stage, read, read_jsonl


CLOCKS = ("first_s", "done_s")


def pairs(root,a,b,retest=False,include_internal=False):
    cohorts=[("기존 3,443","rooms-legacy","audit-legacy","retest-legacy",3443),
             ("준비 500","rooms-independent","audit-prepared","retest-prepared",500),
             ("첫 독립 1,000","audit-fresh","audit-fresh","retest-fresh",1000),
             ("추가 독립 1,000","audit-extra","audit-extra","retest-extra",1000)]
    if include_internal:
        cohorts.append(("내부 신규 200","internal","internal","retest-internal",200))
        cohorts.append(("기존 대화 64","historic-rooms","historic-rooms","retest-historic-rooms",64))
    for label,one,two,fixed,n in cohorts:
        if retest:one,two=two,fixed
        yield label,(root/f"{one}-{a}",root/f"{two}-{b}"),n


def sealed(root,a,b,retest=False,include_internal=False):
    all_times = [{field: [] for field in CLOCKS} for _ in range(2)]
    for label,(one,two),n in pairs(root,a,b,retest,include_internal):
        for f in ("cases.json","sheets.json"):
            if (one/f).read_bytes()!=(two/f).read_bytes():raise ValueError("Unmatched inputs "+label)
        cases=read(one/"cases.json")
        if len(cases)!=n or len(set(c["key"] for c in cases))!=n:raise ValueError("Wrong cohort size")
        for arm,(directory,build) in enumerate(((one,a),(two,b))):
            seal=read(directory/"capture-seal.json")
            raw=(directory/"responses.jsonl").read_bytes()
            if seal["rows"]!=n or seal["build"]!=build or seal["sha256"]!=hashlib.sha256(raw).hexdigest():
                raise ValueError("The first attempts changed in "+directory.name)
            rows=read_jsonl(directory/"responses.jsonl")
            if any(row.get("build")!=build for row in rows):
                raise ValueError("Mixed product versions in "+directory.name)
            issued=read_jsonl(directory/"issued.jsonl")
            if [s["key"] for s in issued]!=[c["key"] for c in cases] or any(s.get("build")!=build for s in issued):
                raise ValueError("Missing or repeated first attempts in "+directory.name)
            fields=("key","id","question","fixture","primer")
            if [[row[f] for f in fields] for row in rows] != [[c[f] for f in fields] for c in cases]:
                raise ValueError("Different student inputs in "+directory.name)
            for field in CLOCKS:
                all_times[arm][field].extend(row.get(field) for row in rows)
    return [{field: distribution(values)["p95"] for field, values in arm.items()} for arm in all_times]


def latency_flags(row, group_metrics, overall_p95):
    flags = []
    for field, label in (("first_s", "첫 글자"), ("done_s", "완료")):
        value = row.get(field)
        if value is None:
            continue
        for scope, limit in (("문항군", group_metrics[field]["p95"]), ("전체", overall_p95[field])):
            if limit is not None and value >= limit:
                flags.append(f"{label} {scope} P95 이상")
    if row.get("done_s") is not None and row["done_s"] >= 60:
        flags.append("60초 이상")
    return flags


def counts(rows,marks):
    grades=Counter(g["grade"] for g in marks)
    return {"n":len(rows),"completed_streams":sum(bool(r.get("done")) for r in rows),"grades":grades,
            "complete":grades["P"],"accuracy_pct":round(grades["P"]*100/len(rows),3),
            "first_s":distribution([r.get("first_s") for r in rows]),"done_s":distribution([r.get("done_s") for r in rows])}


def spreadsheet_value(value):
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):
        return "'"+value
    return value


def csv_file(path,rows,headers):
    with path.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=headers);writer.writeheader()
        for row in rows:writer.writerow({k:spreadsheet_value(row.get(k)) for k in headers})


def publish(root,a,b,retest=False,include_internal=False):
    overall_p95 = sealed(root,a,b,retest,include_internal)
    if include_internal:
        folder = f"retest-internal-report-{b}" if retest else "internal-report"
    else:
        folder = f"retest-report-{b}" if retest else "extended-report"
    dest=root/"audit-split-paired"/folder
    labels=("고정판 첫 시도","수정판 재시험") if retest else ("직전판","고정판")
    dest.mkdir(parents=True,exist_ok=True)
    aggregate=[([],[]),([],[])];result={};audit=[];details=[];books=[];conflicts=[]
    transitions = {}
    regressions = []
    with closing(sqlite3.connect(dest/"evaluation.sqlite3")) as db, db:
        db.execute("PRAGMA foreign_keys=ON");db.executescript(SCHEMA)
        for label,dirs,_ in pairs(root,a,b,retest,include_internal):
            inputs=read(dirs[0]/"cases.json");by_arm=[]
            result[label]={}
            transitions[label] = Counter()
            for idx,(arm,path) in enumerate(zip(labels,dirs)):
                raw=read_jsonl(path/"responses.jsonl");grades=read(path/"judgments.json")
                if set(grades)!={r["key"] for r in raw}:raise ValueError("Incomplete semantic review")
                marks=[grades[r["key"]] for r in raw]
                for r,m in zip(raw,marks):
                    if m["answer_sha256"]!=hashlib.sha256(r["answer"].encode()).hexdigest():raise ValueError("Review hash mismatch")
                metrics=counts(raw,marks);result[label][arm]=metrics
                aggregate[idx][0].extend(raw);aggregate[idx][1].extend(marks)
                with gzip.open(path/"report/comparisons.json.gz","rt",encoding="utf8") as f:refs={v["key"]:v for v in json.load(f)}
                by_arm.append((raw,marks,metrics,refs))
                current(db,path,path.name)
                spec=read(path/"sheets.json")
                for row in read_jsonl(path/"workbooks.jsonl"):
                    expected=spec[row["id"]]
                    if expected["form"].get("department","컴퓨터공학과")!="컴퓨터공학과":continue
                    # The original CSE worksheet rubric assessed coursework only.
                    # These attachments contain course records and no certification decision.
                    coursework=expected.get("coursework_status",expected["expected"])
                    certification=expected.get("certification_status","확인 필요")
                    actual=row["actual"]
                    books.append({"문항군":label,"버전":arm,"첨부":row["id"],"기존 통합란":actual.get("status"),
                                  "이수 기준":coursework,"이수 표시":actual.get("coursework_status") or "미표시",
                                  "인증 기준":certification,"인증 표시":(actual.get("graduation_certification") or {}).get("status") or "미표시"})
            for pos,case in enumerate(inputs):
                key=case["key"];entry={"문항군":label,"문항":case["id"],"학생 질문":case["question"],"선행 질문":case["primer"],"첨부":case["fixture"]}
                is_anomaly=False
                previous_grade, next_grade = (data[1][pos]["grade"] for data in by_arm)
                transition = f"{previous_grade}→{next_grade}"
                transitions[label][transition] += 1
                entry["판정 변화"] = transition
                for index,(arm,(raw,marks,metrics,refs)) in enumerate(zip(labels,by_arm)):
                    row=raw[pos];mark=marks[pos];timings=row.get("timings") or {}
                    slow = latency_flags(row, metrics, overall_p95[index])
                    disagreement=mark.get("reader4")!=mark.get("reader27")
                    is_anomaly |= bool(slow or mark["grade"]!="P" or disagreement)
                    record={"실제 답변":row["answer"],"판정":mark["grade"],"채점":mark,"지연 지표":slow,
                            "첫 글자":row.get("first_s"),"완료":row.get("done_s"),"단계별 시간":timings,
                            "첫 글자 전 최장 단계":primary_stage(timings,True),"전체 최장 단계":primary_stage(timings),
                            "실행기록":row.get("trace"),"전송 결과":row.get("error"),"초기 발화 답변":(row.get("prior") or {}).get("answer")}
                    entry[arm]=record
                    ref=refs[key]
                    entry.update({"기준 답변":ref["expected"],"기준 자료":ref["reference_edition"],"근거 PDF 면":ref["reference_pages"],
                                  "원래 채점 근거":ref["original_rubric"],"원본 표 셀":case.get("cells",[])})
                    brief={"문항군":label,"문항":case["id"],"버전":arm,"학생 질문":row["question"],"선행 질문":row["primer"],"첨부":row["fixture"],
                           "기준 답변":ref["expected"],"실제 답변":row["answer"],"판정":mark["grade"],"채점 사유":mark.get("reason"),
                           "진단 단계":mark.get("stage"),"진단 근거":mark.get("cause"),"진단 방식":mark.get("stage_method"),
                           "첫 글자 초":row.get("first_s"),"완료 초":row.get("done_s"),"지연 지표":", ".join(slow),
                           "첫 글자 전 최장 단계":record["첫 글자 전 최장 단계"],"전체 최장 단계":record["전체 최장 단계"],
                           "기준 PDF 면":", ".join(map(str,ref["reference_pages"]))}
                    if slow or mark["grade"]!="P":audit.append(brief)
                    if disagreement:conflicts.append({**brief,"4B":mark.get("reader4"),"27B":mark.get("reader27"),"답변 SHA256":mark["answer_sha256"]})
                if previous_grade == "P" and next_grade != "P":
                    reviewed = entry[labels[1]]["채점"]
                    regressions.append({
                        "문항군":label,"문항":case["id"],"학생 질문":case["question"],"선행 질문":case["primer"],"첨부":case["fixture"],
                        "판정 변화":transition,labels[0]:entry[labels[0]]["실제 답변"],labels[1]:entry[labels[1]]["실제 답변"],
                        "기준 답변":entry["기준 답변"],"기준 자료":entry["기준 자료"],"기준 PDF 면":", ".join(map(str,entry["근거 PDF 면"])),
                        "채점 사유":reviewed.get("reason"),"진단 단계":reviewed.get("stage"),"진단 근거":reviewed.get("cause")})
                if is_anomaly:details.append(entry)
        assert db.execute("PRAGMA quick_check").fetchone()[0]=="ok"
    result["전체"]={arm:counts(raw,marks) for arm,(raw,marks) in zip(labels,aggregate)}
    expected=sum(n for _,_,n in pairs(root,a,b,retest,include_internal))
    assert all(t["n"]==expected for t in result["전체"].values())
    (dest/"comparison.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    (dest/"per-item.jsonl.gz").write_bytes(gzip.compress("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in details).encode(),mtime=0))
    cols=["문항군","문항","버전","학생 질문","선행 질문","첨부","기준 답변","실제 답변","판정","기준 PDF 면","채점 사유","진단 단계",
          "진단 근거","진단 방식","첫 글자 초","완료 초","지연 지표","첫 글자 전 최장 단계","전체 최장 단계"]
    csv_file(dest/"오답과-지연.csv",audit,cols)
    csv_file(dest/"채점자-판단차이.csv",conflicts,cols+["4B","27B","답변 SHA256"])
    csv_file(dest/"기존정답-이후오답.csv", regressions,
             ["문항군","문항","학생 질문","선행 질문","첨부","판정 변화",*labels,"기준 답변","기준 자료","기준 PDF 면","채점 사유","진단 단계","진단 근거"])
    transitions["전체"] = sum(transitions.values(), Counter())
    (dest/"판정변화.json").write_text(json.dumps(transitions, ensure_ascii=False, indent=2)+"\n",encoding="utf8")
    csv_file(dest/"컴공-이수와-인증.csv",books,["문항군","버전","첨부","기존 통합란","이수 기준","이수 표시","인증 기준","인증 표시"])
    lines=["# 고정판과 수정판 재시험 비교" if retest else "# 첫 시도 비교","","연구실 서버에서 학생 한 명의 요청을 순서대로 보냈다. 첫 글자는 공백을 제외한 첫 답변 본문이다. 첨부 업로드와 선행 발화 시간은 따로 기록했다.","",
           "| 문항군 | 버전 | 완전정답 | 완전정답률 | 첫 글자 중앙값 / P95 (초) | 완료 중앙값 / P95 (초) |","|---|---|---:|---:|---:|---:|"]
    for label in ("전체",*(c for c,_,_ in pairs(root,a,b,retest,include_internal))):
        for arm,s in result[label].items():
            def clocks(k):return " / ".join("미기록" if s[k][p] is None else f"{s[k][p]:.2f}" for p in ("median","p95"))
            lines.append(f"| {label} | {arm} | {s['complete']:,}/{s['n']:,} | {s['accuracy_pct']:.2f}% | {clocks('first_s')} | {clocks('done_s')} |")
    lines.extend(["","첫 글자 전에 실패한 요청도 정확도 분모에 포함했다. 본문을 관측한 요청으로 첫 글자 시간을 집계했고, 종료 시각이 기록된 요청은 전송 실패까지 걸린 시간도 완료 지표에 포함했다. 비교 데이터에는 각 지표의 관측 건수가 있다.",
                  "오답과 지연 표에는 부분정답·오답·실패와 함께, 각 버전의 전체 또는 문항군 95백분위 이상인 응답과 완료까지 60초 이상 걸린 응답을 담았다.",
                  f"먼저 비교한 버전에서 완전정답이었다가 다음 버전에서 부분정답·오답·실패가 된 문항은 {len(regressions):,}건이다. 기존정답-이후오답 표에서 두 답변과 원자료를 대조할 수 있다. 채점자가 다르게 본 문항도 따로 기록했다."])
    (dest/"README.md").write_text("\n".join(lines)+"\n",encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("action",choices=("verify","publish"));p.add_argument("root",type=Path);p.add_argument("previous");p.add_argument("candidate")
    p.add_argument("--retest",action="store_true")
    p.add_argument("--internal",action="store_true",help="Include the separate 200-question internal follow-up")
    args=p.parse_args();(sealed if args.action=="verify" else publish)(args.root,args.previous,args.candidate,args.retest,args.internal)

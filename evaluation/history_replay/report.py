"""Publish a comparison of sealed replay captures without changing the original transcripts."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from shutil import copyfile
from statistics import median

from evaluation.history_replay.inventory import ROOT, REPORTS, read, signature, write
from evaluation.student_field.fixture_errata import apply as review_sheet
from evaluation.history_replay.replay import compare_sheet


def read_lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line]


def write_gzip(path, value):
    body=(json.dumps(value,ensure_ascii=False,separators=(",",":"))+"\n").encode()
    path.write_bytes(gzip.compress(body,mtime=0))


def freeze(run, destination):
    destination.mkdir(parents=True,exist_ok=True)
    rows=read_lines(run/"responses.jsonl")
    books=read_lines(run/"workbooks.jsonl")
    grades={r["key"]:r for r in read(run/"graded.json")}
    assert len(rows)==len(grades)==len({r["key"] for r in rows})
    assert all(grades[r["key"]]["current"]==r["answer"] for r in rows)
    assert all(v["grade"] in ("P","S","F","E","H") for v in grades.values())
    builds={r["build"] for r in [*rows,*books]}
    if len(builds)!=1:raise ValueError("Mixed release evidence")
    for name in ("responses.jsonl","workbooks.jsonl"):
        copyfile(run/name,destination/name)
    judged={k:{f:v[f] for f in ("id","grade","reason","stage")} for k,v in grades.items()}
    for r in rows:judged[r["key"]]["answer_sha256"]=sha256(r["answer"].encode()).hexdigest()
    write(destination/"judgments.json",judged)
    workbook_grades={}
    expected=read(run/"sheets.json")
    for item in books:
        diff=compare_sheet(expected[item["id"]],item["actual"])
        if "differences" in item and item["differences"]!=diff:raise ValueError("Captured workbook difference changed")
        checked=review_sheet({"audit":{"fixture":item["id"],"differences":diff}})["audit"]
        workbook_grades[item["id"]]={"status":item["actual"]["status"],"grade":"F" if checked["differences"] else "P"}
        if checked.get("key_erratum"):workbook_grades[item["id"]]["reason"]=checked["key_erratum"]
    write(destination/"workbook-judgments.json",workbook_grades)
    return builds.pop(),rows,grades,workbook_grades


def group(row):
    if row["previous_pass"]:return "우리 챗봇에 과거 완전정답 기록이 있음"
    if row["previous_nonpass"]:return "우리 챗봇에 과거 부분정답·오답·오류만 채점됨"
    if row["ours_before"]:return "우리 챗봇 실행 기록은 있으나 이전 완전정답·오답 채점이 없음"
    return "팀원 챗봇에만 과거 실행 기록이 있음"


def elapsed(rows,field):
    values=sorted(r[field] for r in rows if r.get(field) is not None)
    return f"{median(values):.3f} / {values[ceil(.95*len(values))-1]:.3f}"


def answer(text):
    return "\n".join(("> "+line).rstrip() for line in text.splitlines())


def publish(source,final,intermediate=None,public=None):
    root=REPORTS/"history-replay"
    old,before,initial,wb0=freeze(source,root/"before")
    new,after,final_grades,wb1=freeze(final,root/"after")
    middle=freeze(intermediate,root/"intermediate") if intermediate else None
    mid_grades=middle[2] if middle else {}
    public_run=freeze(public,root/"public") if public else None
    if public_run and public_run[0]!=new:raise ValueError("Public checkpoint used a different release")
    manifest=read(source/"cases.json"); inventory=read(source/"inventory.json")
    assert {c["key"] for c in manifest}==initial.keys()==final_grades.keys()
    assert wb0.keys()==wb1.keys() and len(wb1)==inventory["distinct_workbooks"]
    original_books={r["id"]:r for r in read_lines(source/"workbooks.jsonl")}
    current_books={r["id"]:r for r in read_lines(final/"workbooks.jsonl")}
    different_books=[k for k in original_books if original_books[k]["sha256"]!=current_books[k]["sha256"] or original_books[k]["actual"]!=current_books[k]["actual"]]
    if different_books:raise ValueError(f"Check changed workbook payloads before publishing: {different_books}")
    rule_count=sum(len(r["actual"]["rules"]) for r in current_books.values())
    write(root/"inventory.json",inventory)
    write_gzip(root/"manifest.json.gz",manifest)
    write_gzip(root/"workbooks.json.gz",read(source/"sheets.json"))
    questions=read(ROOT/"evaluation/benchmark630/cases.json")
    qkeys=[signature(q["question"],q.get("fixture"),"") for q in questions]
    seminar=[k for q,k in zip(questions,qkeys) if q["group"] in ("교수","조교")]
    def counts(g):return Counter(v["grade"] for v in g.values())
    b,f=counts(initial),counts(final_grades);n=len(manifest)
    def pct(v):return f"{100*v/n:.2f}%"
    changed=[r for r in initial.values() if r["grade"]!="P" or final_grades[r["key"]]["grade"]!="P"
             or mid_grades.get(r["key"],{}).get("grade","P")!="P"]
    comparisons=[]; details=["# 재검사에서 부분정답 또는 오답이 나온 문항","",
        "모든 문항을 실행한 뒤 채점했다. 아래는 수정 전·중간·최종 전수검사 중 한 번이라도 완전정답을 받지 못한 문항의 실제 답변이다. 과거 정답 예는 같은 질문·첨부·대화 조건으로 우리 계열 챗봇에서 이미 채점된 기록이다.",""]
    for c in manifest:
        orig=initial[c["key"]];now=final_grades[c["key"]]
        comparisons.append({"key":c["key"],"id":c["id"],"question":c["question"],"fixture":c["fixture"],"primer":c["primer"],
            "references":c["rubrics"],"previous_group":group(orig),"prior_pass":orig["prior_correct"],
            "before":{k:orig[k] for k in ("current","grade","reason","stage","first_s","done_s","routes","pages")},
            "after":{k:now[k] for k in ("current","grade","reason","stage","first_s","done_s","routes","pages")}})
        if middle:
            m=mid_grades[c["key"]]
            comparisons[-1]["intermediate"]={k:m[k] for k in ("current","grade","reason","stage","first_s","done_s","routes","pages")}
    write_gzip(root/"comparisons.json.gz",comparisons)
    labels={"P":"완전정답","S":"부분정답","F":"오답","E":"실행 오류","H":"판단 보류"}
    final_stream={r["key"]:r for r in after}
    sheets=read(source/"sheets.json")
    for v in changed:
        k=v["key"];now=final_grades[k];prior=v["prior_correct"]
        marks=[labels[v["grade"]]]+([labels[mid_grades[k]["grade"]]] if middle else [])+[labels[now["grade"]]]
        details.extend([f"## {v['id']} · "+" → ".join(marks),"",v["question"],""])
        if v["fixture"]:
            sheet=sheets[v["fixture"]]
            details.extend([f"첨부한 가상 성적표는 [{v['fixture']}](../../{sheet['file']})이다.",""])
        if v["primer"]:details.extend(["선행 질문은 다음과 같다.","",answer(v["primer"]),""])
        details.extend(["**기준 답안**","", " / ".join(r if isinstance(r,str) else json.dumps(r,ensure_ascii=False) for r in v["reference"]) or now["reason"],""])
        sources=[f"[PDF 발췌 {page}쪽](../../sources/curriculum-2026.pdf#page={page})" for page in now["pages"]]
        if ids:=final_stream[k].get("interview_refs"):
            sources.append("[조교 인터뷰 "+", ".join(ids)+"](../../data/interview-policies.json)")
        if sources:details.extend(["대조한 원자료. "+" · ".join(sources),""])
        if prior:
            ref=prior["source"].split("reports/")[-1]
            details.extend(["**이전에 맞힌 실제 답변**","",answer(prior["answer"]),"",f"[이전 채점 실행 {prior['id']} · {prior['line']}행](../{ref}#L{prior['line']})",""])
        else:details.extend([group(v)+".",""])
        details.extend(["**수정 전 실제 답변**","",answer(v["current"]),"",
            f"{v['stage']} 단계. {v['reason']}" if v["grade"]!="P" else v["reason"],""])
        if middle and mid_grades[k]["grade"]!="P":
            m=mid_grades[k]
            details.extend(["**중간 수정본에서 놓친 실제 답변**","",answer(m["current"]),"",m["reason"],""])
        details.extend(["**최종 실제 답변**","",answer(now["current"]),""])
        if now["grade"]!="P":details.extend([f"{now['stage']} 단계. {now['reason']}",""])
    (root/"items.md").write_text("\n".join(details),encoding="utf8",newline="\n")
    common=sum(initial[k]["grade"]=="P" for k in qkeys),sum(final_grades[k]["grade"]=="P" for k in qkeys)
    prof=sum(initial[k]["grade"]=="P" for k in seminar),sum(final_grades[k]["grade"]=="P" for k in seminar)
    reg0=sum(x["previous_pass"] and x["grade"]!="P" for x in initial.values())
    reg1=sum(initial[k]["previous_pass"] and x["grade"]!="P" for k,x in final_grades.items())
    lost=sum(x["grade"]=="P" and final_grades[k]["grade"]!="P" for k,x in initial.items())
    backed=[f"# 기존 질문 전수 회귀검사 · 2026년 11월 23일","",
      f"과거 기록의 질문 원문 {inventory['unique_questions']:,}개를 첨부 파일·선행 발화까지 구분해 {n:,}가지 조건에서 실행했다. 첫 전수검사에서 완전정답 {b['P']:,}건({pct(b['P'])}), 최종 전수검사에서 {f['P']:,}건({pct(f['P'])})이었다. 우리 계열 챗봇이 과거에 한 번이라도 맞혔다가 처음 검사에서 놓친 문항은 {reg0}건, 최종 검사에서 놓친 문항은 {reg1}건이다.","",
      "| 검증 대상 | 수정 전 | 최종 |","|---|---:|---:|",
      f"| 전체 완전정답 | {b['P']:,}/{n:,} | {f['P']:,}/{n:,} |",
      f"| 부분정답 / 오답 / 응답 오류 | {b['S']} / {b['F']} / {b['E']} | {f['S']} / {f['F']} / {f['E']} |",
      f"| 원래 630문항 | {common[0]}/630 | {common[1]}/630 |",
      f"| 그중 교수·조교 문항 | {prof[0]}/{len(seminar)} | {prof[1]}/{len(seminar)} |",
      f"| 가상 성적표 원자료 판정 | {sum(x['grade']=='P' for x in wb0.values())}/{len(wb0)} | {sum(x['grade']=='P' for x in wb1.values())}/{len(wb1)} |",
      f"| 스트리밍 첫 본문 중앙값 / 95백분위 (초) | {elapsed(before,'first_s')} | {elapsed(after,'first_s')} |",
      f"| 스트리밍 완료 중앙값 / 95백분위 (초) | {elapsed(before,'done_s')} | {elapsed(after,'done_s')} |","",
      f"수정 전 통과한 문항 중 최종 전수검사에서 완전정답을 잃은 경우는 {lost}건이다. [문항별 실제 답변·이전 정답·근거와 원인](items.md)","",
      "| 과거 실행 기록 | 입력 조건 | 수정 전 완전정답 | 최종 완전정답 |","|---|---:|---:|---:|"]
    for name in dict.fromkeys(group(x) for x in initial.values()):
        keys=[k for k,x in initial.items() if group(x)==name]
        backed.append(f"| {name} | {len(keys):,} | {sum(initial[k]['grade']=='P' for k in keys):,} | {sum(final_grades[k]['grade']=='P' for k in keys):,} |")
    if middle:
        mid_count=counts(mid_grades);mid_lost=[r["id"] for k,r in mid_grades.items() if r["grade"]!="P" and initial[k]["grade"]=="P"]
        backed.extend(["",f"첫 수정본은 전수검사에서 {mid_count['P']:,}/{n:,}건을 맞혔다. 전체 교양과 기초교양 학점을 함께 묻는 {', '.join(mid_lost)}에서 전체 교양 값이 빠졌다. 최종 수정본은 두 항목을 함께 조회한다. [중간 수정본의 실제 결과](intermediate/responses.jsonl)"])
    backed.extend(["","## 측정 범위","",
        f"- 고정 원본 평가 아카이브 {inventory['archived']:,}행과 보존된 배포·브라우저 점검 4회를 복원했다. 같은 문장이라도 파일·대화 맥락이 다르면 별도 조건이다. 첨부가 있는 질문은 {inventory['with_file']}건, 앞선 발화가 필요한 질문은 {inventory['with_primer']}건이다. 원래 630문항의 입력 조건은 628가지이며, 원래 평가지 총점은 문항 번호 630개로 집계했다.",
        f"- 가상 성적표의 최종 판정뿐 아니라 {rule_count:,}개 요건 항목 및 인정·제외·확인 필요 행을 포함한 전체 판정 결과를 두 전수검사 간에도 대조해 일치를 확인했다.",
        "- 서버 저장 이력이 없는 일반 이용자의 개인 대화는 포함하지 않았다. 가상 성적표 110개는 기존 양식으로 제출하고, 팀원 개인판정 사례 8개는 당시 과목·성적·학점 행을 보존한 엑셀로 제출했다. J5-X016은 이전에 확정된 정답표 정정에 따라 원본 행의 전공필수 21 + 전공선택 60 = 81학점으로 채점했다. [정정 근거](../../evaluation/student_field/fixture_errata.py)",
        f"- 수정 전 제품은 `{old}`, 최종 평가 제품은 `{new}`이다. 19쪽 그래프와 연구실 모델을 그대로 사용했다. 두 전수검사 모두 1인 순차 요청이며, 시간은 서버 내부 HTTP 클라이언트에서 첫 본문 델타와 완료 이벤트까지 잰 값이다. 공개 인터넷과 브라우저 렌더링 지연은 여기에 포함되지 않는다.",
        "- 중간 검증에서 보조 모델 식별 파일 누락을 발견했다. 그 설정으로 실행한 37건과 3,443건은 모두 점수에서 제외하고 실제 답변은 보존했다. 최종 검사는 배포 대상 Git 커밋 전체를 체크아웃하고 운영과 모델·그래프 식별자가 같은지 확인한 뒤 처음부터 다시 실행했다. [중간 실행 조건](diagnostics/all/run-info.json)",
        "- 수정 전 일반 질문은 운영 앱으로 보냈다. 성적표 질문과 최종 수정본은 운영 사용자의 임시 성적표를 밀어내지 않도록 별도 프로세스에서 같은 운영 설정·그래프·실제 모델로 실행했다.",
        "- 판정은 같은 입력에서 이미 채점된 실제 답변의 의미·근거 일치, 기존 원자료 기반 항목별 채점, 문항별 의미 대조를 사용했다. 일부만 맞거나 묻지 않은 표에서 답하면 완전정답에서 제외했다. 기존 문항을 재사용한 회귀검사이므로 처음 접하는 질문의 정확도를 추정하는 점수로 쓰지 않는다.","",
        "[질문별 비교 전체 (gzip JSON)](comparisons.json.gz) · [질문·첨부·대화 조건](manifest.json.gz) · [원본 202개 실행 색인](archive-index.json.gz) · [서버·모델 식별자](runtime.json) · [수정 전 실제 스트림 본문](before/responses.jsonl) · [최종 실제 스트림 본문](after/responses.jsonl) · [최종 성적표 판정](after/workbooks.jsonl)",""])
    if public_run:
        _,rows,pub_grades,pub_books=public_run
        backed.extend([f"공개 주소에서 실제 브라우저로 제출하고 화면 본문과 스트리밍 원문이 일치하는지 확인했다. 같은 버전의 기존 질문 {len(rows)}개를 실행해 완전정답 {sum(x['grade']=='P' for x in pub_grades.values())}개, 첨부 성적표 {len(pub_books)}개 중 판정 일치 {sum(x['grade']=='P' for x in pub_books.values())}개를 확인했다. [공개 주소에서 받은 답변](public/responses.jsonl)",""])
    (root/"README.md").write_text("\n".join(backed),encoding="utf8",newline="\n")
    print(f"before {dict(b)} after {dict(f)} prior regressions {reg0} -> {reg1} new regressions {lost}")


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("original",type=Path);args.add_argument("final",type=Path)
    args.add_argument("--intermediate",type=Path)
    args.add_argument("--public",type=Path)
    options=args.parse_args()
    publish(options.original,options.final,options.intermediate,options.public)

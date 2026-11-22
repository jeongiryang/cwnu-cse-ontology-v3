"""Publish per-question responses, review notes and paired browser timings."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median,quantiles
import subprocess

from evaluation.distillation.assess import GRADES,records
from evaluation.distillation.report import display_gold,quoted,stage,trace
from evaluation.policy_compare.report import source as legacy_source
from evaluation.policy_compare.review import OUT as PREV
from .review import all_marks,bank,runs_ready,save,rubric
from .measure import ROOT,OUT,BANKS

LABELS={"630":"기존 630","common":"기존 공통 36문항과 성적표 4문항","fresh":"미학습 신규 40","independent":"별도 독립 500","sealed":"추가 수정 후 첫 평가 40","confirmation":"3차 수정본 확정 후 새 문항 16","unseen":"최종본 확정 후 새 문항 12"}
VERSIONS={"baseline":"수정 전","candidate":"6건 원인 수정 후","final":"독립 평가 후 추가 수정","release":"영역 예시 수정 후","verified":"최종본","teacher":"팀원"}
PROD={"baseline":"cf60c18","candidate":"77f3fdc","final":"3e2525d","release":"4205c43","verified":"6316a87"}
def write(path,lines):
    (OUT/path).write_text("\n".join(lines).rstrip()+"\n",encoding="utf8",newline="\n")
def pair_time(r):
    return " / ".join(f"{r[k]/1000:.3f}" if r.get(k)!=None else "—" for k in ("first_text_ms","total_client_ms"))
def stats(rows,field):
    v=[r[field]/1000 for r in rows if r["outcome"]=="done" and r.get(field)!=None]
    if not v:return [None,None]
    return [median(v),quantiles(v,n=100,method="inclusive")[94] if len(v)>1 else v[0]]
def numbers(v):
    return " / ".join("—" if n is None else f"{n:.3f}" for n in v)
def score(js,rs):
    cs=Counter(js[k]["grade"] for k in rs)
    return {"n":len(rs),"grades":dict(cs),"accuracy":cs["P"]/len(rs),"first":stats(rs.values(),"first_text_ms"),
            "done":stats(rs.values(),"total_client_ms"),"wire_ok":sum(r.get("wire_matches_ui",False) for r in rs.values()),
            "streamed":sum((r.get("chunks") or 0)>1 for r in rs.values())}
def row(title,js,rs):
    v=score(js,rs);g=v["grades"]
    return f"| {title} | {g.get('P',0)}/{v['n']} ({v['accuracy']:.1%}) | {g.get('S',0)} | {g.get('F',0)} | {g.get('H',0)} | {g.get('E',0)} | {numbers(v['first'])} | {numbers(v['done'])} |"
def reference(q,tag):
    if tag in ("common","630"):return legacy_source(q)
    words=[]
    if q["pages"]:words.append("PDF 발췌 "+", ".join(map(str,q["pages"]))+"쪽")
    if q.get("source"):words.append(q["source"])
    if q.get("source_ids"):words.append("원문 행 "+" · ".join(x.removeprefix("pdf19:curriculum:2026:") for x in q["source_ids"]))
    return " / ".join(words)
def heading(s,level=3):
    return ["","#"*level+" "+s,""]
def summarize(final,release=False,verified=False):
    runs=runs_ready(final,release,verified)
    marks,pending=all_marks(runs)
    if pending:raise SystemExit(f"{len(pending)} questions still need a decision")
    rounds=["baseline","candidate"]+(["final"] if final or release or verified else [])+(["release"] if release or verified else [])+(["verified"] if verified else [])
    last=rounds[-1]
    meta={}; paired={}; summary=[
        "# 정확도와 브라우저 스트리밍 시간","",
        "첫 본문은 전송 버튼을 누른 뒤 사용자가 읽을 수 있는 글자가 처음 화면에 나타난 시점이다. 완료는 브라우저에서 한 답변의 스트림이 끝나고 다시 입력할 수 있게 된 시점이다. 시간은 초 단위 중앙값 / 95백분위수다. 완전정답만 정확도 분자에 포함했다.","",
        "| 문항·버전 | 완전정답 | 부분 | 오답 | 판단 보류 | 실행 오류 | 첫 본문 중앙 / p95 (초) | 완료 중앙 / p95 (초) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for tag in ("630","fresh","independent","sealed","confirmation","unseen"):
        for version in rounds:
            name=version+"-"+tag
            if name not in runs:continue
            rs=runs[name];js=marks[name]
            summary.append(row(LABELS[tag]+" · "+VERSIONS[version],js,rs))
    teacher=records(PREV/"teacher-holdout.jsonl");teacher_marks=json.loads((PREV/"judgments.json").read_text("utf8"))["teacher-holdout"]
    trows=["","## 팀원과 공통인 학사 질문 36개","","| 버전 | 완전정답 | 부분 | 오답 | 판단 보류 | 실행 오류 | 첫 본문 중앙 / p95 (초) | 완료 중앙 / p95 (초) |",
           "|---|---:|---:|---:|---:|---:|---:|---:|",row("팀원 (직전 실제 측정)",teacher_marks,teacher)]
    for version in rounds:
        rs=runs[version+"-common"];js=marks[version+"-common"];trows.append(row(VERSIONS[version],js,{k:rs[k] for k in teacher}))
    summary.extend(trows)
    pair_lines=["","## 같은 질문에 대한 시간 변화","",
                "| 질문 집합 | 비교 | 첫 본문 차이 중앙값 (초) | 완료 차이 중앙값 (초) | 완료가 더 빠른 문항 |",
                "|---|---|---:|---:|---:|"]
    for tag in ("630","fresh","independent","sealed","confirmation","unseen"):
        for v in rounds[1:]:
            prev="baseline-"+tag;now=v+"-"+tag
            if now not in runs or prev not in runs:continue
            ids=[k for k,r in runs[now].items() if r["outcome"]=="done" and runs[prev][k]["outcome"]=="done" and
                 all(r.get(f)!=None and runs[prev][k].get(f)!=None for f in ("first_text_ms","total_client_ms"))]
            if not ids:continue
            delta={f:[(runs[now][k][f]-runs[prev][k][f])/1000 for k in ids] for f in ("first_text_ms","total_client_ms")}
            faster=sum(t<0 for t in delta["total_client_ms"])
            first,done=(median(delta[f]) for f in ("first_text_ms","total_client_ms"))
            paired[now]=dict(n=len(ids),first_delta_s=first,done_delta_s=done,faster=faster)
            pair_lines.append(f"| {LABELS[tag]} | {VERSIONS[v]} − 수정 전 | {first:+.4f} | {done:+.4f} | {faster}/{len(ids)} |")
    pair_lines+=["","음수는 수정본이 빨랐다는 뜻이다. 각 문항의 두 실측값을 짝지어 뺐다."]
    summary+=["","팀원 수치는 직전 공개 서비스 측정 당시의 동일 질문과 실제 답변이다. 우리 앱은 모든 버전을 같은 PC에서 같은 연구실 27B와 동일한 의도 분류 어댑터로 측정했다. 서로 다른 네트워크 경로를 포함한 학생 체감 시간이다.","",
              "[팀원만 맞힌 6건의 원문·원인](six.md) · [공통 36문항의 실제 답변 비교](common36.md)","","## 독립 500문항의 구성","",
              "| 유형 | "+" | ".join(VERSIONS[v] for v in rounds)+" |","|---|"+"---:|"*len(rounds)]
    for g in dict.fromkeys(q["group"] for q in bank("independent").values()):
        ids=[k for k,q in bank("independent").items() if q["group"]==g]
        vals=[f"{sum(marks[m+'-independent'][k]['grade']=='P' for k in ids)}/{len(ids)}" for m in rounds]
        summary.append("| "+g+" | "+" | ".join(vals)+" |")
    summary+=pair_lines
    if verified or release:
        summary+=["","## "+VERSIONS[last]+"의 응답 경로별 시간","",
                  "서버가 기록한 한국어 답변 모델의 생성 시간으로 나눴다. 각 시간은 브라우저에서 실측한 초 단위 중앙값 / 95백분위수다.","",
                  "| 문항 | 경로 | 건수 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|"]
        for tag in ("630","independent"):
            result=runs[last+"-"+tag].values()
            for generates,label in ((False,"원문 조회·계산·검증 답변"),(True,"한국어 모델 생성")):
                subset=[r for r in result if r["outcome"]=="done" and
                        (r["terminal"]["timings"].get("answer_ms",0)>0)==generates]
                if subset:
                    summary.append(f"| {LABELS[tag]} | {label} | {len(subset)} | {numbers(stats(subset,'first_text_ms'))} | {numbers(stats(subset,'total_client_ms'))} |")
    summary+=["","## 평가 방법","",
              "- 최초 답변을 보존했다. 각 문항은 독립된 브라우저 세션에서 한 번 제출했고 같은 GPU에 동시 요청을 보내지 않았다. 엑셀 문항은 매번 해당 가상 파일을 실제 업로드했다. 채팅 시간은 업로드 완료 뒤 질문 제출부터 계산했다.",
              "- 기존 630에는 교수·조교·학생 질문, 표현 변형, 서비스 안전성과 성적표가 들어 있다. 미학습 40, 별도 독립 500, 최종 검증 40은 서로 겹치지 않게 고정했다. 독립 500은 PDF 19쪽 전부를 다루고 서로 다른 원문 행 373개를 참조한다. 한 규정은 대상이나 연산을 바꾸어 다시 물을 수 있다.",
              "- 교양·전공 표 셀과 연계 기호의 원문 대조는 원본 PDF에서 별도로 실행했다. 교수·조교 정답과 엑셀 판정 기준을 함께 사용했다. 어순·답변 길이·특정 형식은 채점 기준에서 제외했다.",
              "- 모델은 원래 27B 체크포인트와 같은 어댑터로 고정했다. 학습 또는 정답 캐시 추가 없이 조회·계산·판정 연결 코드를 수정했다. 독립 500은 추가 수정 전 성능을 볼 때만 완전한 미관측 집합이다. 추가 수정 후 같은 문항 수치는 회귀 확인용이다.",
              "- 한국어 생성 온도는 0.3이다. 구조화된 조회 경로 밖의 생성 답변과 네트워크 지연은 실행마다 달라질 수 있다. 측정값은 해당 회차의 한 사용자 기준이다.",
              "- 정답과 합치 여부가 불명확한 응답은 문항과 응답을 대조했다. 로그에서 처음 틀린 내부 단계를 식별할 수 없는 경우 관측 범위를 명시했다."]
    if release or verified:
        summary.append("- 세 번째 코드를 확정한 뒤 16문항을 새로 만들었다. 최종 코드를 확정한 뒤 별도로 12문항을 만들었다. 이전 질문과 과목·조회 조합을 대조하고 PDF와 조교 규정에서 정답을 정했다. 각 버전에서 최초 응답을 한 번씩 수집한 뒤 채점했다.")
    groupnotes=[]
    for group in ("교수","조교"):
        ids=[k for k,q in bank("630").items() if q["group"]==group]
        groupnotes.append(group+" "+" → ".join(str(sum(marks[v+"-630"][k]["grade"]=="P" for k in ids))+"/"+str(len(ids)) for v in rounds))
    summary+=["","기존 출제자별 완전정답은 "+" / ".join(groupnotes)+"이다.","",
              "[남은 오답·부분정답 문항별 원문](remaining.md) · [모든 문항과 실제 응답](items.md) · [측정 원본 목록](manifest.json) · [원본 PDF 셀 대조](source-check.json)"]
    fixnote=OUT/"changes.md"
    if fixnote.exists():summary+=["","[첫 회차 오답 원문·단계](first-pass-remaining.md) · [평가 종료 후 수정한 원인과 범위](changes.md)"]
    if release or verified:summary+=["","[두 번째 평가에서 남은 예시 오류](second-pass-remaining.md)"]
    if verified:summary+=["","[세 번째 평가에서 답변 일부를 누락한 네 문항](third-pass-remaining.md)"]
    if verified:
        def complete(run):
            return sum(j["grade"]=="P" for j in marks[run].values())
        summary[2:2]=[
            f"기존 630문항은 {complete('baseline-630')}/630에서 {complete('verified-630')}/630으로, 별도 500문항은 {complete('baseline-independent')}/500에서 {complete('verified-independent')}/500으로 바뀌었다. 최종 코드를 확정한 뒤 새로 만든 12문항에서는 {complete('verified-unseen')}/12가 완전정답이었다.","",
            "[팀원만 맞혔던 여섯 문항의 실제 답변과 원인](six.md) · [최종 평가에 남은 오답과 부분정답](remaining.md)",""]
    write("README.md",summary)
    common=["# 공통 36문항의 실제 답변","","팀원 원문은 직전 공개 서비스 측정에서 저장한 값이다. 시간은 첫 본문 / 완료 초다."]
    for k,tr in teacher.items():
        q=bank("common")[k];common+=heading(k+" · "+q["question"])
        common+=["원자료 정답　"+q["gold"],"","팀원 · "+GRADES[teacher_marks[k]["grade"]]+" · "+pair_time(tr)+"초","",quoted(tr["text"])]
        for v in rounds:
            r=runs[v+"-common"][k];j=marks[v+"-common"][k]
            common+=["",VERSIONS[v]+" · "+GRADES[j["grade"]]+" · "+pair_time(r)+"초","",quoted(r["text"])]
    write("common36.md",common)
    all_items=["# 전체 문항과 실제 답변",""]
    failures=["# 남은 오답과 부분정답","","각 항목은 화면에 도착한 최초 응답으로 판정했다. 근거에는 기준 답과 실제 조회 단계가 함께 있다."]
    for tag in ("630","common","fresh","independent","sealed","confirmation","unseen"):
        lname=last+"-"+tag
        if lname not in runs:continue
        failures+=heading(LABELS[tag],2)
        lines=["# "+LABELS[tag]+" 전체 결과",""]
        fail_count=0
        for k,q in bank(tag).items():
            j=marks[lname][k];r=runs[lname][k]
            gold=rubric(q,tag)
            top=heading(k+" · "+GRADES[j["grade"]])
            common_lines=[q["question"],"","기준 답　"+gold,"","원자료　"+reference(q,tag)]
            lines+=top+common_lines
            for v in rounds:
                run=v+"-"+tag
                if run not in runs:continue
                ans=runs[run][k]
                lines+=["",VERSIONS[v]+" · "+GRADES[marks[run][k]["grade"]]+" · "+pair_time(ans)+"초","",quoted(ans.get("text",""))]
            if j["grade"]!="P":
                st,obs=stage(q,r,j)
                detail=["","판정 이유　"+j["reason"],"","관측 단계　"+st+". "+obs]
                failures+=top+common_lines+["","실제 답변　"+pair_time(r)+"초","",quoted(r.get("text",""))]+detail
                lines+=detail;fail_count+=1
        if not fail_count:failures+=["전 문항 완전정답."]
        write("items-"+tag+".md",lines);all_items.append("- ["+LABELS[tag]+"](items-"+tag+".md)")
    write("items.md",all_items);write("remaining.md",failures)
    if not (final or release or verified):write("first-pass-remaining.md",["# 추가 수정 전 첫 회차 오답과 부분정답",*failures[1:]])
    for name,rs in runs.items():
        path=OUT/(name+".jsonl")
        with path.open(encoding="utf8") as f:header=json.loads(f.readline())
        version,tag=name.split("-")
        bank_path=ROOT/(BANKS[tag][0] or "evaluation/benchmark630/cases.json")
        if hashlib.sha256(bank_path.read_bytes()).hexdigest()!=header["sha256"]:
            raise ValueError("Question file hash differs from actual capture: "+name)
        product_ref=PROD[version]
        product_tree=subprocess.check_output(["git","rev-parse",product_ref+":curriculum"],cwd=ROOT,text=True).strip()
        meta[name]={"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"browser":header.get("browser"),
                    "capture_checkout":header.get("commit"),"product":product_ref,"curriculum_tree":product_tree,
                    "case_hash":header.get("sha256"),"start":header.get("start"),
                    **score(marks[name],rs)}
    save(OUT/"manifest.json",meta)
    save(OUT/"paired-latency.json",paired)
    print("\n".join(summary[4:next(i for i,x in enumerate(summary) if i>4 and "독립 500문항의 구성" in x)]))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--final",action="store_true");p.add_argument("--release",action="store_true");p.add_argument("--verified",action="store_true")
    args=p.parse_args();summarize(args.final,args.release,args.verified)

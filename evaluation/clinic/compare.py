"""Combine paired visible first attempts; keep development, blind, and regression results identifiable."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from statistics import median
from evaluation.student_field.assess import loadrun
from evaluation.student_field.report import latency, seconds, write_report
from evaluation.student_field.teacher import HERE,OUT,ROOT,read,save

BANKS=(("dev","clinic-dev400","개선용 400"),("blind","clinic-blind100","유보 100"),
       ("630","legacy630","기존 630"),("prior500","solo-independent500","직전 500"))


def collect(prefix,suffix,bank):
    tag=f"{prefix}-{suffix}";qs,rows=loadrun(tag,bank);scores=read(OUT/f"{tag}-judgments.json")
    logs=ROOT/"reports/qa-history/runs/student-field"/(tag+".jsonl.gz")
    with gzip.open(logs,"rt",encoding="utf8") as f:
        archived={r["id"]:r for r in map(json.loads,f) if r.get("input") and r["id"] in rows}
    assert len(archived)==len(qs)
    for q in qs:
        a=archived[q["id"]];r=rows[q["id"]]
        assert a["input"]==q["question"] and a["answer"]==r["text"]
    return [(q,rows[q["id"]],scores[q["id"]]) for q in qs]


def stats(data):
    return dict(n=len(data),grade=dict(Counter(g["grade"] for _,_,g in data)),latency=latency([r for _,r,_ in data]),
                uploads=sum(bool(r.get("audit")) for _,r,_ in data),files=len({q['fixture'] for q,_,_ in data if q.get('fixture')}),
                file_engine_exact=sum(not r['audit']['differences'] for _,r,_ in data if r.get('audit')),
                file_chat_exact=sum(g['grade']=='P' for _,r,g in data if r.get('audit')),
                long_first=sum((r.get("first_text_ms") or 0)>=5000 for _,r,_ in data),
                long_done=sum((r.get("total_client_ms") or 0)>=10000 for _,r,_ in data))


def main(final):
    folder=ROOT/"reports/clinic";summary={};lines=["# 추가 학생 상담 500문항 평가","",
        "2026학년도 컴퓨터공학 교육과정과 조교 인터뷰에서 정답을 정했다. 연구실의 Qwen 27B와 채팅 서버를 켜 둔 상태에서 Edge로 매번 한 사용자·한 요청을 제출했다. 첫 글자는 화면에 첫 본문이 표시된 시각이며, 완료는 같은 화면의 스트리밍 종료 시각이다. 엑셀 업로드는 별도로 측정했다.","",
        "과목 조합·학점·시험 점수·첨부 파일을 바꿔 구성한 450문항과 개별 작성 상담 사례 50문항을 포함한다. 이번 500문항은 모의 학생 질문이다. 수정에 쓴 400문항과 수정본 고정 후 채점한 100문항의 첫 응답을 보존했다. [문항 해시와 과거 문항 중복 점검](frozen.json).","",
        "| 묶음 | 버전 | 완전정답 | 부분 | 오답 | 오류 | 첫 글자 중앙값 / P95 | 완료 중앙값 / P95 | 첫 글자 ≥5초 / 완료 ≥10초 |",
        "|---|---|---:|---:|---:|---:|---|---|---:|"]
    for pre,title in (("clinic-base","이전"),(final,"개선")):
        data={s:collect(pre,s,b) for s,b,_ in BANKS}
        for k,d in [("new500",data['dev']+data['blind']),*data.items()]:
            a=stats(d);summary.setdefault(pre,{})[k]=a
            label=dict((s,l) for s,b,l in BANKS).get(k,"새 500 전체")
            g=a["grade"];t=a["latency"]
            lines.append(f"| {label} | {title} | {g.get('P',0)}/{a['n']} | {g.get('S',0)} | {g.get('F',0)} | {g.get('E',0)} | {seconds(t['first_median'])} / {seconds(t['first_p95'])} | {seconds(t['done_median'])} / {seconds(t['done_p95'])} | {a['long_first']} / {a['long_done']} |")
    lines+=["","## 성적표와 문항별 기록",""]
    for pre,title in (("clinic-base","이전"),(final,"개선")):
        s=summary[pre]["new500"]
        lines.append(f"- {title} 버전은 가상 엑셀 {s['files']}종을 {s['uploads']}회 제출했다. 파일 판정이 독립 정답과 일치한 횟수는 {s['file_engine_exact']}회, 이어진 채팅까지 정답인 횟수는 {s['file_chat_exact']}회다.")
        for suffix,bank,label in BANKS:
            tag=pre+"-"+suffix;lines.append(f"  - {label} [오답·지연 원인](../student-field/{tag}-items.md) · [전체 질문·답변과 시간](../student-field/{tag}.jsonl)")
    lines+=["","파일·채팅 기록은 답변 원문과 보존본을 문항별로 대조했다. [전체 보존 기록](../qa-history/README.md)."]
    save(folder/"comparison.json",summary);write_report(folder/"README.md",lines)
    print(json.dumps({k:v["new500"] for k,v in summary.items()},ensure_ascii=False))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("final");main(p.parse_args().final)

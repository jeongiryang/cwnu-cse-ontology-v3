"""Combine paired visible first attempts; keep development, blind, and regression results identifiable."""
import argparse
from collections import Counter
import gzip
import json
from evaluation.student_field.assess import loadrun
from evaluation.student_field.report import latency, seconds, write_report
from evaluation.student_field.teacher import OUT,ROOT,read,save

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
                generated_fallback=sum("intent" in (r.get("terminal") or {}).get("trace",{}) for _,r,_ in data),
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
    versions=[("clinic-base","이전")]
    if final!="clinic-v1":versions.append(("clinic-v1","1차 개선"))
    versions.append((final,"최종"))
    for pre,title in versions:
        data={s:collect(pre,s,b) for s,b,_ in BANKS}
        for k,d in [("new500",data['dev']+data['blind']),*data.items()]:
            a=stats(d);summary.setdefault(pre,{})[k]=a
            label=dict((s,l) for s,b,l in BANKS).get(k,"새 500 전체")
            g=a["grade"];t=a["latency"]
            lines.append(f"| {label} | {title} | {g.get('P',0)}/{a['n']} | {g.get('S',0)} | {g.get('F',0)} | {g.get('E',0)} | {seconds(t['first_median'])} / {seconds(t['first_p95'])} | {seconds(t['done_median'])} / {seconds(t['done_p95'])} | {a['long_first']} / {a['long_done']} |")
    first=summary["clinic-v1"]["blind"]["grade"]
    lines+=["",f"유보 답변을 보기 전 고정한 1차 개선본의 첫 성적은 100문항 중 완전정답 {first.get('P',0)}건, 부분정답 {first.get('S',0)}건, 오답 {first.get('F',0)}건이다. 이후 같은 문항으로 얻은 결과는 수정 확인 점수다.","",
            "과목표에서 학점·학기·이론·실기·역량 조건을 동시에 만족하는 행을 고르고, 취소나 추가 이수로 달라지는 학점만 계산하도록 고쳤다. 성적표에서는 선택한 행의 실제 인정학점과 과목 수를 각각 계산한다. 0학점 필수 과목도 이수한 경우 과목 수에 포함한다.",
            "","초기 응답은 과목별 사실을 찾고도 여러 조건의 교집합을 구하지 않거나 원래 장바구니 학점을 모두 더했다. 개인 교양 상한과 영어 면제 예상 점수에서도 기존 값만 비교했다. 수정 후에는 학생이 제시한 가정을 적용한 수치를 계산한 다음 해당 PDF 행의 출처를 붙인다.",
            "","유보 평가에서는 ‘130학점’ 속의 ‘0학점’을 독립된 조건처럼 읽어 전공필수 한 항목만 답한 사례가 나왔다. 숫자 경계와 조회할 판정 범위를 고쳤다. 전과 적용연도·심층상담 횟수에는 조교 인터뷰를 연결했고, 편성 과목 전체 집계와 개인 졸업 기준도 구별했다.",
            "","## 성적표와 문항별 기록",""]
    for pre,title in versions:
        s=summary[pre]["new500"]
        lines.append(f"- {title} 버전은 가상 엑셀 {s['files']}종을 {s['uploads']}회 제출했다. 파일 판정이 독립 정답과 일치한 횟수는 {s['file_engine_exact']}회, 이어진 채팅까지 정답인 횟수는 {s['file_chat_exact']}회다.")
        for suffix,bank,label in BANKS:
            tag=pre+"-"+suffix;lines.append(f"  - {label} [오답·지연 원인](../student-field/{tag}-items.md) · [전체 질문·답변과 시간](../student-field/{tag}.jsonl)")
    tag=final+"-confirm";confirmation=OUT/(tag+"-judgments.json")
    if confirmation.exists():
        conf=stats(collect(final,"confirm","clinic-confirm12"));summary[final]["confirm12"]=conf
        lines+=["",f"별도로 남겨 둔 12문항은 최종 제품 고정 후 첫 시도에서 {conf['grade'].get('P',0)}/12였다. [추가 독립 질문과 답변](../student-field/{tag}.jsonl) · [문항별 판정과 시간](../student-field/{tag}-items.md)."]
    s=summary[final]["new500"]
    lines+=["",f"최종 새 500문항에서 27B 의도·자유 생성 경로로 넘어간 응답은 {s['generated_fallback']}건이다. 표와 규정에서 직접 계산하거나 엑셀 판정 결과를 읽은 답변도 동일한 브라우저 스트리밍 경로로 측정했다. 이 시간은 로컬 UI 측정값이다."]
    lines+=["","파일·채팅 기록은 답변 원문과 보존본을 문항별로 대조했다. [전체 보존 기록](../qa-history/README.md)."]
    save(folder/"comparison.json",summary);write_report(folder/"README.md",lines)
    print(json.dumps({k:v["new500"] for k,v in summary.items()},ensure_ascii=False))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("final");main(p.parse_args().final)

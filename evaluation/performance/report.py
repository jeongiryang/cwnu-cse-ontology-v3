"""Publish paired first-attempt and concurrent measurements using only completed runs."""
from collections import defaultdict
import subprocess
from statistics import median

from evaluation.common_retest.review import bank, rubric
from evaluation.student_field.report import pctl, write_report
from evaluation.student_field.teacher import ROOT,read,save
from .adjudicate import OUT, rows

FIELD = ROOT/"reports/student-field"
STAGES = {"intent_ms":"의도 파악", "cypher_ms":"Cypher 생성", "answer_ms":"답변 생성·검증", "db_ms":"근거 조회"}
SLOW = read(ROOT/"evaluation/performance/panel.json")["slow_at_completion_ms"]


def seconds(ms):
    return "—" if ms is None else f"{ms/1000:.3f}"


def summary(records, grades, *, panel=False):
    samples = [r for r in records if r.get("outcome")=="done" and r.get("wire_matches_ui")]
    result = {"n":len(records),"complete":len(samples),"correct":sum(grades[r["key"]]["grade"]=="P" for r in records)}
    def pair(nums):
        return {"p50":median(nums),"p95":pctl(nums,.95),"max":max(nums)} if nums else {}
    result["first_ms"] = pair([r["first_text_ms"] for r in samples])
    result["done_ms"] = pair([r["total_client_ms"] for r in samples])
    result["at_least_5s"] = sum(r["total_client_ms"]>=SLOW for r in samples)
    result["generated"] = sum("parameterized" in r["terminal"]["trace"]["routes"] for r in samples)
    if panel:
        queues = [r["terminal"]["timings"]["model_queue_ms"] for r in samples]
        result["queue_ms"] = pair(queues)
        result["waited"] = sum(x>0 for x in queues)
        result["positive_wait_ms"] = pair([x for x in queues if x>0])
    return result


def attempts(base, new):
    grades = {tag:read(folder/(tag+"-judgments.json")) for tag,folder in [(base,FIELD),(new,FIELD)]}
    logged = {tag:rows(FIELD/(tag+".jsonl")) for tag in grades}
    if len(logged[base])!=630 or [r["id"] for r in logged[base]]!=[r["id"] for r in logged[new]]:
        raise ValueError("Different or incomplete full banks")
    return grades, logged


def table_pair(s, field):
    return " / ".join(seconds(s[field][p]) for p in ("p50","p95"))


def per_stage(row):
    timings = (row.get("terminal") or {}).get("timings",{})
    return " / ".join(seconds(timings.get(k)) for k in ("intent_ms","cypher_ms","answer_ms"))


def cause(row):
    timings = (row.get("terminal") or {}).get("timings",{})
    if not timings:return "스트림 미완료"
    key = max(STAGES,key=lambda k:timings.get(k,0))
    return STAGES[key]


def main():
    base, new = "perf-base-630","perf-final-630"
    grades, logged = attempts(base,new)
    info = {tag:summary(logged[tag],grades[tag]) for tag in (base,new)}
    cases = bank("630")
    auth = read(OUT/"student-provenance.json")
    revisions = [read(FIELD/(t+"-run.json"))["product"] for t in (base,new)]
    frozen = {}
    for path in ["data/curriculum.json.gz","sources/curriculum-2026.pdf","data/interview-policies.json",
                 "lab/distilled/artifact/training.json","evaluation/benchmark630/cases.json","evaluation/benchmark630/sheets"]:
        objects = [subprocess.check_output(["git","rev-parse",rev+":"+path],cwd=ROOT,text=True).strip() for rev in revisions]
        if objects[0]!=objects[1]:
            raise ValueError("Changed assessment dependency: "+path)
        frozen[path]=objects[0]
    report = ["# 고정본과 개선본의 정확도와 스트리밍 속도","",
              f"고정본 `{read(FIELD/(base+'-run.json'))['product'][:12]}` · 개선본 `{read(FIELD/(new+'-run.json'))['product'][:12]}`. 두 버전 모두 동일한 27B 가중치와 증류 판별기, PDF 19쪽 그래프 및 인터뷰 자료를 사용했다. 성적표 25종을 포함해 기존 630문항을 같은 순서로 브라우저에서 각각 한 번씩 제출했다. 정확도는 원자료의 답과 의미가 일치한 완전정답 비율이다. 기존 문항을 이용한 회귀 평가다.","",
              "| 630문항 직렬 | 완전정답 | 첫 글자 P50 / P95 (초) | 완료 P50 / P95 (초) | 완료 5초 이상 | 27B 생성 사용 |",
              "|---|---:|---:|---:|---:|---:|"]
    for label,tag in [("고정본",base),("개선본",new)]:
        s=info[tag]
        report.append(f"| {label} | {s['correct']}/{s['n']} | {table_pair(s,'first_ms')} | {table_pair(s,'done_ms')} | {s['at_least_5s']} | {s['generated']} |")
    first_pass = summary(rows(FIELD/"perf-new-630.jsonl"),read(FIELD/"perf-new-630-judgments.json"))
    report += ["","모델을 메모리에 올려 둔 상태에서 같은 PC로 버전을 순차 측정했다. 공유 연구실 서버의 다른 작업과 모델 프롬프트 캐시 상태에 따라 개별 지연은 달라질 수 있다.","",f"첫 개선본은 {first_pass['correct']}/630, 완료 5초 이상 {first_pass['at_least_5s']}건이었다. 이 판본의 630문항과 동시접속 시험을 모두 마친 뒤, 두 문항이 전공능력 정의를 구어체로 요청한 것을 확인했다. 정의 표의 조회 표현을 확장하고 최종본을 다시 고정해 측정했다. [첫 개선본 문항별 기록](../student-field/perf-new-630-items.md) · [첫 개선본 동시접속 기록](new-load.jsonl)","","## 지연 구간","",
               "단일전공 학점, 균형교양 영역별 조건, 0학점 전공필수, 입학 연도별 경과규정 등은 PDF의 행·열에서 답이 결정된다. 기존 조회기가 구어체·짧은 연도 범위·수강 대상 표현을 해석하지 못하면 의도 분류, 필요시 Cypher 생성, 한국어 생성을 순차 실행했다. 개선본은 원래 조회기가 처리하지 못한 경우에 해당 연도·유형과 열을 식별해 그래프에서 원문 행을 확인한다. 개인 성적표 없이 확정을 요구하는 경우에는 필요한 정보를 안내한다.","",
               "의도·Cypher·답변 단계에는 내부에서 기다린 시간도 포함한다. 고정본 직접 조회 경로는 분류 시간을 근거 조회에 함께 기록했고, 개선본은 분류와 근거 조회를 나누었다. 두 버전의 사용자 체감 비교는 브라우저 실측으로 계산했다.","",
               "[문항별 전후 시간·실제 답변·근거](slow-and-errors.md) · [고정본 전체 응답](../student-field/perf-base-630.jsonl) · [개선본 전체 응답](../student-field/perf-final-630.jsonl)","",
               "## 동시접속","",
               "이전 기록에서 27B 생성 8문항과 직접 조회 8문항을 선정했다. 같은 16문항을 동시 1·4·8명으로 각 2회씩 실행했다. 동시접속 수마다 버전별 32회다. 브라우저 세션을 미리 연 뒤 같은 시각에 제출했다. 응답 시간은 제출부터 화면의 첫 본문 글자와 스트림 종료까지다. P95는 오름차순 95% 위치의 관측값이다.","",
               "연구실 서버에는 RTX A6000 4장이 있고, 대상 27B 실행기의 동시 추론 슬롯은 1개였다. 두 버전 모두 같은 슬롯 제한을 적용해 각 모델 호출이 자리를 얻을 때까지 실제 기다린 시간을 기록했다. 한 질문이 여러 번 기다리면 합산한다. 직접 조회는 이 슬롯을 사용하지 않아 대기 0초다. 네트워크·브라우저 지연과 다른 서비스의 트래픽은 이 대기 지표에 포함되지 않는다. 원래 고정 배포의 직렬 630문항은 계측용 슬롯을 덧붙이기 전의 일반 UI에서 실행했다.","",
               "모델 대기는 슬롯을 요청·획득한 시각의 차이로 측정했다. Ollama의 기본 load_duration에는 실행기 준비 구간이 포함된다. [Ollama의 시간 계측 구현](https://github.com/ollama/ollama/blob/v0.34.0/server/routes.go#L2648-L2652)","",
               "| 동시접속 | 버전 | 완전정답 | 대기 발생 | 대기 P50 / P95 (초) | 첫 글자 P50 / P95 (초) | 완료 P50 / P95 (초) |",
               "|---:|---|---:|---:|---:|---:|---:|"]
    prior_slow = [r for r in logged[base] if (r.get("total_client_ms") or 0)>=SLOW]
    prior_stages = {k:sum(r["terminal"]["timings"].get(k,0) for r in prior_slow) for k in STAGES}
    panel_data={}
    for label,tag in [("고정본","base-load"),("개선본","final-load")]:
        rr=rows(OUT/(tag+".jsonl"));gg=read(OUT/(tag+"-judgments.json"))
        panel_data[tag]={}
        for load in (1,4,8):
            subset=[r for r in rr if int(r["key"].split("/")[1])==load]
            data=summary(subset,gg,panel=True)
            groups=defaultdict(list)
            ids=read(OUT/(tag+"-run.json"))["panel"]["cases"]
            for r in subset:
                rep=r["key"].split("/")[0]
                groups[rep,ids.index(r["id"])//load].append(r["submit_epoch_ms"])
            data["max_submit_skew_ms"]=max(max(x)-min(x) for x in groups.values())
            panel_data[tag][load]=data
    for load in (1,4,8):
        for label,tag in [("고정본","base-load"),("개선본","final-load")]:
            s=panel_data[tag][load]
            report.append(f"| {load} | {label} | {s['correct']}/{s['n']} | {s['waited']}/{s['n']} | {table_pair(s,'queue_ms')} | {table_pair(s,'first_ms')} | {table_pair(s,'done_ms')} |")
    worst_skew=max(v["max_submit_skew_ms"] for by_load in panel_data.values() for v in by_load.values())
    report += ["",f"같은 묶음에서 브라우저 간 실제 제출 시각 차이는 최대 {worst_skew:.1f}ms였다. 이 패널은 느린 경로를 집중해서 측정했으며 운영 트래픽의 분포는 확인되지 않았다. [실행 환경](environment.json) · [고정본 동시접속 원기록](base-load.jsonl) · [개선본 동시접속 원기록](final-load.jsonl)","","## 모델 생성 요청이 몰리는 경우","",
               "첫 개선본에서 여전히 27B를 호출한 8문항을 모두 함께 제출하는 별도 시험을 2회 했다. 8명이 동시에 들어오는 조건이며 버전별 16회다.","",
               "| 버전 | 완전정답 | 대기 발생 | 대기 P50 / P95 (초) | 첫 글자 P50 / P95 (초) | 완료 P50 / P95 (초) |",
               "|---|---:|---:|---:|---:|---:|"]
    stress = {}
    for label, tag in [("고정본","base-generation"),("개선본","final-generation")]:
        s = summary(rows(OUT/(tag+".jsonl")),read(OUT/(tag+"-judgments.json")),panel=True)
        stress[tag] = s
        report.append(f"| {label} | {s['correct']}/{s['n']} | {s['waited']}/{s['n']} | {table_pair(s,'queue_ms')} | {table_pair(s,'first_ms')} | {table_pair(s,'done_ms')} |")
    report += ["","[고정본 생성 부하 원기록](base-generation.jsonl) · [개선본 생성 부하 원기록](final-generation.jsonl)","","## 실제 학생 질문","",auth["conclusion"],""]
    pairs=sorted(zip(logged[base],logged[new]),key=lambda pair:-(pair[0].get("total_client_ms") or 0))
    slow=[]
    for old,updated in pairs:
        ident=old["id"]
        if max(old.get("total_client_ms") or 0,updated.get("total_client_ms") or 0)>=SLOW or any(grades[t][ident]["grade"]!="P" for t in (base,new)):
            slow.append((old,updated))
    stage_totals = ", ".join(f"{label} {seconds(prior_stages[key])}초" for key,label in STAGES.items())
    lines=["# 완료 5초 이상 또는 오답인 문항","",
           f"고정본에서 완료 5초 이상은 {len(prior_slow)}문항이었다. 이 문항들의 단계별 누적 시간은 {stage_totals}였다.","",
           "각 문항의 고정본과 개선본 첫 응답을 짝지었다. 단계 순서는 의도 파악 / Cypher 생성 / 답변 생성·검증이며 단위는 초다. 조회한 PDF 쪽은 실제 답변의 출처 표기로 확인할 수 있다.","",
           "| 문항 | 질문 | 고정본 완료 | 개선본 완료 | 고정본 단계별 | 개선본 단계별 | 고정본 최장 단계 |",
           "|---|---|---:|---:|---|---|---|"]
    for old,updated in slow:
        lines.append(f"| {old['id']} | {old['question']} | {seconds(old.get('total_client_ms'))} | {seconds(updated.get('total_client_ms'))} | {per_stage(old)} | {per_stage(updated)} | {cause(old)} |")
    lines+=["","## 처음 받은 답변",""]
    for old,updated in slow:
        ident=old["id"]
        lines += [f"### {ident} · {old['question']}","",f"원자료 채점 기준 · {rubric(cases[ident],'630')}",""]
        for label,t,r in [("고정본",base,old),("개선본",new,updated)]:
            g=grades[t][ident]
            lines += [f"**{label}** · {g['grade']} · 첫 글자 {seconds(r.get('first_text_ms'))}초 · 완료 {seconds(r.get('total_client_ms'))}초","",r.get("text") or "(본문 미수신)",""]
            if g["grade"]!="P":
                lines += [f"판정 단계 · {g['stage']}. {g['reason']}",""]
    lines += ["## 최종본에서 동시접속으로 5초 이상 걸린 요청","",
              "대기는 한 요청의 모든 27B 호출에서 기다린 시간의 합이다. 마지막 열은 대기와 중복 계산하지 않도록 각 생성 단계에서 해당 슬롯 대기를 뺀 뒤, 가장 오래 걸린 구간을 고른 결과다.","",
              "| 패널 | 회차 / 동시접속 | 문항 | 질문 | 모델 대기(초) | 첫 글자(초) | 완료(초) | 가장 긴 구간 |",
              "|---|---|---|---|---:|---:|---:|---|"]
    for label,tag in [("혼합","final-load"),("생성 부하","final-generation")]:
        for r in sorted(rows(OUT/(tag+".jsonl")),key=lambda r:-(r.get("total_client_ms") or 0)):
            if (r.get("total_client_ms") or 0)<SLOW or r.get("outcome")!="done":
                continue
            timings = r["terminal"]["timings"]
            costs = {k:timings.get(k,0) for k in STAGES}
            for slot in r["terminal"]["trace"]["model_slots"]:
                key = slot["role"]+"_ms"
                costs[key]=max(0,costs[key]-slot["wait_ms"])
            spans = {STAGES[k]:v for k,v in costs.items()}
            spans["27B 슬롯 대기"]=timings["model_queue_ms"]
            why = max(spans,key=spans.get)
            rep, load, ident = r["key"].split("/")
            lines.append(f"| {label} | {rep} / {load} | {ident} | {r['question']} | {seconds(timings['model_queue_ms'])} | {seconds(r['first_text_ms'])} | {seconds(r['total_client_ms'])} | {why} |")
    bad_panel=[]
    for tag in [*panel_data,*stress,"new-load"]:
        gg=read(OUT/(tag+"-judgments.json"))
        for row in rows(OUT/(tag+".jsonl")):
            g=gg[row['key']]
            if g["grade"]!="P":
                bad_panel.append((tag,row,g))
    if bad_panel:
        lines.extend(["## 동시접속에서 남은 오답",""])
        for tag,r,g in bad_panel:
            lines.extend([f"**{tag} {r['key']}** · {r.get('question')}","",str(r.get('text','')),"",f"원자료 정답 · {rubric(cases[r['id']],'630')}","",f"{g['stage']} · {g['reason']}",""])
    save(OUT/"summary.json",dict(serial=info,first_improvement=first_pass,concurrent=panel_data,generation_stress=stress,paired_slow=len(slow),student=auth,frozen_git_objects=frozen))
    write_report(OUT/"slow-and-errors.md",lines)
    write_report(OUT/"README.md",report)


if __name__=="__main__":
    main()

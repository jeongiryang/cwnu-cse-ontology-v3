"""Readable audit of measured UI attempts, with immutable raw answers and per-item causes."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from math import ceil
import argparse
import json

from .assess import loadrun
from .teacher import read,save,HERE,OUT


def write_report(path,lines):
    body="\n".join(line.rstrip() for line in "\n".join(lines).splitlines()).rstrip()
    path.write_text(body+"\n",encoding="utf8",newline="\n")


def pctl(xs,p):
    return sorted(xs)[max(0,ceil(len(xs)*p)-1)] if xs else None


def seconds(value):
    return "—" if value is None else f"{value/1000:.3f}초"


def latency(rows):
    def vals(key):
        return [x[key] for x in rows if x.get(key) is not None and x.get('outcome')=='done']
    f,t=vals("first_text_ms"),vals("total_client_ms")
    return dict(observed=len(f),first_median=median(f) if f else None,first_p95=pctl(f,.95),
                done_median=median(t) if t else None,done_p95=pctl(t,.95))


def explain_time(row):
    tim=(row.get("terminal") or {}).get("timings",{})
    total=row.get("total_client_ms")
    if not tim:
        return "서버 단계별 시간 기록이 없어 병목을 특정할 수 없음."
    intent=max(0,tim.get("intent_ms",0)-tim.get("student_ms",0))
    stages={"의도 분류":intent,"증류 질의 모델":tim.get("student_ms",0),"Cypher 생성":tim.get("cypher_ms",0),
            "근거 조회 및 구조화":max(0,tim.get("db_ms",0)-(tim.get("student_ms",0) if not tim.get("intent_ms") else 0)),
            "답변 생성·검증":tim.get("answer_ms",0),"브라우저·전송 등 서버 외 잔여":max(0,(total or 0)-tim.get("total_ms",0))}
    label,value=max(stages.items(),key=lambda p:p[1])
    return f"측정 구간 중 {label} {seconds(value)}가 가장 길었음. 서버 단계 합계 {seconds(tim.get('total_ms'))}."


def render(tag,bank,title):
    items,rows=loadrun(tag,bank)
    js=read(OUT/(tag+"-judgments.json"))
    diag={};groups=defaultdict(Counter);stats=latency(list(rows.values()))
    source=read(OUT/(tag+"-run.json"))
    for q in items:
        ident=q['id'];r=rows[ident];j=js[ident];f=r.get("first_text_ms");t=r.get("total_client_ms")
        why=[]
        if f is not None and (f>=5000 or f>=stats['first_p95']):why.append('첫 글자')
        if t is not None and (t>=10000 or t>=stats['done_p95']):why.append('완료')
        if why or j['grade']!='P':diag[ident]=dict(slow=why,grade=j['grade'])
        groups[q['group']][j['grade']]+=1
    grades=Counter(j['grade'] for j in js.values())
    sheets=[r['audit'] for r in rows.values() if r.get('audit')]
    summary=dict(tag=tag,bank=bank,n=len(items),product=source['product'],grades=dict(grades),latency=stats,
        file_uploads=len(sheets),file_engine_exact=sum(not s['differences'] for s in sheets),
        file_median_ms=median([s['ms'] for s in sheets if s.get('ms') is not None]) if any(s.get('ms') is not None for s in sheets) else None,
        file_chat_exact=sum(js[r['id']]['grade']=='P' for r in rows.values() if r.get('audit')),
        slow_count=sum(bool(v['slow']) for v in diag.values()),group_scores=dict(groups))
    save(OUT/(tag+"-summary.json"),summary)
    labels={"P":"정답","S":"부분정답","F":"오답","E":"기술 오류"}
    lines=[f"# {title}","","화면에 표시된 첫 시도만 채점했습니다. 뜻이 같은 한국어 표현은 같은 답으로 인정했습니다. 학생이 명시적으로 요구한 결론·수치·조건을 모두 제공하면 정답입니다.","",
           f"정답 {grades['P']}/{len(items)} · 부분정답 {grades['S']} · 오답 {grades['F']} · 기술 오류 {grades['E']}.",
           f"첫 글자 중앙값 {seconds(stats['first_median'])}, p95 {seconds(stats['first_p95'])}. 완료 중앙값 {seconds(stats['done_median'])}, p95 {seconds(stats['done_p95'])}.",
           "","| 문항 유형 | 정답 | 부분 | 오답 | 기술 오류 |","|---|---:|---:|---:|---:|"]
    for group,c in sorted(groups.items()):lines.append(f"| {group} | {c['P']} | {c['S']} | {c['F']} | {c['E']} |")
    if sheets:
        unique=len({s["fixture"] for s in sheets if s.get("fixture")})
        lines+=["",f"서로 다른 가상 엑셀 {unique}개를 총 {len(sheets)}회 업로드했습니다. 독립 정답표와 판정 항목이 일치한 횟수는 {summary['file_engine_exact']}회, 이어진 채팅까지 완전정답은 {summary['file_chat_exact']}회입니다. 파일 판정 중앙값은 {seconds(summary['file_median_ms'])}이며 채팅 시간과 별도 측정했습니다."]
    lines+=["","## 오답·부분정답·지연 문항","","첫 글자 5초 이상, 완료 10초 이상 또는 각각 이번 묶음의 상위 5%에 해당하는 문항을 표시했습니다. 상대적으로 느린 문항은 절대 지연 기준 아래일 수 있습니다.",""]
    for q in items:
        ident=q['id']
        if ident not in diag:continue
        r=rows[ident];j=js[ident]
        l=[f"### {ident} · {labels[j['grade']]}"+(" · "+"·".join(diag[ident]['slow'])+" 지연" if diag[ident]['slow'] else ""),
           "",f"**질문**　{q['question']}",""]
        if q.get('primer'):l+=["**직전 질문**　"+q["primer"],""]
        l+=["**실제 답변**　"+(r.get("text") or r.get("error") or "(본문 없음)").strip(),"",
            "**정답 근거**　"+q["gold"]+"　"+("PDF "+", ".join(map(str,q['pages']))+"쪽. " if q['pages'] else "")+(q.get('source') or ""),"",
            "**판정**　"+j['stage']+" · "+j['reason'],"",
            f"**시간**　첫 글자 {seconds(r.get('first_text_ms'))}, 완료 {seconds(r.get('total_client_ms'))}."
            +(" "+explain_time(r) if diag[ident]['slow'] else ""),""]
        if q.get("fixture"):l+=["**엑셀**　"+q["fixture"]+".xlsx · 업로드 판정 "+seconds(r.get("audit",{}).get("ms")),""]
        lines.extend(l)
    if not diag:lines+=["해당 문항 없음.",""]
    write_report(OUT/(tag+"-items.md"),lines)
    return summary


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("tag");p.add_argument("bank");p.add_argument("title");a=p.parse_args()
    print(json.dumps(render(a.tag,a.bank,a.title),ensure_ascii=False))

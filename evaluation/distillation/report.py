"""Reproduce post-freeze accuracy, wall time and per-question diagnoses."""
from collections import Counter
from functools import lru_cache
import gzip
import json
import re
from statistics import median, quantiles

from .assess import BANK, EXPECTED, GRADES, OUT, ROOT, RUNS, bank_for, body, gold, initial, pages, records
from .collect import read

def save(name,lines):
    (OUT/name).write_text("\n".join(lines).strip()+"\n",encoding="utf8",newline="\n")
def quoted(t):
    return "\n".join(("> "+line).rstrip() for line in (t or "본문 없음").splitlines())
def timing(values):
    if not values:return "—"
    sec=[v/1000 for v in values];p=quantiles(sec,n=100,method="inclusive")[94] if len(sec)>1 else sec[0]
    return f"{median(sec):.3f} / {p:.3f}"
def timecol(rs,k):
    return timing([r[k] for r in rs if r["outcome"]=="done" and r.get(k) is not None])
def pct(n,t):return f"{n}/{t} ({n/t:.1%})"
def trace(r):return (r.get("terminal") or {}).get("trace",{})
@lru_cache(maxsize=1)
def source_names():
    return {node["id"]:node["properties"].get("name","") for node in json.load(gzip.open(ROOT/"data/curriculum.json.gz"))["nodes"]}
def stage(q,r,j):
    t=trace(r);routes=t.get("routes",[]);fields=t.get("fields",[]);vals=t.get("validation",[])
    asked=pages(q);seen=sorted({f["page"] for f in t.get("evidence",[])})
    if r["outcome"]!="done":
        err=r.get("terminal") or {}
        return ((err.get("stage") or "브라우저")+" 실행",str(err.get("type") or r.get("error") or r["outcome"]).splitlines()[0][:150])
    if j["grade"]=="H":return ("사람 검토","원자료·질문 해석의 경계는 문항별 판독에 기재했다.")
    if q.get("fixture"):
        if not r.get("audit") or r["audit"].get("differences"):return ("성적표 판정","파일 판정 반환값이나 기준 대조에서 차이가 있다.")
        if "audit" not in routes:return ("성적표 질문 연결","엑셀 판정값은 기준과 일치했지만 후속 질문이 판정표 응답 경로를 선택하지 않았다.")
        return ("성적표 판정값 선택·표현","파일 판정값은 기준과 일치했다. 응답에 선택한 필드는 "+", ".join(fields)+"이다.")
    if "service" in routes:return ("서비스 범위 응답","서비스 기능 안내 경로에서 응답했다.")
    if "typed_projection" in vals and "audit" not in routes:
        names=[source_names().get(e["id"],"") for e in t.get("evidence",[])[:5]]
        return ("표·규정 선택과 응답","조회한 행 "+", ".join(n for n in names if n)+". 선택한 열·연산 "+", ".join(f.split("#")[-1] for f in fields)+".")
    if "quantity" in vals or "source_page" in vals:
        return ("출력 검증","근거 "+("수치" if "quantity" in vals else "쪽수")+" 검사에서 문장을 교체했다. 교체 전 내용은 기록되지 않아 그 이전 원인은 확정할 수 없다.")
    if q["group"] in ("서비스","보안·범위") and not asked:return ("서비스 범위 인식·응답","앱 기능에 관한 질문이지만 학사 자료 조회 후 응답했다.")
    if q["group"]=="조교":
        return ("인터뷰 근거·응답","전달된 모범답안 "+str(t.get("teacher_demonstration","없음"))+". 인터뷰 원답을 기준으로 실제 본문의 차이를 판독했다.")
    if asked and not set(asked).intersection(seen):
        if t.get("query_error"):return ("Cypher 생성·근거 조회","생성한 질의를 사용하지 못해 기본 조회로 돌아갔다. 필요한 근거 쪽이 후속 입력에 없었다. "+t["query_error"][:140])
        return ("조회 범위·근거 선택","필요한 근거 쪽 "+", ".join(map(str,asked))+"가 생성기 입력에 없었다.")
    ids=set(q.get("source_ids",[]));selected={x["id"] for x in t.get("evidence",[])}
    if ids and not ids.issubset(selected):return ("근거 행 선택","질문의 대상 행 중 생성기에 전달되지 않은 행이 있다.")
    return ("근거 선택·생성","관련 쪽이 전달됐지만 필요한 셀 선택과 답변 생성 중 어느 단계에서 처음 어긋났는지는 이 로그로 분리할 수 없다.")
def source(q):
    txt=q.get("source",q["group"])
    if pages(q):txt+=" · PDF 발췌 "+", ".join(map(str,pages(q)))+"쪽"
    if q.get("fixture"):txt+=" · 가상 성적표 "+q["fixture"]
    return txt

def teacher_review():
    review=read(OUT/"teacher-review.json");spec=read(ROOT/"lab/distilled/artifact/training.json")
    answers={x["id"]:x for x in map(json.loads,(OUT/"teacher.jsonl").read_text(encoding="utf8").splitlines())}
    accepted={x["id"]:x for x in read(OUT/"verified.json")}
    lines=["# 팀원 챗봇 답변 채택 판독","","106개 질문의 원답과 판독이다. 학습 84개와 모델 선택 14개는 원문 전체를 보존했다. 설명 길이, 말투, 목록 형식 때문에 제외한 답은 없다."]
    for q in read(OUT/"requests.json"):
        k=q["id"];rev=review[k];purpose="학습" if k in spec["train"] else "모델 선택" if k in spec["dev"] else "제외"
        refs=accepted[k]["source_ids"] if k in accepted else q.get("source_ids",q.get("sources",[]))
        loc=[]
        for ident in refs:
            page=re.search(r":page:(\d+)",ident)
            if page:loc.append(f"PDF {int(page[1])}쪽")
            elif ident in source_names():loc.append(source_names()[ident])
            else:loc.append(ident)
        lines+=["",f"### {k} · {purpose}","",q['question'],"",quoted(answers[k]['text']),"",
                "원자료 대조 — "+str(q['reference'])+". "+" / ".join(dict.fromkeys(loc)),"","판독 — "+rev["reason"].split(" / ")[0]]
    save("teacher-review.md",lines)

def main():
    teacher_review()
    rs={n:records(OUT/(n+".jsonl")) for n in RUNS}
    js={n:initial(n,rs[n]) for n in RUNS}
    for name,rows in rs.items():
        kind=name.split('-')[1];bank=bank_for(kind)
        keys=list(bank)[:27] if name=="teacher-holdout" else list(bank)
        assert set(keys)==set(rows), (name,len(rows))
        if any(j is None for j in js[name].values()):raise ValueError(f"Unadjudicated {name}")
        if name.startswith("student"):
            for k,j in js[name].items():
                if j["grade"]!="P":
                    j["stage"],j["observation"]=stage(bank[k],rows[k],j)
    (OUT/"judgments.json").write_text(json.dumps(js,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    title={"base":"기존 27B","student":"증류 적용","rules":"같은 코드, 증류 끔","teacher":"팀원 웹"}
    lines=["# 교육과정 챗봇 증류 실측","","정답률 분모에 모든 최초 시도를 포함했다. 첫 본문과 완료 시간은 정상 응답의 브라우저 시간 중앙값 / p95(초)다. 부분 정답은 질문에서 요구한 사실의 누락·상충을 뜻한다. 말투나 답변 길이로 감점하지 않았다.","","| 세트 | 구성 | 완전정답 | 부분 | 오답 | 검토 | 실행 오류 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    def entry(tag,what,rows,grades):
        c=Counter(g["grade"] for g in grades)
        return f"| {tag} | {what} | {pct(c['P'],len(rows))} | {c['S']} | {c['F']} | {c['H']} | {c['E']} | {timecol(rows,'first_text_ms')} | {timecol(rows,'total_client_ms')} |"
    def one(tag,name,ks=None):
        keys=rs[name] if ks is None else ks
        return entry(tag,title[name.split('-')[0]],[rs[name][k] for k in keys],[js[name][k] for k in keys])
    for name in RUNS[:-1]:
        dataset=name.split('-')[1]
        lines.append(one({"630":"기존 630","holdout":"신규 사전 고정 40","blind":"제품 고정 후 신규 24"}[dataset],name))
    for m in ('base','student'):
        both=[(rs[m+'-'+s][k],j) for s in ('holdout','blind') for k,j in js[m+'-'+s].items()]
        lines.append(entry("신규 전체 64",title[m],[r for r,_ in both],[j for _,j in both]))
    lines+=["","## 양쪽에서 정상 완료한 같은 문항","","실행 오류가 한쪽에만 있으면 다음 표의 분모가 전체 문항보다 작다.","","| 세트 | 구성 | 완전정답 | 부분 | 오답 | 검토 | 실행 오류 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for s in BANK:
        ids=[k for k in rs["base-"+s] if all(rs[m+"-"+s][k]["outcome"]=="done" for m in ("base","student"))]
        if ids:
            for m in ("base","student"):lines.append(one(s,m+"-"+s,ids))
    lines+=["","## 팀원 챗봇과 동일 질문","","성적표·서비스 범위 질문을 제외한 신규 27문항이다. 세 구성 모두 제출부터 실제 답변 표시까지를 측정했다. 팀원 웹은 공개 인터넷을 경유하고 로컬 화면의 두 구성은 연구실 모델에 연결된다. 세 구성 모두 우리 챗봇의 목표인 PDF 전체 범위로 채점했다. 팀원 서비스가 단일전공 안내 범위를 이유로 PDF에 있는 값을 제공하지 않은 경우도 이 기준의 미응답에 포함된다.","","| 세트 | 구성 | 완전정답 | 부분 | 오답 | 검토 | 실행 오류 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for n in ('base-holdout','student-holdout','teacher-holdout'):lines.append(one("공통 27",n,list(rs['teacher-holdout'])))
    keys=[k for k in rs['teacher-holdout'] if all(rs[n][k]['outcome']=='done' for n in ('base-holdout','student-holdout','teacher-holdout'))]
    if keys:
        lines+=["",f"세 구성에서 모두 답변이 표시된 동일 {len(keys)}문항의 실제 답변 분량이다. PDF 쪽수 표지와 마크다운 굵은 글씨 기호만 빼고 공백을 포함해 글자 수를 셌다. 길이는 점수에 반영하지 않는다.","","| 구성 | 답변 글자 수 중앙값 |","|---|---:|"]
        for n in ('base-holdout','student-holdout','teacher-holdout'):
            lines.append(f"| {title[n.split('-')[0]]} | {median(len(body(rs[n][k]['text'])) for k in keys):g} |")
    lines+=["","## 기존 문항 유형별 결과","","| 유형 | 기존 27B | 증류 적용 |","|---|---:|---:|"]
    b=bank_for("630")
    for group in dict.fromkeys(q['group'] for q in b.values()):
        keys=[k for k,q in b.items() if q['group']==group]
        lines.append("| "+group+" | "+" | ".join(pct(sum(js[m+'-630'][k]["grade"]=='P' for k in keys),len(keys)) for m in ('base','student'))+" |")
    lines+=["","## 같은 문항에서 바뀐 판정","","| 세트 | 둘 다 정답 | 개선 | 정답에서 이탈 | 둘 다 완전정답 미달 |","|---|---:|---:|---:|---:|"]
    for s in BANK:
        pairs=Counter((js['base-'+s][k]['grade']=='P',g['grade']=='P') for k,g in js['student-'+s].items())
        lines.append(f"| {s} | {pairs[1,1]} | {pairs[0,1]} | {pairs[1,0]} | {pairs[0,0]} |")
    lines+=["","## 실제 추론 경로","","| 세트 | 경로 | 건수 | 정답 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|"]
    for s in BANK:
        by={}
        for k,r in rs['student-'+s].items():
            t=trace(r);routes=t.get("routes",[]);d=t.get("teacher_demonstration")
            route=("실행 오류" if r['outcome']!='done' else "검증된 응답 원문" if "verified_teacher" in routes else
                "모범답안 문형 + 그래프" if "distilled" in routes and d else "학점·규정·표 직접 조회" if 'distilled' in routes or 'table' in routes else
                "성적표 판정" if "audit" in routes else "서비스 안내" if 'service' in routes else "27B + 검증 예시" if d else "27B 생성")
            by.setdefault(route,[]).append(k)
        for route,keys in by.items():
            rows=[rs['student-'+s][k] for k in keys]
            lines.append(f"| {s} | {route} | {len(keys)} | {sum(js['student-'+s][k]['grade']=='P' for k in keys)} | {timecol(rows,'first_text_ms')} | {timecol(rows,'total_client_ms')} |")
    all_samples=[r for s in BANK for r in rs['student-'+s].values() if 'student' in trace(r)]
    active=[r for r in all_samples if trace(r)['student'].get('adapter')]
    lines+=["",f"소형 모델을 호출하는 경로 {len(all_samples)}건 중 동결한 어댑터의 응답이 기록된 건은 {len(active)}건이다. 그 응답 시간 중앙값 / p95는 {timing([(r['terminal']['timings']['student_ms']) for r in active if 'student_ms' in r['terminal']['timings']])}초다. 성적표·서비스 직접 응답은 소형 모델을 호출하지 않는다.","","[평가 조건 및 범위](../../evaluation/distillation/README.md) · [모델 및 학습 기록](../../lab/distilled/README.md) · [문항별 남은 원인](remaining.md) · [전후 전체 답변](items.md) · [교사 답변 채택 판독](teacher-review.md)"]
    save("README.md",lines)
    failures=["# 수정 후 완전정답에 미달한 문항","","각 문항의 실제 화면 본문, 기준 답, 원자료, 실패 단계와 로그 관찰을 기록했다. 부분 정답과 사람이 판단할 항목을 오답과 구분했다."]
    breakdown=Counter(j["stage"] for s in BANK for j in js["student-"+s].values() if j["grade"]!="P")
    failures+=["","| 관측한 단계 | 문항 수 |","|---|---:|"]+[f"| {st} | {num} |" for st,num in breakdown.most_common()]
    all_items=["# 전후 전체 문항의 실제 답변"]
    for s in BANK:
        bank=bank_for(s);n='student-'+s
        failed=Counter(v['grade'] for v in js[n].values() if v["grade"]!="P")
        failures+=["",f"## {s} · {sum(failed.values())}문항",""," · ".join(f"{GRADES[g]} {failed[g]}" for g in ("S","F","H","E"))]
        for k,q in bank.items():
            r=rs[n][k];j=js[n][k]
            header=["",f"### {k} · {GRADES[j['grade']]}","",q["question"],"",f"기준 — {source(q)}. {gold(q)}"]
            all_items.extend(header)
            for m in ("base","student","rules","teacher"):
                key=m+'-'+s
                if key in rs and k in rs[key]:
                    all_items+=["",f"{title[m]} · {GRADES[js[key][k]['grade']]}", "",quoted(rs[key][k].get("text"))]
            if j["grade"]=="P":continue
            common=["","증류 적용 후 실제 답변","",quoted(r.get("text")),"",f"판독 — {j['reason']}","",f"단계 — {j['stage']}. {j['observation']}"]
            failures.extend(header+common)
            all_items+=["",f"판독 — {j['reason']} · {j['stage']}"]
    save("remaining.md",failures);save("items.md",all_items)

if __name__=="__main__":main()

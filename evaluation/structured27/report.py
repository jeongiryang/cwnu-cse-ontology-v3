"""Summarize paired first attempts with the frozen answer key and saved adjudications."""
from collections import Counter
from pathlib import Path
from statistics import median, quantiles
import hashlib
import json

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/"reports/structured27"
ARCHIVE=ROOT/"reports/benchmark630"
def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))
def capture(path):
    lines=[json.loads(t) for t in path.read_text(encoding="utf8").splitlines()]
    starts=[v["key"] for v in lines if v.get("event")=="start"]
    rows={v["key"]:v for v in lines if v.get("event")=="result"}
    assert len(starts)==len(set(starts))==len(rows) and set(starts)==set(rows)
    assert all(v.get("wire_matches_ui") for v in rows.values() if v["outcome"]=="done")
    return lines[0],rows
def save(name,parts):
    (OUT/name).write_text("\n".join(parts).strip()+"\n",encoding="utf8")
def stats(rows,field):
    vals=[r[field]/1000 for r in rows if r.get(field) is not None and r["outcome"]=="done"]
    if not vals:return "—"
    p95=quantiles(vals,n=100,method="inclusive")[94] if len(vals)>1 else vals[0]
    return f"{median(vals):.3f} / {p95:.3f}"
def pct(n,t):return f"{n}/{t} ({n/t:.1%})"
def rawtext(t):return "\n".join(("> "+v).rstrip() for v in str(t).splitlines())
def legacy_gold(q):
    g=q["gold"]
    if q['group']=='교수':
        return ' '.join(l.strip() for l in g.splitlines() if any(key in l for key in ("status:","requiredClaims:","forbiddenClaims:")))
    return g
def trace(row):return (row.get("terminal") or {}).get("trace",{})
def evidence_note(q,r):
    t=trace(r); urls=t.get("evidence",[])
    pages=sorted(set(x["page"] for x in urls if x.get("page")))
    fields=t.get("fields") or []
    if fields:
        return "선택 필드 "+", ".join(f.replace("pdf19:curriculum:2026:","") for f in fields)+"."
    route=(t.get("intent") or {}).get("route","미기록")
    return f"의도 {route}, 조회 {len(urls)}개"+(" (발췌 "+", ".join(map(str,pages))+"쪽)." if pages else ".")
def main(independent_only=False):
    sets={"630":ROOT/"evaluation/benchmark630/cases.json","new":ROOT/"evaluation/structured27/independent.json"}
    cases={name:{x['id']:x for x in read(path)} for name,path in sets.items()}
    notes=read(ARCHIVE/"source-discrepancies.json")
    grades=read(OUT/"judgments.json")
    configs={"before-630":"수정 전","after-630":"수정 후","before-new":"수정 전","after-new":"수정 후"}
    if independent_only:
        configs={k:v for k,v in configs.items() if k.endswith("-new")}
    rows={};meta={}
    for name in configs:
        dataset=name.split("-")[1]
        meta[name],rows[name]=capture(OUT/(name+".jsonl"))
        assert set(rows[name])==set(cases[dataset])==set(grades[name])
        assert meta[name]["sha256"]==hashlib.sha256(sets[dataset].read_bytes()).hexdigest()
        assert set(meta[name]["models"].values())=={"qwen3.8:27b-q4_K_M"}
    sums=["# 27B 단독 수정 전후 비교","","각 문항의 최초 화면 응답을 채점했다. 시간은 질문 제출부터 첫 본문·완료까지 브라우저에서 잰 중앙값 / p95(초)다. 부분 정답과 사람 검토는 완전정답 분자에서 제외한다.","","| 문항 | 구성 | 완전정답 | 부분 | 오답 | 검토 | 오류 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    groups=["# 유형별 정확도와 지연","","| 문항 | 유형 | 구성 | 완전정답 | 첫 본문 중앙값 / p95 (초) | 완료 중앙값 / p95 (초) |","|---|---|---|---:|---:|---:|"]
    issues=["# 수정 후 문항별 오답 및 검토","","부분 정답·오답·사람 검토·실행 오류를 포함한다. 실제 본문은 사용자가 본 그대로다. 선택 필드나 근거 ID까지 확인되는 경우를 제외하면, 단계는 단정할 수 있는 범위까지만 기록했다."]
    names={"P":"정답","S":"부분","F":"오답","H":"검토","E":"실행 오류"}
    breakdown=Counter()
    audit=[]; paired=[]
    for key,title in configs.items():
        s=key.split("-")[1];data=rows[key];labels=grades[key];c=Counter(g["grade"] for g in labels.values());total=len(data);name="기존 630" if s=="630" else "신규 36"
        assert set(c)<=set(names)
        sums.append(f"| {name} | {title} | {pct(c['P'],total)} | {c['S']} | {c['F']} | {c['H']} | {c['E']} | {stats(data.values(),'first_text_ms')} | {stats(data.values(),'total_client_ms')} |")
        for group in dict.fromkeys(q["group"] for q in cases[s].values()):
            ks=[k for k,q in cases[s].items() if q["group"]==group]
            groups.append(f"| {name} | {group} | {title} | {pct(sum(labels[k]['grade']=='P' for k in ks),len(ks))} | {stats([data[k] for k in ks],'first_text_ms')} | {stats([data[k] for k in ks],'total_client_ms')} |")
        audits=[v['audit'] for v in data.values() if 'audit' in v]
        if audits:
            audit.append(f"| {name} | {title} | {sum(not a['differences'] for a in audits)}/{len(audits)} | {median(a['ms'] for a in audits if a.get('ms') is not None)/1000:.3f} |")
        if not key.startswith('after'):continue
        items=[]
        for k,q in cases[s].items():
            r=data[k];g=labels[k];prior=rows['before-'+s][k];old=grades['before-'+s][k]
            source=notes.get(q.get('family'),{}).get('source') or legacy_gold(q)
            pages=[16] if q.get('family') in ("D50","D51","D52") else q['pages']
            cite="PDF "+", ".join(map(str,pages))+"쪽" if pages else "서비스 범위·접근 권한"
            if q["group"] in ("교수","조교"):cite=q.get("source",q["group"])+" / "+cite
            if q.get("fixture"):cite+=" / "+q["fixture"]+" 가상 성적표"
            detail=["",f"### {k} · {q['group']}","",q["question"],"",f"기준 ({cite}) — {source}","",f"수정 전 · {names[old['grade']]}","",rawtext(prior.get("text") or prior['outcome']),"",f"수정 후 · {names[g['grade']]}","",rawtext(r.get("text") or r['outcome'])]
            items.extend(detail)
            if g["grade"]!='P':
                assert g.get("stage") and g.get("reason"),k
                breakdown[(s,g['stage'])]+=1
                why=["",f"판독 단계 — {g['stage']}. {g['reason']}", "",evidence_note(q,r)]
                items.extend(why);issues.extend(detail+why)
        save(f"items-{s}.md",["# "+name+" 전체 질문과 답변",*items])
        before=grades["before-"+s]
        both=Counter((before[k]["grade"]=="P",labels[k]["grade"]=="P") for k in data)
        paired.extend(["",f"{name} 중 전후 모두 정답 {both[True,True]}개, 개선 {both[False,True]}개, 정답에서 이탈 {both[True,False]}개, 전후 모두 완전정답에 미달 {both[False,False]}개."])
    if independent_only:
        save("independent.md",sums+paired+["","[36문항 원답·실제 응답과 판독](items-new.md)"])
        return
    groups+=paired+["","## 수정 후 처리 경로","","| 세트 | 경로 | 문항 수 | 첫 본문 중앙값 / p95 (초) | 완료 중앙값 / p95 (초) |","|---|---|---:|---:|---:|"]
    for s in sets:
        rs=rows["after-"+s]
        for route in ("audit","table","생성"):
            relevant=[v for v in rs.values() if next((k for k in trace(v).get("routes",[]) if k in ("audit","table")),"생성")==route]
            groups.append(f"| {s} | {route} | {len(relevant)} | {stats(relevant,'first_text_ms')} | {stats(relevant,'total_client_ms')} |")
    groups+=["","## 출력 검사가 문장을 교체한 첫 응답","","| 세트 | 교체 발생 | 최종 정답 | 부분 | 오답 | 검토 |","|---|---:|---:|---:|---:|---:|"]
    for s in sets:
        key="after-"+s
        changed=[k for k,v in rows[key].items() if set(trace(v).get("validation",[])) & {"quantity","source_page"}]
        grades_changed=Counter(grades[key][k]["grade"] for k in changed)
        groups.append(f"| {s} | {len(changed)} | {grades_changed['P']} | {grades_changed['S']} | {grades_changed['F']} | {grades_changed['H']} |")
    groups+=["","## 엑셀 판정 자체","","| 세트 | 구성 | 기준 일치 | 판정 시간 중앙값 (초) |","|---|---|---:|---:|",*audit]
    groups+=["","## 생성 경로 내부 시간","","정상 완료한 언어모델 경로에서만 계산했다. Cypher는 실제 생성한 요청만 포함한다. 중앙값 / p95를 초 단위로 표시한다.","","| 세트 | 구성 | 의도 | Cypher | DB | 답변 생성·검증 |","|---|---|---:|---:|---:|---:|"]
    for key,title in configs.items():
        generated=[v for v in rows[key].values() if v['outcome']=='done' and 'parameterized' in trace(v).get('routes',[])]
        values=[]
        for stage in ('intent_ms','cypher_ms','db_ms','answer_ms'):
            ts=[{"outcome":"done","ms":v['terminal']['timings'].get(stage)} for v in generated if stage!='cypher_ms' or 'generated' in trace(v).get('routes',[])]
            values.append(stats(ts,'ms'))
        groups.append(f"| {key.split('-')[1]} | {title} | "+" | ".join(values)+" |")
    sums+=["","수정 전후에 동일 연구실 27B 인스턴스를 순차 사용했다. 수정 후에는 파일 판정과 지정된 표 셀은 검증된 값에서 바로 답하고 자유 질의에는 같은 27B가 응답한다. 조건·숫자·사실 간 모든 관계를 출력 검사만으로 보장하지는 않는다.","","[유형별 정확도와 속도](groups.md) · [남은 문항별 원인](issues.md) · [630문항 실제 답변](items-630.md) · [36문항 실제 답변](items-new.md) · [평가 조건](../../evaluation/structured27/README.md)","","| 남은 문항의 판독 단계 | 기존 | 신규 |","|---|---:|---:|"]
    for stage in dict.fromkeys(k[1] for k in breakdown):
        sums.append(f"| {stage} | {breakdown['630',stage]} | {breakdown['new',stage]} |")
    sums+=["","연구실 모델 HTTP 연결 장애가 수정 후 첫 시도에 포함됐다. [양쪽 정상 완료 문항 및 연결 복구 후 보완 측정](recovery.md)에서 동일 문항의 정확도·속도를 비교할 수 있다."]
    save("README.md",sums);save("groups.md",groups);save("issues.md",issues)
if __name__=="__main__":
    import sys
    main("--independent" in sys.argv[1:])

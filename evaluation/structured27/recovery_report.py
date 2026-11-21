"""Report transport-loss retries separately from the immutable first attempts."""
from .report import OUT,ROOT,ARCHIVE,read,capture,save,pct,stats,rawtext,legacy_gold,evidence_note
from collections import Counter
import hashlib

def main():
    bank={x['id']:x for x in read(ROOT/'evaluation/benchmark630/cases.json')}
    corrections=read(ARCHIVE/'source-discrepancies.json')
    grades=read(OUT/'judgments.json')
    combined={};primary={};labels={};supp={}
    lines=["# 모델 연결 복구 후 보완 측정","","두 구성의 630문항 첫 시도가 모두 끝난 뒤 모델 HTTP 응답이 없었던 문항만 같은 제품 버전으로 한 번 더 측정했다. 내용 오답은 다시 제출하지 않았다. 아래의 보완 점수와 첫 시도 점수는 독립된 지표다.",""]
    issues=["# 보완 측정의 문항별 결과","","원시 최초 시도에는 모델 연결 실패로 기록돼 있다. 아래는 연결 복구 후 한 번 제출한 보완 응답이다."]
    for name,title in [('before','수정 전'),('after','수정 후')]:
        a=name+'-630'
        _,primary[name]=capture(OUT/(a+'.jsonl'))
        combined[name]=dict(primary[name]);labels[name]=dict(grades[a])
        keys={k for k,v in primary[name].items() if (v.get('terminal') or {}).get('type') in {'RemoteProtocolError','ReadError','ConnectError','ReadTimeout','ConnectTimeout'}}
        if not keys:
            supp[name]={}
            lines.append(f"- {title} 보완 측정 대상은 0개였다.")
            continue
        b=name+'-recovery'
        meta,supp[name]=capture(OUT/(b+'.jsonl'))
        manifest=OUT/(name+'-transport-cases.json')
        # The original benchmark read Windows CRLF manifests; Git checks them out as LF.
        raw=manifest.read_bytes()
        windows_bytes=raw.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
        assert meta['sha256'] in {hashlib.sha256(x).hexdigest() for x in (raw,windows_bytes)}
        assert set(supp[name])==keys==set(grades[b])
        assert all(bank[x['id']]==x for x in read(manifest))
        combined[name].update(supp[name]);labels[name].update(grades[b])
        c=Counter(v["grade"] for v in grades[b].values())
        lines.append(f"- {title} 보완 {len(keys)}문항 중 정답 {c['P']}, 부분 {c['S']}, 오답 {c['F']}, 검토 {c['H']}, 실행 오류 {c['E']}건이었다.")
        for k in bank:
            if k not in keys:continue
            q=bank[k];r=supp[name][k];g=grades[b][k]
            expected=corrections.get(q.get('family'),{}).get('source') or legacy_gold(q)
            issues.extend(["",f"### {k} · {title} · {g['grade']}","",q['question'],"",f"원자료 기준 — {expected}","","보완 응답","",rawtext(r.get('text') or r['outcome']),"",f"판독 — {g.get('stage')+' · ' if g.get('stage') else ''}{g['reason']}",evidence_note(q,r)])
    both=[k for k in bank if all(primary[n][k]['outcome']=='done' for n in primary)]
    lines+=["","| 비교 대상 | 구성 | 완전정답 | 첫 본문 중앙값 / p95 (초) | 완료 중앙값 / p95 (초) |","|---|---|---:|---:|---:|"]
    for tag,ids,source in [('첫 시도 양쪽 정상',both,primary),('연결 오류 보완 포함',list(bank),combined)]:
        for name,title in [('before','수정 전'),('after','수정 후')]:
            gs=labels[name] if source is combined else grades[name+'-630'];rs=[source[name][k] for k in ids]
            lines.append(f"| {tag} | {title} | {pct(sum(gs[k]['grade']=='P' for k in ids),len(ids))} | {stats(rs,'first_text_ms')} | {stats(rs,'total_client_ms')} |")
    for name,title in [('before','수정 전'),('after','수정 후')]:
        left=[k for k,j in labels[name].items() if j['grade']=='E']
        if left:
            lines+=["",f"{title} 보완 포함 전체에서 실행 오류로 남은 {len(left)}문항은 "+", ".join(left)+"이다. 실패 단계는 [문항별 기록](remaining.md)에서 확인할 수 있다."]
    lines+=["","| 동일 630문항의 유형 (보완 포함) | 수정 전 | 수정 후 |","|---|---:|---:|"]
    for group in dict.fromkeys(x["group"] for x in bank.values()):
        keys=[k for k,q in bank.items() if q['group']==group]
        lines.append("| "+group+" | "+" | ".join(pct(sum(labels[n][k]['grade']=='P' for k in keys),len(keys)) for n in ('before','after'))+" |")
    other=[k for k,q in bank.items() if q['group']!='성적표']
    lines+=["","성적표를 제외한 기존 문항의 완전정답은 "+" → ".join(pct(sum(labels[n][k]['grade']=='P' for k in other),len(other)) for n in ('before','after'))+"였다."]
    counts=Counter((labels['before'][k]['grade']=='P',labels['after'][k]['grade']=='P') for k in bank)
    stages=Counter(g["stage"] for g in labels["after"].values() if g["grade"]!="P")
    lines+=["","| 남은 단계 (보완 포함) | 문항 수 |","|---|---:|"]
    for stage,n in stages.most_common():
        lines.append(f"| {stage} | {n} |")
    lines+=["",f"보완 포함 기준 두 버전 모두 정답 {counts[True,True]}, 개선 {counts[False,True]}, 정답에서 이탈 {counts[True,False]}, 양쪽 모두 비완전정답 {counts[False,False]}문항이다.","","이번 수정 전 수치는 동결한 이전 코드를 다시 실행해 얻었다. 앞선 3종 비교에서 같은 모델이 받은 463/630은 별도 실행 기록이다. 각 문항은 세트당 한 번 제출했고 모델의 자연어 생성은 실행마다 달라질 수 있다.","","[보완 응답과 문항별 판독](recovery-items.md) · [첫 시도 전체 결과](README.md) · [서버 연결 기록](transport.md)"]
    rem=["# 수정 후 남은 문항별 원인","","기존 630문항은 전송 오류 보완 기록을 포함한다. 신규 36문항은 첫 시도를 사용한다. 질문에서 요청한 값·근거·실제 응답과 확인된 실패 단계를 함께 기록했다. [첫 시도 자체의 오류·검토 기록](issues.md) · [전송 오류만 다시 측정한 결과](recovery.md)","","[원문 PDF 19쪽](../../sources/curriculum-2026.pdf) · [교수 문항과 기대 답변](../../evaluation/professor-public-dev.yaml) · [조교 문답과 원답](../../evaluation/questions.json)"]
    def remaining(bank,rows,judgments,rerun):
        nonpass=[k for k in bank if judgments[k]["grade"]!="P"]
        for k in nonpass:
            q=bank[k];j=judgments[k];r=rows[k]
            pg=[16] if q.get("family") in ("D50","D51","D52") else q["pages"]
            src=q.get("source",q["group"])+(" · 발췌 "+", ".join(map(str,pg))+"쪽" if pg else " · 서비스 범위")+(" · "+q["fixture"] if q.get("fixture") else "")
            expected=corrections.get(q.get("family"),{}).get("source") or legacy_gold(q)
            grade={"S":"부분 정답","F":"오답","E":"실행 오류","H":"사람 검토"}[j["grade"]]
            rem.extend(["",f"### {k} · {grade} · {j['stage']}","",q["question"],"",f"정답 근거 — {src}. {expected}","",("연결 복구 후 실제 답변" if k in rerun else "첫 시도 실제 답변"),"",rawtext(r.get("text") or "본문 없음"),"",f"판독 — {j['reason']}","",evidence_note(q,r)])
        return len(nonpass)
    independent={q['id']:q for q in read(ROOT/'evaluation/structured27/independent.json')}
    _,newrows=capture(OUT/'after-new.jsonl')
    rem.extend(["","## 기존 630문항"])
    n=remaining(bank,combined["after"],labels["after"],supp["after"])
    rem.extend(["","## 신규 36문항"])
    nn=remaining(independent,newrows,grades["after-new"],{})
    rem.insert(2,f"완전정답에 미달한 기존 {n}문항과 신규 {nn}문항을 수록했다.\n")
    for tag,gs in reversed([("기존 630",labels["after"]),("신규 36",grades["after-new"])]):
        c=Counter(g["grade"] for g in gs.values())
        rem.insert(3,f"- {tag}문항 중 부분 정답 {c['S']}, 오답 {c['F']}, 사람 검토 {c['H']}, 실행 오류 {c['E']}건.")
    rem.insert(5,"")
    save("remaining.md",rem)
    lines+=["","[수정 후 남은 모든 문항의 질문·답변·근거·실패 단계](remaining.md)"]
    save("recovery.md",lines);save("recovery-items.md",issues)

if __name__=="__main__":main()

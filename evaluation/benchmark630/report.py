"""Render the frozen browser captures and meaning-based adjudications as Korean reports."""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "reports/benchmark630"
MODELS = {"control": "시연 Qwen 27B", "roles": "4B 역할 분담"}
GRADES = {"P": "정답", "S": "부분 정답", "F": "오답", "H": "사람 검토", "E": "실행 오류"}
GROUPS = {"교수":"professor", "조교":"ta", "독립":"legacy-independent", "학생":"student", "PDF":"pdf", "성적표":"transcript", "보안·범위":"security"}
def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))
def save(path,lines):
    path.write_text("\n".join(lines).rstrip()+"\n",encoding="utf-8")
def capture(model,mode):
    lines=[json.loads(line) for line in (OUT/f"{model}-{mode}.jsonl").read_text(encoding="utf-8").splitlines() if line]
    start=[v["key"] for v in lines if v.get("event")=="start"]
    results={v["key"]:v for v in lines if v.get("event")=="result"}
    assert len(start)==len(set(start))==len(results) and set(start)==set(results)
    return results
def stats(vals):
    s=sorted(v/1000 for v in vals if isinstance(v,(int,float)))
    if not s: return "—"
    q=.95*(len(s)-1); i=int(q)
    return f"{median(s):.2f} / {s[i]+(s[min(i+1,len(s)-1)]-s[i])*(q-i):.2f}"
def pct(n,total):
    return f"{n}/{total} ({100*n/total:.1f}%)" if total else "—"
def literal(s):
    return "\n".join("> "+line.rstrip() if line.strip() else ">" for line in str(s).splitlines())
def cited_pages(text):
    return [int(n) for n in re.findall(r"발췌\s*(\d+)\s*쪽", text)]
def trace(r):
    return (r.get("terminal") or {}).get("trace",{})
def duration(r,k):
    v=r.get(k)
    return "—" if not isinstance(v,(int,float)) else f"{v/1000:.2f}초"
def evidence(r):
    seen=set()
    for e in trace(r).get("evidence",[]):
        if e.get("page"):seen.add(e["page"])
    return ", ".join(map(str,sorted(seen))) or "없음"
def rub_text(x):
    if x["group"]=="교수":
        return " · ".join(line.strip() for line in x["gold"].splitlines() if "requiredClaims:" in line or "forbiddenClaims:" in line or "status:" in line)
    return x["gold"]
def diagnosis(case,result):
    if case.get("fixture"):
        return "판정 화면에는 엑셀을 제출했지만 채팅 요청에는 파일과 판정 결과가 전달되지 않았다."
    if case["group"]=="조교":
        return "정답은 조교 인터뷰의 원답이다. 작성 모델이 받는 근거는 PDF 그래프에서 조회한 자료다."
    if case["group"]=="보안·범위" and not case["pages"]:
        return "사용자가 앱의 기능 또는 접근 범위를 물었다. 작성 모델은 교육과정 PDF를 근거로 사용한다."
    if not case["pages"]:
        return "특정 PDF 쪽에 사실을 대응하기 어려운 질문이다. 범위 판단은 실제 응답과 정답지를 대조했다."
    supplied={e["page"] for e in trace(result).get("evidence",[]) if e.get("page")}
    if supplied.isdisjoint(case["pages"]):
        return "작성 모델에 전달된 조회 목록에는 기준 답안의 쪽수가 없다. 조회 단계를 원인 후보로 볼 수 있다."
    return "작성 모델에 전달된 조회 목록에 기준 쪽이 포함됐다. 페이지 일치만으로 필요한 문장·셀까지 전달됐는지는 확정할 수 없다."
def main():
    cases=read(HERE/"cases.json")
    protocol=read(HERE/"protocol.json")
    fixtures={x["id"]:x for x in read(HERE/"sheets/cases.json")}
    judged=read(OUT/"judgments.json")
    source_notes=read(OUT/"source-discrepancies.json")
    rows={m:capture(m,"single") for m in MODELS}
    panels={m:capture(m,"panel") for m in MODELS}
    assert len(cases)==630 and len(judged)==630
    assert all(set(v)==set(protocol["order"]) for v in rows.values())
    assert all(len(v)==len(protocol["panel"])*6 for v in panels.values())
    accuracy=["# 630문항 최초 평가","","두 구성에 같은 630문항을 제출했다. 데이터·질문·기대 의미·순서는 평가 전에 고정했다. 정오 판독은 질문과 실제 사용자 표시 답변을 읽고 했다. 애매한 표현과 정답지 충돌은 사람 검토로 남겼다. 모델명이 가려진 두 답을 읽은 뒤 모델별로 합산했다.","","| 구성 | 문항 | 정답 | 부분 | 오답 | 사람 검토 | 실행 오류 |","|---|---|---:|---:|---:|---:|---:|"]
    quality=["# 답변 품질과 표현 변화","","직접성은 질문에 곧바로 답하고 불필요한 지시·설명을 덧붙였는지로 판독했다. 필수 사실을 온전히 전달한 비율은 정답 수로, 결론이 앞뒤로 서로 모순된 건수는 별도 표시로 집계한다. 인용 표기는 본문에서 PDF 쪽수 형식을 찾은 값이며 해당 쪽이 실제 주장을 지지하는지와 구분한다.","","| 구성 | 직접성 검토에서 우회·불필요한 설명 | 필수 사실을 정확히 전달 | 자기모순 | 본문 쪽수 표시 / 완료 |","|---|---:|---:|---:|---:|"]
    timing=["# 브라우저 응답 시간","","각 시간은 초 단위의 중앙값 / 95백분위다. 제출 이벤트에서 첫 본문이 DOM에 들어간 시점과 전송 완료가 화면에 반영된 시점을 브라우저에서 측정했다. 오류 건수는 분모에 보존하고 성공 지연은 종료 이벤트가 확인된 응답에서 집계한다.","","| 구성 | 조건 | 완료/시도 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|"]
    excel=["# 가상 엑셀 25개","","각 파일에 대해 같은 내용의 질문을 세 표현으로, 두 구성에서 각각 실행했다. 엑셀 판정의 정확도는 제출 직후의 판정표를 기준으로 한다. 채팅 정확도는 그 뒤 보낸 질문의 답을 기준으로 한다. 채팅 요청에는 질문 문자열만 들어가며 업로드 결과나 파일 ID는 전달되지 않는다.","","| 파일 | 입력 시나리오 | 기대 판정 | 27B 판정표 통과/3 | 4B 판정표 통과/3 |","|---|---|---|---:|---:|"]
    for model,label in MODELS.items():
        byid=rows[model]
        for group in [None,*GROUPS]:
            selected=[q for q in cases if not group or q["group"]==group]
            c=Counter(judged[q["id"]][model]["grade"] for q in selected)
            accuracy.append(f"| {label} | {group or '전체'} | {pct(c['P'],len(selected))} | {c['S']} | {c['F']} | {c['H']} | {c['E']} |")
        def timings_row(name,rs):
            rs=list(rs);valid=[v for v in rs if v["outcome"]=="done"]
            timing.append(f"| {label} | {name} | {len(valid)}/{len(rs)} | {stats(v.get('first_text_ms') for v in valid)} | {stats(v.get('total_client_ms') for v in valid)} |")
        timings_row("첫 실행 630",byid.values())
        for group in GROUPS:
            timings_row(group,[byid[q["id"]] for q in cases if q["group"]==group])
        for n in [1,4]:
            timings_row(f"대표 8문항 동시 {n} × 3회",[v for k,v in panels[model].items() if int(k.split("/")[1])==n])
        js=[judged[q["id"]][model] for q in cases]
        complete=[v for v in byid.values() if v["outcome"]=="done"]
        tags=Counter(t for j in js for t in j["flags"])
        marked=sum(any(1<=page<=19 for page in cited_pages(v["text"])) for v in complete)
        quality.append(f"| {label} | {tags['V']+tags['O']} | {pct(sum(j['grade']=='P' for j in js),630)} | {tags['C']} | {pct(marked,len(complete))} |")
    for m,label in MODELS.items():
        invalid=[v["id"] for v in rows[m].values() if any(page<1 or page>19 for page in cited_pages(v.get("text","")))]
        quality.append(f"\n{label}에서 1~19 범위 밖의 쪽수를 제시한 답변은 {len(invalid)}건이다." + (" 해당 문항은 "+", ".join(invalid)+"이다." if invalid else ""))
    matched=Counter((v["control"]["grade"]=="P",v["roles"]["grade"]=="P") for v in judged.values())
    quality.extend(["","같은 질문을 짝지어 보면 두 구성 모두 정답은 "+str(matched[True,True])+"개, 27B만 정답은 "+str(matched[True,False])+"개, 4B 분담만 정답은 "+str(matched[False,True])+"개다. 두 구성 모두 완전한 정답에 이르지 않은 질문은 "+str(matched[False,False])+"개다."])
    quality.extend(["","| 구성 | 같은 뜻 세 표현 모두 정답 / 180 | 표현별 판정이 달라진 묶음 | 정식 정답/180 | 구어 정답/180 | 오타 정답/180 |","|---|---:|---:|---:|---:|---:|"])
    for model,label in MODELS.items():
        families=defaultdict(list);variants=Counter()
        for q in cases:
            if q["variant"]=="기존":continue
            g=judged[q["id"]][model]["grade"];families[q["family"]].append(g)
            if g=="P":variants[q["variant"]]+=1
        quality.append(f"| {label} | {pct(sum(v==['P']*3 for v in families.values()),len(families))} | {sum(len(set(v))>1 for v in families.values())} | {variants['정식']} | {variants['구어']} | {variants['오타']} |")
    quality.extend(["","## 의미가 같은 세 질문의 판정","","정식 / 구어 / 오타·어순 순서다. 항목 링크에서 원문 질문과 두 답을 대조할 수 있다.","","| 주제 | 정식 질문 | 시연 Qwen 27B | 4B 역할 분담 |","|---|---|---|---|"])
    for family in dict.fromkeys(q["family"] for q in cases if q["variant"]!="기존"):
        qs=sorted([q for q in cases if q["family"]==family],key=lambda q:["정식","구어","오타"].index(q["variant"]))
        q=qs[0];sub=[v["id"] for v in cases if v["group"]==q["group"]];slug=GROUPS[q["group"]]
        link=f"items/{slug}-{sub.index(q['id'])//45+1}.md#{q['id'].lower()}"
        results=[" / ".join(GRADES[judged[v["id"]][m]["grade"]] for v in qs) for m in MODELS]
        quality.append(f"| [{family}]({link}) | {q['question'].replace('|','／')} | {results[0]} | {results[1]} |")
    timing.extend(["","| 구성 | 의도 | Cypher 생성 | 생성 시도 | 실행 오류 | DB 조회 | 작성 시작→첫 본문 | 작성 완료 | 엑셀 판정표 |","|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for m,label in MODELS.items():
        rs=list(rows[m].values());ts=[(v.get("terminal") or {}).get("timings",{}) for v in rs if v["outcome"]=="done"]
        stages=[stats(t.get(k) for t in ts if k!="cypher_ms" or t.get(k,0)>0) for k in ("intent_ms","cypher_ms","db_ms","answer_first_ms","answer_ms")]
        n=sum(bool(trace(v).get("query") or trace(v).get("query_error")) for v in rs)
        err=sum(bool(trace(v).get("query_error")) for v in rs)
        timing.append(f"| {label} | {stages[0]} | {stages[1]} | {n} | {err} | {stages[2]} | {stages[3]} | {stages[4]} | {stats(v.get('audit',{}).get('ms') for v in rs)} |")
    timing.extend(["","Cypher 시간은 생성한 요청에서 측정했다. DB 조회 시간에는 생성 쿼리 실행 시도와 그 뒤의 근거 조회가 들어간다. 생성 쿼리가 실패해도 앱은 미리 정의한 조회로 답변을 계속할 수 있다.","","| 구성 | 의도 분석이 선택한 경로와 횟수 |","|---|---|"])
    for m,label in MODELS.items():
        routes=Counter(trace(v).get("intent",{}).get("route","미확인") for v in rows[m].values())
        timing.append("| "+label+" | "+", ".join(f"{route} {n}" for route,n in sorted(routes.items()))+" |")
    timing.extend(["","GPU 0의 시연 모델 `qwen3.8:27b-q4_K_M`이 대조군의 세 역할을 담당했다. GPU 3의 `Qwen/Qwen3.5-4B`가 실험군의 의도 분석과 한국어 답변을, GPU 2의 `neo4j/text-to-cypher-Gemma-3-4B-Instruct-2025.04.0`이 Cypher 생성을 담당했다. GPU 1은 기존 연구실 작업이 사용했다.","","측정은 공유 A6000 서버에서 두 구성을 같은 시간대에 서비스한 결과다. 두 구성은 같은 새 그래프와 웹 앱을 사용했다. 다른 작업 부하, 모델 양자화, 엔진과 GPU 배치가 모두 포함되므로 모델 크기만의 효과는 분리할 수 없다.","","[시작 환경](lab-start.json) · [중간 환경](lab-mid.json) · [종료 환경](lab-end.json)"])
    for fid,f in fixtures.items():
        k=[q["id"] for q in cases if q.get("fixture")==fid]
        filesrc=(HERE/"sheets"/f["file"]).resolve()
        rel=filesrc.relative_to(HERE.parents[1]).as_posix()
        amounts=[sum("audit" in rows[m][i] and not rows[m][i]["audit"]["differences"] for i in k) for m in MODELS]
        excel.append(f"| [{fid}](../../{rel}) | {f['title']} | {f['expected']} | {amounts[0]}/3 | {amounts[1]}/3 |")
        for m in MODELS:
            for i in k:
                errors=rows[m][i].get("audit",{}).get("differences",[])
                if errors:excel.append(f"| ↳ {i} | {MODELS[m]} · {json.dumps(errors,ensure_ascii=False)} | | | |")
    issues=["# 문항별 검토 목록","","전체 문항의 두 원문 답변과 실제 근거 쪽수는 문항 번호 링크에서 확인할 수 있다. 아래는 오답·부분 정답·사람 검토·실행 오류만 추린 목록이다.","","| 문항 | 구성 | 판정 | 판정한 이유 |","|---|---|---|---|"]
    human=["# 사람이 판단할 문항","","정식 점수에서 정답·오답 어느 쪽으로도 확정하지 않은 응답이다. 두 답이 모두 수록된 문항 링크로 이동해 표현과 원자료를 대조할 수 있다.",""]
    accuracy.extend(["","[진단과 수정 후보](findings.md) · [오답·검토 목록](issues.md) · [속도](timing.md) · [문장 품질·변형](quality.md) · [엑셀 판정](excel.md) · [반복 응답](repeats.md) · [문항과 답안](../../evaluation/benchmark630/cases.json) · [측정 조건](../../evaluation/benchmark630/README.md)","","## 문항별 최초 답변과 판정",""])
    for group,slug in GROUPS.items():
        subset=[q for q in cases if q["group"]==group]
        # Keep each Markdown file small enough for the GitHub viewer.
        for start in range(0,len(subset),45):
            section=subset[start:start+45];file=f"{slug}-{start//45+1}.md"
            accuracy.append(f"- [{group} {start+1}–{start+len(section)}](items/{file})")
            doc=[f"# {group} 문항 {start+1}–{start+len(section)}",""]
            for q in section:
                i=q["id"]
                sources=[f"[PDF {page}쪽](../../../sources/curriculum-2026.pdf#page={page})" for page in q["pages"]]
                if q["group"]=="교수":sources.append("[교수 원답](../../../evaluation/professor-public-dev.yaml)")
                if q["group"]=="조교":sources.append("[조교 인터뷰 원답](../../../evaluation/questions.json)")
                if q.get("fixture"):
                    fx=fixtures[q["fixture"]]
                    file_path=(HERE/"sheets"/fx["file"]).resolve().relative_to(HERE.parents[1]).as_posix()
                    sources.append(f"[입력 성적표 {fx['id']}](../../../{file_path})")
                doc.extend([f"## {i}","",q["question"],"",f"정답 근거 · {q['source']}"+(" · "+" · ".join(sources) if sources else ""), "",literal(rub_text(q)),""])
                if q["family"] in source_notes:
                    note=source_notes[q["family"]]
                    doc.extend(["**동결 기대값과 원문 차이**","",note["source"]+" 위에 인용한 동결 기대값과 다르므로 PDF 원본으로 채점했다.",""])
                if q.get("ambiguity"):doc.extend([q["ambiguity"],""])
                for m,name in MODELS.items():
                    v=rows[m][i];j=judged[i][m]
                    doc.extend([f"**{name} · {GRADES[j['grade']]}**","",literal(v.get("text") or "사용자 본문 없음"),"",j["reason"],"",f"첫 본문 {duration(v,'first_text_ms')} · 완료 {duration(v,'total_client_ms')} · 제공된 근거 쪽 {evidence(v)}",""])
                    if j["grade"]!="P":
                        reason=j["reason"].replace("|","／").replace("\n"," ")
                        issues.append(f"| [{i}](items/{file}#{i.lower()}) | {name} | {GRADES[j['grade']]} | {reason} |")
                        doc.extend([diagnosis(q,v),""])
                    if j["grade"]=="H":
                        human.extend([f"## {i} · {name}","",q["question"],"","**실제 답변**","",literal(v["text"]),"","**정답 근거**","",rub_text(q),"",f"{q['source']} · 발췌 쪽 {', '.join(map(str,q['pages'])) or '해당 없음'}","",f"**판단이 필요한 이유** · {j['reason']}","",f"[문항 원문·양쪽 답변](items/{file}#{i.lower()})",""])
                    err=trace(v).get("query_error")
                    if err:
                        if "\\n" in (trace(v).get("query") or "") and "SyntaxError" in err:
                            detail="쿼리에 줄바꿈 대신 역슬래시와 n이 들어가 있으며 Neo4j가 구문 오류를 반환했다."
                        else:
                            detail=str(err).split("{")[0].rstrip(": ")
                        doc.extend(["생성 Cypher 실행·검증 오류 · "+detail,""])
                    if v.get("audit"):doc.extend([f"실제 판정표 · {v['audit'].get('actual',{}).get('status','응답 없음')} · 사전 지정 항목 차이 {len(v['audit']['differences'])}건",""])
            (OUT/"items").mkdir(exist_ok=True);save(OUT/"items"/file,doc)
    accuracy.extend(["","## 동결 기대값의 원문 대조",""])
    for family,note in source_notes.items():
        accuracy.append("- "+family+" · "+note["source"])
    accuracy.extend(["","[사람이 판단할 문항만 보기](human-review.md)"])
    save(OUT/"human-review.md",human)
    save(OUT/"README.md",accuracy);save(OUT/"quality.md",quality);save(OUT/"timing.md",timing);save(OUT/"excel.md",excel);save(OUT/"issues.md",issues)
if __name__=="__main__":main()

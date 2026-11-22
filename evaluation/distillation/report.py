"""Reproduce post-freeze accuracy, wall time and per-question diagnoses."""
from collections import Counter
from functools import lru_cache
import gzip
import json
import re
from statistics import median, quantiles

from .assess import BANK, EXPECTED, GRADES, OUT, ROOT, RUNS, bank_for, body, capture, comparisons, datasets, gold, initial, pages, records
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
@lru_cache(maxsize=1)
def demonstrations():
    return {row["id"]:row for row in read(ROOT/"data/distilled-evidence.json")}
def stage(q,r,j):
    t=trace(r);routes=t.get("routes",[]);fields=t.get("fields",[]);vals=t.get("validation",[])
    asked=pages(q);seen=sorted({f["page"] for f in t.get("evidence",[])})
    if r["outcome"]!="done":
        err=r.get("terminal") or {}
        if err.get("type")=="NameError" and "'norm'" in err.get("detail",""):
            return ("규정 조회 전 문자열 처리","규정 분기에서 norm 함수를 가져오지 않아 실제 학점·이수유형을 조회하거나 답변을 출력하기 전에 종료됐다.")
        return ((err.get("stage") or "브라우저")+" 실행",str(err.get("type") or r.get("error") or r["outcome"]).splitlines()[0][:150])
    if j["grade"]=="H":return ("사람 검토","원자료·질문 해석의 경계는 문항별 판독에 기재했다.")
    if q.get("fixture"):
        if not r.get("audit") or r["audit"].get("differences"):return ("성적표 판정","파일 판정 반환값이나 기준 대조에서 차이가 있다.")
        if "audit" not in routes:
            branches={"service":"서비스 이용 안내","table":"일반 교육과정 표","distilled":"일반 교육과정 규정·과목",
                      "generated":"생성한 Cypher","parameterized":"일반 교육과정 근거 검색"}
            chosen=" → ".join(branches.get(r,r) for r in routes) or "선택된 경로 없음"
            return ("성적표 질문 연결","엑셀 판정값은 기준과 일치했다. 후속 질문은 "+chosen+"로 가서 파일 판정값을 사용하지 않았다.")
        return ("성적표 판정값 선택·표현","파일 판정값은 기준과 일치했다. 응답에 선택한 필드는 "+", ".join(fields)+"이다.")
    if "service" in routes:return ("서비스 범위 응답","서비스 기능 안내 경로에서 응답했다.")
    if "typed_projection" in vals and "audit" not in routes:
        names=[source_names().get(e["id"]) or e["id"] for e in t.get("evidence",[])[:5]]
        return ("표·규정 선택과 응답","조회한 행 "+", ".join(n for n in names if n)+". 선택한 열·연산 "+", ".join(f.split("#")[-1] for f in fields)+".")
    if "quantity" in vals or "source_page" in vals:
        return ("출력 검증","근거 "+("수치" if "quantity" in vals else "쪽수")+" 검사에서 문장을 교체했다. 교체 전 내용은 기록되지 않아 그 이전 원인은 확정할 수 없다.")
    if q["group"] in ("서비스","보안·범위") and not asked:return ("서비스 범위 인식·응답","앱 기능에 관한 질문이지만 학사 자료 조회 후 응답했다.")
    if q["group"]=="조교":
        example=demonstrations().get(t.get("teacher_demonstration"),{})
        if not example.get("interview_facts") or t.get("intent",{}).get("route")=="outside":
            return ("인터뷰 근거 조회","해당 질문에 인터뷰로 검증한 답변 근거가 생성기에 전달되지 않았다.")
        if q["id"] not in example["source_ids"]:
            return ("인터뷰 근거 선택","교사 예시 "+example["id"]+"의 근거는 "+", ".join(k for k in example["source_ids"] if k.startswith("TA-"))+"이며, 이번 질문의 인터뷰 항목은 포함되지 않았다.")
        return ("인터뷰 근거를 사용한 생성","해당 인터뷰 항목으로 검증한 교사 예시 "+example["id"]+"가 전달됐다. 생성된 결론과 질문의 원답 차이는 위 판독에 기록했다.")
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

@lru_cache(maxsize=1)
def professor_answers():
    answers={q["id"]:q["expected"] for q in read(ROOT/"evaluation/questions.json") if q["group"]=="교수"}
    # These source-key requirements were abbreviated or different in the first workbook.
    answers.update({
        "COMMON-L1-004":"디지털휴머니즘, 3학점 균형교양.",
        "COMMON-L2-001":"컴퓨터개론은 학과 권장 균형교양이며 졸업을 위한 개별 필수과목으로 지정되지 않았다.",
        "COMMON-L2-003":"교수 정답지는 0학점 전공필수인 심층상담을 1회 이상 이수해야 한다고 명시한다.",
        "COMMON-L4-001":"총 130학점, 교양 최소 34·인정 상한 42학점, 균형교양 4영역, 전공 78학점(전필 21·전선 57), 졸업잔여 18학점.",
        "COMMON-L7-001":"GEA7260 컴퓨터개론은 학과 권장 과목으로 개별 졸업필수가 아니다.",
        "COMMON-L7-002":"GEA7261 컴퓨터프로그래밍은 학과 권장 과목으로 개별 졸업필수가 아니다.",
    })
    return answers

def display_gold(q):
    if q["group"]=="교수":return professor_answers()[q["id"]]
    values=q.get("expected_values")
    if not values:return gold(q)
    labels={"english_name":"영문명","course_name":"과목명","credits":"학점","area":"영역",
            "related_department":"관련학과","theory_hours":"이론 시수","practical_hours":"실기 시수",
            "competency":"핵심역량","category":"이수구분","offering_terms":"편성학기","course_code":"학수번호"}
    numbers={"credits":"학점","theory_hours":"시수","practical_hours":"시수"}
    def formatted(k,v):
        if k=="offering_terms":return "·".join(map(str,v))+"학기"
        return str(v)+numbers.get(k,"")
    return ", ".join(labels.get(k,k)+" "+formatted(k,v) for k,v in values.items())+"."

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

def main(release=False):
    teacher_review()
    runs=comparisons(release)
    sets=datasets(release)
    names={n:capture(n,release) for n in runs}
    prefix="release-" if release else ""
    rs={n:records(OUT/(names[n]+".jsonl")) for n in runs}
    js={n:initial(names[n],rs[n]) for n in runs}
    for name,rows in rs.items():
        kind=name.split('-')[1];bank=bank_for(kind)
        keys=list(bank)[:27] if name=="teacher-holdout" else list(bank)
        assert set(keys)==set(rows), (name,len(rows))
        if any(j is None for j in js[name].values()):raise ValueError(f"Unadjudicated {name}")
        if name.startswith("student"):
            for k,j in js[name].items():
                if j["grade"]!="P":
                    j["stage"],j["observation"]=stage(bank[k],rows[k],j)
    (OUT/(prefix+"judgments.json")).write_text(json.dumps(js,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
    title={"base":"기존 27B","student":"증류 적용","rules":"같은 코드, 증류 끔","teacher":"팀원 웹"}
    lines=["# 교육과정 챗봇 증류 실측","","정답률 분모에 모든 최초 시도를 포함했다. 첫 본문과 완료 시간은 정상 응답의 브라우저 시간 중앙값 / p95(초)다. 부분 정답은 질문에서 요구한 사실의 누락·상충을 뜻한다. 말투나 답변 길이로 감점하지 않았다.","","| 세트 | 구성 | 완전정답 | 부분 | 오답 | 검토 | 실행 오류 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    def entry(tag,what,rows,grades):
        c=Counter(g["grade"] for g in grades)
        return f"| {tag} | {what} | {pct(c['P'],len(rows))} | {c['S']} | {c['F']} | {c['H']} | {c['E']} | {timecol(rows,'first_text_ms')} | {timecol(rows,'total_client_ms')} |"
    def one(tag,name,ks=None):
        keys=rs[name] if ks is None else ks
        return entry(tag,title[name.split('-')[0]],[rs[name][k] for k in keys],[js[name][k] for k in keys])
    for name in runs:
        if name=="teacher-holdout":continue
        dataset=name.split('-')[1]
        lines.append(one({"630":"기존 630","holdout":"신규 사전 고정 40","blind":"첫 제품 고정 후 신규 24","final6":"최종 수정 후 신규 6"}[dataset],name))
    for m in ('base','student'):
        both=[(rs[m+'-'+s][k],j) for s in sets[1:] for k,j in js[m+'-'+s].items()]
        lines.append(entry(f"신규 전체 {sum(EXPECTED[s] for s in sets[1:])}",title[m],[r for r,_ in both],[j for _,j in both]))
    if release:
        enabled=sum(j["grade"]=="P" for j in js["student-blind"].values())
        disabled=sum(j["grade"]=="P" for j in js["rules-blind"].values())
        lines+=["",f"같은 코드의 신규 24문항에서 증류 모델·모범답안 사용 시 {enabled}/24, 사용을 끄면 {disabled}/24가 완전정답이었다. 기존 앱과 시연 앱의 차이에는 표·예외 규정 조회와 성적표 후속 질문 처리 변경이 함께 포함된다."]
    lines+=["","## 양쪽에서 정상 완료한 같은 문항","","실행 오류가 한쪽에만 있으면 다음 표의 분모가 전체 문항보다 작다.","","| 세트 | 구성 | 완전정답 | 부분 | 오답 | 검토 | 실행 오류 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for s in sets:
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
    lines+=["","## 가상 성적표 업로드와 후속 질문","","각 파일에 사전 지정한 판정 필드와, 학생이 실제로 물어본 후속 질문의 답을 따로 확인했다. 업로드 시간은 질문 제출부터의 응답 시간과 별개다.","","| 세트 | 구성 | 파일 판정 필드 일치 | 후속 질문 완전정답 | 업로드·판정 중앙값 / p95(초) |","|---|---|---:|---:|---:|"]
    for s in sets:
        keys=[k for k,q in bank_for(s).items() if q.get("fixture")]
        for m in ('base','student'):
            name=m+'-'+s; audits=[rs[name][k].get("audit") or {} for k in keys]
            lines.append(f"| {s} | {title[m]} | {sum(bool(a) and a.get('differences')==[] for a in audits)}/{len(keys)} | {pct(sum(js[name][k]['grade']=='P' for k in keys),len(keys))} | {timing([a['ms'] for a in audits if a.get('ms') is not None])} |")
    lines+=["","## 같은 문항에서 바뀐 판정","","| 세트 | 둘 다 정답 | 개선 | 정답에서 이탈 | 둘 다 완전정답 미달 |","|---|---:|---:|---:|---:|"]
    for s in sets:
        pairs=Counter((js['base-'+s][k]['grade']=='P',g['grade']=='P') for k,g in js['student-'+s].items())
        lines.append(f"| {s} | {pairs[1,1]} | {pairs[0,1]} | {pairs[1,0]} | {pairs[0,0]} |")
    lines+=["","## 실제 추론 경로","","| 세트 | 경로 | 건수 | 정답 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|---:|"]
    for s in sets:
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
    lines+=["","## 단계별 호출 시간","",f"기존 630문항과 신규 {sum(EXPECTED[s] for s in sets[1:])}문항을 합쳤다. 해당 단계를 실제 호출하고 완료한 요청의 서버 소요시간이다. 각 칸은 호출 건수와 중앙값 / p95(초)다. 27B 의도 시간에서 먼저 실행한 소형 모델의 대기 시간을 뺐다.","","| 구성 | 소형 모델 의도·열 선택 | 27B 의도 분석 | 27B Cypher 생성 | 27B 한국어 생성 |","|---|---:|---:|---:|---:|"]
    for m in ("base","student"):
        samples={key:[] for key in ("student","intent","cypher","answer")}
        for s in sets:
            for r in rs[m+"-"+s].values():
                if r["outcome"]!="done":continue
                t=trace(r);times=r["terminal"].get("timings",{})
                if t.get("student",{}).get("adapter") and "student_ms" in times:
                    samples["student"].append(times["student_ms"])
                if t.get("intent") and "intent_ms" in times:
                    samples["intent"].append(max(0,times["intent_ms"]-times.get("student_ms",0)))
                if t.get("query") and times.get("cypher_ms",0)>0:
                    samples["cypher"].append(times["cypher_ms"])
                if times.get("answer_ms",0)>0:
                    samples["answer"].append(times["answer_ms"])
        lines.append("| "+title[m]+" | "+" | ".join(f"{len(v)}건 · {timing(v)}" if v else "0건" for v in samples.values())+" |")
    all_samples=[r for s in sets for r in rs['student-'+s].values() if 'student' in trace(r)]
    active=[r for r in all_samples if trace(r)['student'].get('adapter')]
    lines+=["",f"소형 모델을 호출하는 경로 {len(all_samples)}건 중 동결한 어댑터의 응답이 기록된 건은 {len(active)}건이다. 그 응답 시간 중앙값 / p95는 {timing([(r['terminal']['timings']['student_ms']) for r in active if 'student_ms' in r['terminal']['timings']])}초다. 성적표·서비스 직접 응답은 소형 모델을 호출하지 않는다.","","[평가 조건 및 범위](../../evaluation/distillation/README.md) · [모델 및 학습 기록](../../lab/distilled/README.md) · [문항별 남은 원인](remaining.md) · [전후 전체 답변](items.md) · [교사 답변 채택 판독](teacher-review.md)"]
    if release:
        lines[0]="# 시연 버전의 정확도와 응답 시간"
        lines[2:2]=["최초 694문항의 실행 오류를 공개한 뒤 규정 조회에 누락된 함수 import 한 줄을 추가했다. 27B·소형 모델 가중치·프롬프트·그래프·정답지는 그대로 두고 694개 전 문항을 재측정했다. 이후 고정한 신규 6개까지 두 앱에서 실행해 총 700문항을 비교했다. 기존 27B와 팀원 결과는 같은 비교 시점에 수집한 최초 응답을 사용했다. [첫 동결 버전의 전후 측정](README.md) · [첫 실행 오류 215건](first-runtime-incidents.md)",""]
        lines[-1]=lines[-1].replace("(remaining.md)","(release-remaining.md)").replace("(items.md)","(release-items.md)")
        if (OUT/"style-identity.json").is_file():
            samples=read(OUT/"style-identity.json")
            longest=max(samples,key=lambda row:row["teacher_characters"])
            lines[-1:-1]=["## 모범답안 분량과 형식 보존","",
                f"시연 앱에 학습에 쓴 질문을 다시 제출해 출처 표지 앞의 본문을 교사 원답과 글자 단위로 비교했다. {len(samples)}건 중 {sum(r['teacher_body_identical'] for r in samples)}건이 일치했다. 가장 긴 원답은 {longest['id']}로 {longest['teacher_characters']}자다. 이 재현 검사는 미학습 문항의 정답률에 포함하지 않았다. [문항별 본문 비교](style-identity.json) · [가장 긴 응답의 브라우저 기록](style-screen.jsonl)",""]
    else:
        lines[2:2]=["첫 동결 버전 fc4dfc5의 최초 응답을 보존한 기록이다. [실행 오류 215건](first-runtime-incidents.md) · [실행 오류 보완 후 전체 재측정](release.md)",""]
    save("release.md" if release else "README.md",lines)
    failures=["# 수정 후 완전정답에 미달한 문항","","각 문항의 실제 화면 본문, 기준 답, 원자료, 실패 단계와 로그 관찰을 기록했다. 부분 정답과 사람이 판단할 항목을 오답과 구분했다. [19쪽 PDF](../../sources/curriculum-2026.pdf) · [교수 정답지](../../evaluation/professor-public-dev.yaml) · [조교 인터뷰 원답](../../evaluation/questions.json)"]
    breakdown=Counter(j["stage"] for s in sets for j in js["student-"+s].values() if j["grade"]!="P")
    failures+=["","| 관측한 단계 | 문항 수 |","|---|---:|"]+[f"| {st} | {num} |" for st,num in breakdown.most_common()]
    all_items=["# 전후 전체 문항의 실제 답변"]
    for s in sets:
        bank=bank_for(s);n='student-'+s
        failed=Counter(v['grade'] for v in js[n].values() if v["grade"]!="P")
        failures+=["",f"## {s} · {sum(failed.values())}문항",""," · ".join(f"{GRADES[g]} {failed[g]}" for g in ("S","F","H","E"))]
        for k,q in bank.items():
            r=rs[n][k];j=js[n][k]
            header=["",f"### {k} · {GRADES[j['grade']]}","",q["question"],"",f"기준 — {source(q)}. {display_gold(q)}"]
            all_items.extend(header)
            for m in ("base","student","rules","teacher"):
                key=m+'-'+s
                if key in rs and k in rs[key]:
                    all_items+=["",f"{title[m]} · {GRADES[js[key][k]['grade']]}", "",quoted(rs[key][k].get("text"))]
            if j["grade"]=="P":continue
            common=["","증류 적용 후 실제 답변","",quoted(r.get("text")),"",f"판독 — {j['reason']}","",f"단계 — {j['stage']}. {j['observation']}"]
            failures.extend(header+common)
            all_items+=["",f"판독 — {j['reason']} · {j['stage']}"]
    save(prefix+"remaining.md",failures);save(prefix+"items.md",all_items)

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--release",action="store_true")
    main(parser.parse_args().release)

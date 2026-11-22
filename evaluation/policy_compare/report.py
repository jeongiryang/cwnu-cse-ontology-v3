"""Build the measured results, evidence trail and item-level review from first attempts."""
from collections import Counter
from hashlib import sha256
import json
from statistics import median
import subprocess

from evaluation.distillation.assess import GRADES, fingerprint, pages
from evaluation.distillation.report import display_gold, pct, quoted, stage, timecol, timing, trace
from evaluation.distillation.collect import normalized
from .review import BANK, FRESH, OUT, PREVIOUS, ROOT, RUNS, complete, dump, expected, judgments, read

NAMES={"before":"수정 전","after":"수정 후","teacher":"팀원"}
def name(run):return NAMES[run.split("-")[0]]
def write(filename,lines):
    (OUT/filename).write_text("\n".join(lines).strip()+"\n",encoding="utf8",newline="\n")

def diagnosis(q,r,j):
    t=trace(r)
    if j.get("observation"):
        return j["stage"],j["observation"]
    if r["outcome"]=="done" and j["grade"]!="H" and "policy" in t.get("routes",[]):
        ids=t.get("interview_refs",[])
        return "학사 규정 선택·적용","실제 선택한 조교 인터뷰 근거 "+(", ".join(ids) or "없음")+". PDF 근거 쪽 "+str(r["pages"])+"."
    return stage(q,r,j)

def source(q):
    refs=q.get("interview_refs",[])
    if q["group"]=="조교":refs=[q["id"]]
    fields=([q.get("source","")] if q.get("source") else [])+(["PDF 발췌 "+", ".join(map(str,pages(q)))+"쪽"] if pages(q) else [])
    if refs:fields.append("조교 인터뷰 "+", ".join(refs))
    if q.get("fixture"):fields.append("가상 엑셀 "+q["fixture"])
    if not fields:fields.append("앱의 공개 기능")
    return " · ".join(fields)

def both_times(r):
    if r.get("first_text_ms") is None or r.get("total_client_ms") is None:return "—"
    return f"{r['first_text_ms']/1000:.3f} / {r['total_client_ms']/1000:.3f}초"

def manifest(runs):
    result={}
    for run,rs in runs.items():
        path=OUT/(run+".jsonl")
        first=json.loads(path.read_text(encoding="utf8").splitlines()[0])
        meta={"sha256":sha256(path.read_bytes()).hexdigest(),"count":len(rs),"browser":first["browser"]}
        if not run.startswith("teacher"):
            meta["app_product_commit"]="35a690f" if run.startswith("before") else "6c4a529"
            meta["benchmark_checkout_head"]=first["commit"]
            bank=ROOT/"evaluation"/("benchmark630/cases.json" if run.endswith("630") else "policy_compare/holdout.json")
            assert first["sha256"]==sha256(bank.read_bytes()).hexdigest()
            meta["bank_sha256"]=first["sha256"];meta["start"]=first['start']
        else:meta["start"]=first["utc"]
        result[run]=meta
    return result

def check(runs,js):
    official=read(PREVIOUS/"requests.json")
    gold_questions={normalized(x["question"]) for x in official}
    for bank in ("benchmark630/cases","distillation/holdout","distillation/blind","distillation/final6","structured27/independent"):
        gold_questions.update(normalized(x["question"]) for x in read(ROOT/f"evaluation/{bank}.json"))
    assert not {normalized(q["question"]) for q in FRESH.values()} & gold_questions
    assert len(FRESH)==len({normalized(q["question"]) for q in FRESH.values()})==40
    spec=read(ROOT/"lab/distilled/artifact/training.json")
    identical={}
    for run,rs in runs.items():
        for k,r in rs.items():
            j=js[run][k]
            assert j and j["grade"] in GRADES and j["reason"],(run,k)
            if r["outcome"]!="done":
                assert j["grade"]=="E";continue
            pair=(k,fingerprint(r["text"]))
            assert identical.setdefault(pair,j["grade"])==j["grade"],pair
            assert 0<=r["first_text_ms"]<=r["total_client_ms"]+.001 and r["text"].strip(),(run,k)
            if run.startswith("teacher"):
                assert r["posted"] is True and not BANK[k].get("fixture");continue
            assert r["chunks"]>=1 and r["wire_matches_ui"] and r["ui_status"]=="답변 완료",(run,k)
            t=trace(r)
            assert "verified_teacher" not in t.get("routes",[]),(run,k)
            if t.get("student",{}).get("adapter"):assert t["student"]["adapter"]==spec["adapter_sha256"]
            if BANK[k].get("fixture"):assert r["audit"]["fixture"]==BANK[k]["fixture"]
    for suffix in ("630","holdout"):
        for k,q in expected("after-"+suffix).items():
            if not q.get("fixture"):continue
            a,b=(runs[n+"-"+suffix][k].get("audit") for n in ("before","after"))
            if a and b:assert a["actual"]==b["actual"],(suffix,k)
    subprocess.run(["git","diff","--exit-code","6c4a529","--","curriculum","data","web","lab/distilled","evaluation/rc12_app.py"],cwd=ROOT,check=True)

def main():
    runs=complete(); js=judgments();check(runs,js)
    frozen=read(PREVIOUS/"release-judgments.json")["student-630"]
    dump(OUT/"manifest.json",manifest(runs))
    header=["| 세트 | 구성 | 완전정답 | 부분 | 오답 | 검토 | 실행오류 | 첫 본문 중앙값 / p95(초) | 완료 중앙값 / p95(초) |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    def line(label,run,keys):
        rows=[runs[run][k] for k in keys]; counts=Counter(js[run][k]["grade"] for k in keys)
        return f"| {label} | {name(run)} | {pct(counts['P'],len(keys))} | {counts['S']} | {counts['F']} | {counts['H']} | {counts['E']} | {timecol(rows,'first_text_ms')} | {timecol(rows,'total_client_ms')} |"
    lines=["# 교수·조교 및 표·예외 조회 수정 결과","",
           "수정 전·후에 기존 630문항과 제품 동결 후 만든 40문항을 각각 한 번씩 브라우저에 제출했다. 비공개 파일이 필요 없는 신규 36문항은 팀원 서비스에도 똑같이 제출했다. 답변 내용의 타당성과 필요한 조건·수치를 채점했고 문체와 분량은 점수에서 제외했다.","",
           "## 수정 전 실패 원인","",
           "- 조교 인터뷰는 PDF 검색과 독립적으로 조회되지 않았다. 예를 들어 TA-01-02 복학생 적용 연도는 이전 기록에서 PDF 근거가 0개였고 조교의 입학연도 기준도 작성기에 전달되지 않았다. 새 버전은 학적 상태·이수유형·질문 주제로 인터뷰 조항을 조회하며 근거 ID를 기록한다.",
           "- 과목을 찾으면 학점 열을 반환하고 판정을 끝내는 경우가 있었다. COMMON-L2-002는 졸업논문의 0학점만 말하고 필수 이수 여부를 빠뜨렸다. 새 버전은 필수 여부, 대체 허용, 권장 시기처럼 어떤 결정을 묻는지 먼저 확인한다.",
           "- 같은 쪽에서도 표를 잘못 골랐다. 발췌 16쪽 S24-N은 부전공 졸업 전공합계 78학점을 물었는데 전공능력별 편성 계 144를 답했다. 새 버전은 이수유형 행과 합계 열을 함께 고른다. 권장 과목 시수는 권장표의 시수 셀을 직접 조회한다.",
           "- 여러 열·과목을 함께 요청한 질문이 단일 셀 조회로 축소됐다. 과목 분류와 영역, 학점과 실습 주수, 공통 앞부분을 생략한 두 과목명을 함께 처리한다. 연도별 경과조치는 적용기간과 세부 각주를 우선 조회한다.",
           "- 조회 대상이 이미 정해져도 27B 의도 분석 및 때로는 Cypher 생성을 다시 거쳤다. 대상 행이 분명한 경우에는 기존 그래프의 매개변수 조회로 바로 가져온다. 검증된 본문 조각은 같은 SSE 스트림으로 즉시 전달한다. 모델 및 그래프 스냅샷은 두 구성에서 동일하다.",
           "","[수정 전 실제 답변·근거](../distillation/release-remaining.md) · [PDF](../../sources/curriculum-2026.pdf) · [인터뷰 정책과 원답 항목 연결](../../data/interview-policies.json)","","## 전체와 집중 개선 항목","",*header]
    for suffix,title in [("630","기존 630"),("holdout","미학습 신규 40")]:
        for mode in ("before","after"):
            run=mode+"-"+suffix;lines.append(line(title,run,list(runs[run])))
    for title,keys in (("교수",[k for k in frozen if BANK[k]["group"]=="교수"]),
                       ("조교",[k for k in frozen if BANK[k]["group"]=="조교"]),
                       ("이전 보고서에서 표·규정 선택 실패",[k for k,v in frozen.items() if v.get("stage")=="표·규정 선택과 응답"])):
        for mode in ("before","after"):lines.append(line(title,mode+"-630",keys))
    lines+=["","교수·조교 원문은 근거이자 기존 개발 문항이다. 기존 630의 상승은 회귀 검증으로 해석하며, 새로운 표현·조합에 대한 성능은 별도 신규 40에서 확인한다. 조교 44문항 중 재수강 관련 3개는 같은 질문에 서로 다른 인터뷰 답이 붙어 있어 기존 분모를 유지했다. 팀원 답변으로 학습했던 84개 질문과 이번 신규 질문은 일치하지 않는다.","",
            "## 팀원과 동일한 36개 질문","",*header]
    keys=list(runs["teacher-holdout"])
    for run in ("before-holdout","after-holdout","teacher-holdout"):lines.append(line("같은 36",run,keys))
    common=[k for k in keys if all(runs[n][k]["outcome"]=="done" for n in ("teacher-holdout","after-holdout"))]
    lines+=["","화면에서 제출한 순간부터 대기 문구를 제외한 첫 답변 글자 및 완료까지를 쟀다. 팀원 서비스는 Cloudflare를 통한 공개 웹, 우리 화면은 이 PC에서 연구실 A6000 모델에 접속했다. 속도를 맞추기 위한 대기나 미리 계산한 문항별 응답 캐시는 추가하지 않았다.",""]
    for what,key in (("첫 본문","first_text_ms"),("완료","total_client_ms")):
        delta=[runs["after-holdout"][k][key]-runs["teacher-holdout"][k][key] for k in common]
        if delta:lines.append(f"- {what} 표시 시간이 팀원보다 짧거나 같은 문항 {sum(d<=0 for d in delta)}/{len(delta)}. 문항별 차이(우리−팀원) 중앙값 {median(delta)/1000:+.3f}초.")
    slower=[k for k in common if runs["after-holdout"][k]["total_client_ms"]>runs["teacher-holdout"][k]["total_client_ms"]]
    if slower:
        lines+=["","팀원 화면보다 완료가 늦었던 문항과 실제 처리 단계다. 시간 단위는 초다.","",
                "| 문항 | 우리 완료 | 팀원 완료 | 우리 의도 / Cypher / 작성 | 실행 경로 |","|---|---:|---:|---:|---|"]
        for k in slower:
            r=runs["after-holdout"][k];tm=r["terminal"]["timings"]
            phase=" / ".join(f"{tm.get(key,0)/1000:.3f}" for key in ("intent_ms","cypher_ms","answer_ms"))
            lines.append(f"| {k} | {r['total_client_ms']/1000:.3f} | {runs['teacher-holdout'][k]['total_client_ms']/1000:.3f} | {phase} | {', '.join(trace(r)['routes'])} |")
    lines+=["","## 경로별 시간과 스트리밍","","| 경로 | 건수 | 첫 본문 중앙값 / p95(초) | 완료 중앙값 / p95(초) |","|---|---:|---:|---:|"]
    paths={}
    ours=[r for s in ("630","holdout") for r in runs["after-"+s].values() if r["outcome"]=="done"]
    for r in ours:
        t=trace(r)["routes"]; key=("27B 한국어 생성" if "parameterized" in t else "조교 인터뷰·규정" if "policy" in t else "성적표 판정" if "audit" in t else "서비스 안내" if "service" in t else "표·규정 직접 응답")
        paths.setdefault(key,[]).append(r)
    for key,batch in sorted(paths.items()):lines.append(f"| {key} | {len(batch)} | {timecol(batch,'first_text_ms')} | {timecol(batch,'total_client_ms')} |")
    gener=paths.get("27B 한국어 생성",[]); incremental=[r for r in gener if r["chunks"]>1 and r["first_text_ms"]<r["total_client_ms"]]
    lines+=["",f"27B로 생성한 {len(gener)}건 중 {len(incremental)}건은 첫 본문이 완료 전에 화면에 표시됐고 SSE 본문 조각이 여러 개였다. 전체 정상 요청 {len(ours)}건에서 최종 화면 본문과 전송 본문이 일치했다. 한 조각에 들어가는 짧은 답은 즉시 표시한다.","",
            "## 수정 후 남은 문항",""]
    residual=[];all_items=[]
    totals=Counter()
    for suffix,label in (("630","기존 630"),("holdout","신규 40")):
        after="after-"+suffix;before="before-"+suffix
        missing=[k for k in expected(after) if js[after][k]["grade"]!="P"]
        counts=Counter(js[after][k]["grade"] for k in missing);totals.update(counts)
        residual+=["## "+label+f" · {len(missing)}문항", ""]
        all_items+=["## "+label, ""]
        for k,q in expected(after).items():
            j=js[after][k];r=runs[after][k]
            section=["### "+k+" · "+GRADES[j["grade"]],"",q["question"],"","기준 답 — "+display_gold(q),"","근거 — "+source(q),""]
            if j["grade"]!="P":
                st,obs=diagnosis(q,r,j)
                j["stage"]=st;j["observation"]=obs
                residual+=section+["수정 후 실제 답변","",""+quoted(r.get("text") or ""),"","판독 — "+j["reason"],"","단계 — "+st+". "+obs,"","첫 본문 / 완료 — "+both_times(r),""]
            all_items+=section
            for run in [before,after]+(["teacher-holdout"] if suffix=="holdout" and k in keys else []):
                sample=runs[run][k];mark=js[run][k]
                all_items+=[name(run)+" · "+GRADES[mark["grade"]]+" · "+both_times(sample),"",quoted(sample["text"]),"",mark["reason"],""]
    lines+=[" · ".join(f"{GRADES[k]} {totals[k]}개" for k in ("S","F","H","E"))+". [문항별 실제 답변과 실패 단계](remaining.md) · [정답 포함 전체 문항과 세 구성 응답](items.md)","","## 측정 조건","",
            "기존 앱 35a690f, 수정된 앱 6c4a529, 독립 문항·측정기 5bc1d58. 각 질문은 새 브라우저 컨텍스트에서 1회 제출하고, 파일 질문은 가상 엑셀을 먼저 업로드했다. 첫 시도의 오류도 정확도 분모에 넣었으며 시간 통계는 완료된 요청 기준이다. 두 로컬 앱과 팀원 서비스의 측정은 순차 실행했다. 학습 가중치나 정답에 맞춘 대기시간은 변경하지 않았다. 인터뷰는 원자료로 검색한다. 제품은 평가 문항 ID로 답을 찾거나 교수·신규 정답지를 읽지 않는다. 단순 표 조회는 원문 값과 대조했고, 같은 질문·같은 답변은 기존 판독을 재사용했다. 나머지는 서비스 이름을 가리고 Codex가 원자료와 대조했다. 별도 사람 채점은 수행하지 않았다. 온도 0.3으로 작성하는 27B 응답은 재실행마다 달라질 수 있다.","",
            "저장된 최초 응답으로 보고서를 재생성하는 명령은 `python -m evaluation.policy_compare.report`이다. 측정 재현 시 `python -m evaluation.policy_compare.measure --help`에서 두 앱 주소와 수정 전 체크아웃을 지정한다. 같은 결과 파일을 쓰면 이미 제출한 문항을 재제출하지 않는다.","",
            "[최초 시도 묶음과 SHA-256](manifest.json) · [문항별 판독](judgments.json) · [신규 40문항과 근거](../../evaluation/policy_compare/holdout.json)"]
    write("README.md",lines);write("remaining.md",["# 수정 후 완전정답에 미달한 문항","","각 문항을 모든 테스트 종료 후 판독했다. 자료로 확정할 수 없는 항목은 사람 검토로 구분했다. 부분정답에는 추가 설명에서 드러난 사실 오류도 포함된다.","",*residual])
    write("items.md",["# 문항별 정답과 최초 화면 응답","",*all_items]);dump(OUT/"judgments.json",js)
    print(json.dumps(totals,ensure_ascii=False))

if __name__=="__main__":main()

"""Compare the paired, serial browser runs and expose the individual case logs."""
import argparse

from evaluation.student_field.assess import loadrun
from evaluation.student_field.report import seconds, write_report
from evaluation.student_field.teacher import OUT, ROOT, read


def metrics(tag, bank):
    qs, rows = loadrun(tag, bank)
    summary = read(OUT / f"{tag}-summary.json")
    data = list(rows.values())
    return dict(tag=tag, bank=bank, grade=summary["grades"], time=summary["latency"],
                n=len(qs), cases={q["id"]: q for q in qs}, audit=summary,
                gf=read(OUT / f"{tag}-judgments.json"),
                fallback=sum("intent" in (r.get("terminal") or {}).get("trace", {}) for r in data),
                slow5=sum((r.get("first_text_ms") or 0) >= 5000 for r in data),
                slow10=sum((r.get("total_client_ms") or 0) >= 10000 for r in data))


def summarize(final):
    banks = [("630","legacy630","기존 630"),("500","solo-independent500","새 500"),
             ("diagnostic","solo-diagnostic","진단 32"),("transfer","solo-transfer","유보 24"),("confirm","solo-confirm16","추가 16"),("scope","solo-boundary8","공개·개인 경계 8")]
    runs = {}
    versions=[("solo-base","이전"),("solo-v1","1차 개선")]
    if final!="solo-v2":versions.append(("solo-v2","2차 개선"))
    if final not in ("solo-v2","solo-v3"):versions.append(("solo-v3","3차 개선"))
    if final=="solo-v5":versions.append(("solo-v4","4차 개선"))
    versions.append((final,"최종"))
    lines = ["# 1인 사용자 정확도와 스트리밍 응답 시간", "",
             "같은 Edge 브라우저에서 한 번에 하나의 요청만 보냈다. 한 문항의 채점 대상은 첫 응답 한 번이다. 실제로 화면에 표시된 첫 본문 글자와 완료 시각을 측정했다. 파일 업로드와 후속 본문 시간은 서로 독립적으로 기록했다.", "",
             "| 평가 | 버전 | 완전정답 | 부분 | 오답 | 오류 | 첫 글자 중앙값 / P95 | 완료 중앙값 / P95 | 첫 글자 ≥5초 / 완료 ≥10초 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    metadata=read(OUT/(final+"-500-run.json"))
    baseline=read(OUT/"solo-base-500-run.json")
    lines[4:4]=[f"이전 제품 커밋 `{baseline['product'][:12]}`, 최종 제품 커밋 `{metadata['product'][:12]}`. 연구실 RTX A6000의 Qwen 27B를 로드한 상태에서 로컬 UI에 한 요청씩 제출했다. 간단한 표 질의에는 검증한 행·열을 즉시 반환한다. [실험 설정과 모델 식별값](../student-field/{final}-500-run.json).",""]
    for suffix, bank, label in banks:
        for version, name in versions:
            tag = f"{version}-{suffix}"
            if suffix=="scope" and version!=final:continue
            if suffix=="confirm" and version not in ("solo-v4",final):continue
            if suffix=="transfer" and version not in ("solo-base","solo-v3","solo-v4",final):
                continue
            m = runs[version,suffix] = metrics(tag,bank)
            g,t = m["grade"],m["time"]
            link = f"../student-field/{tag}-items.md"
            lines.append(f"| [{label}]({link}) | {name} | {g.get('P',0)}/{m['n']} | {g.get('S',0)} | "
                         f"{g.get('F',0)} | {g.get('E',0)} | {seconds(t['first_median'])} / {seconds(t['first_p95'])} | "
                         f"{seconds(t['done_median'])} / {seconds(t['done_p95'])} | {m['slow5']} / {m['slow10']} |")
    baseline500=runs["solo-base","500"];final500=runs[final,"500"]
    profile=final500["time"]
    lines[2:2]=[f"새 500문항은 이전 {baseline500['grade'].get('P',0)}/500에서 최종 재시험 {final500['grade'].get('P',0)}/500이 됐다. 최종 브라우저 첫 글자 P95는 {profile['first_p95']:.1f}ms, 완료 P95는 {profile['done_p95']:.1f}ms였다. 추가 24문항과 16문항의 최초 성적은 각각 17/24와 15/16이다. 각 묶음의 첫 기록은 아래에 보존했다.",""]
    lines += ["", "## 새 500문항의 해석", "",
              "질문·정답·파일 참조를 먼저 고정했다. 직접 작성한 학생형 상황 56개와, 서로 다른 과목·수치·파일을 대입해 12가지 판단을 시험한 444개(유형별 37개)로 구성했다. 질문은 모두 합성했다. 같은 규정을 사용하는 사례가 여러 묶음에 있으므로 이 비율은 설계한 상황에서의 정답률이다.",
              "", "최초 500문항을 1차 개선본까지 유보했고, 최종 버전은 500문항의 결과를 본 뒤 보완했다. 추가 24문항은 보완 전 고정하고 3차 개선본에서 처음 제출했다. 17개 완전정답, 5개 부분정답, 2개 오답이었다. 이후 이전 고정본과 후속 버전에 같은 순서로 제출했다. 4차 개선본을 고정한 뒤 독립 16문항을 새로 작성했고 첫 시도에 15개를 맞혔다. 공개 과목표에 대한 친구의 말을 인용한 1문항을 개인정보 조회로 잘못 거절했다. 마지막 제품을 고정한 뒤 공개 과목 문의 4개 및 타인 기록 요청 4개를 새로 작성해 검증했다. [500문항](../../evaluation/student_field/solo-independent500.json) · [24문항](../../evaluation/student_field/solo-transfer.json) · [16문항](../../evaluation/student_field/solo-confirm16.json) · [경계 검증 8문항](../../evaluation/student_field/solo-boundary8.json).",
              "", "| 그룹 | 문항 수 | 이전 정답 | 1차 정답 | 최종 정답 |", "|---|---:|---:|---:|---:|"]
    source=read(OUT/"solo-independent500-source.json")
    overlap=read(ROOT/"reports/solo/question-overlap.json")
    lines[-2:-2]=[f"PDF 표·쪽수 대조는 {source['total']:,}건이며 차이는 {len(source['differences'])}건이었다. 기존 평가 파일의 서로 다른 질문 {overlap['previous_unique']:,}개와 정규화된 완전 일치 {overlap['normalized_duplicates']}개였다. [원문 대조 기록](../student-field/solo-independent500-source.json) · [질문 중복 점검](question-overlap.json).",""]
    cases = runs[final,"500"]["cases"]
    for group in sorted({q["group"] for q in cases.values()}):
        ids=[i for i,q in cases.items() if q["group"]==group]
        counts=[sum(runs[v,"500"]["gf"][i]["grade"]=="P" for i in ids) for v in ("solo-base","solo-v1",final)]
        lines.append("| "+ " | ".join(map(str,[group,len(ids),*counts]))+" |")
    lines += ["", "## 새 500문항의 응답 경로", "",
              "LLM이 의도를 생성한 경로와 근거 행·수식을 직접 조회해 답한 경로를 모두 포함한다. 첫 글자 시간은 브라우저의 본문 기준이다. 서버 단계 시간은 느린 각 문항의 원문 보고서에서 확인할 수 있다.", "",
              "| 버전 | 27B 의도 또는 생성 경로 | 첫 글자 5초 이상 | 완료 10초 이상 |",
              "|---|---:|---:|---:|"]
    for v,name in versions:
        m=runs[v,"500"]
        lines.append(f"| {name} | {m['fallback']} | {m['slow5']} | {m['slow10']} |")
    lines += ["","## 수정한 원인","",
              "- 과목표에는 값이 있었지만 두 과목의 공통 학기를 생성 모델이 추측하거나, 실기만 묻는 질문에 전체 수업시수를 비교했다. 두 행의 편성학기 교집합과 요청한 시수 열을 직접 계산하도록 고쳤다.",
              "- 성적표에서 과목 조회, 졸업요건 집계, 미래 이수 가정이 같은 경로로 처리됐다. 확인된 행과 제외·보류 행을 구별하고, 가정은 사본에서 다시 계산한다. 0학점 필수과목도 누락 여부를 별도로 확인한다.",
              "- 반복 답변에서 부족한 학점이 누락되던 문제를 수정했다. 영문명과 담당 교수를 함께 물으면 표에 있는 영문명과 그 학기 강의계획서가 필요한 정보를 함께 안내한다.",
              "- 2차 측정에서 오래 걸린 대학영어 면제, 졸업 총학점, 경과조치, 전공필수 대체 문의는 해당 PDF 행·조교 규정을 직접 조회하도록 바꿨다. 규정 답변에는 조회한 근거를 연결한다.",
              "- 유보 24문항에서 사용자가 업로드를 다시 언급하지 않자 표시된 수강중·누락 판정을 놓쳤다. 활성 성적표가 있을 때 표시된 상태를 참조하고, 봄·가을 과목 선택, 개인 목표 학점과 주당 시수 계산을 끝까지 수행하도록 보완했다.",
              "- 16문항에서 발견한 과잉 거절을 고쳤다. 친구를 언급해도 공개 과목표 질문에는 원문으로 답하고, 타인 기록을 요청하면 현재 업로드한 본인 성적표도 사용하지 않는다.",
              "", "## 성적표 파일과 개인 상담","",
              "| 묶음 | 파일 제출 횟수 | 다른 파일 수 | 독립 정답과 엔진 일치 | 이어진 상담 완전정답 | 업로드 중앙값 |",
              "|---|---:|---:|---:|---:|---:|"]
    for suffix,bank,label in banks:
        m=runs[final,suffix];s=m["audit"]
        f={q["fixture"] for q in m["cases"].values() if q.get("fixture")}
        lines.append(f"| {label} | {s['file_uploads']} | {len(f) if f else '—'} | {s['file_engine_exact']} | {s['file_chat_exact']} | {seconds(s['file_median_ms'])} |")
    lines+=["",f"[최종 500문항 전체 질문·응답 및 브라우저 시간](../student-field/{final}-500.jsonl) · [첫 유보 24문항의 문항별 원인](../student-field/solo-v3-transfer-items.md) · [첫 유보 16문항의 문항별 원인](../student-field/solo-v4-confirm-items.md)."]
    repeat=metrics(final+"-repeat","solo-repeat6")
    lines+=["",f"부족분이 사라졌던 두 문항을 같은 서버에 각각 세 번 다시 보냈다. 부족 1학점이 유지된 횟수는 {repeat['grade'].get('P',0)}/6회다. [반복 응답 기록](../student-field/{final}-repeat.jsonl)."]
    lines+=["","각 평가 링크에는 오답·부분정답·지연 건의 질문, 실제 답변, 원자료 정답, 진단 단계 및 시간이 있다. [전체 질의·답변 기록](../qa-history/README.md)에는 정답 문항도 포함한다. 최초 기록을 보존해 재시도 결과로 덮어쓰지 않았다.", ""]
    out=ROOT/"reports/solo/README.md";out.parent.mkdir(exist_ok=True,parents=True)
    write_report(out,lines)
    return out


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("final",default="solo-v5",nargs="?")
    print(summarize(p.parse_args().final))

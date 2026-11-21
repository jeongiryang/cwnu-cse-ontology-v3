"""Compare a new live hybrid run to the frozen planner and writer reference runs."""
import hashlib
import gzip
import json
from collections import Counter, defaultdict

from report import GRADES, GROUPS, HERE, OUT, duration, evidence, literal, pct, read, rub_text, save, stats, trace

DEST = OUT / "three-way"
MODELS = {
    "control": "① 27B 단독",
    "hybrid": "② 27B 추론 + 4B 출력",
    "roles": "③ 기존 4B 분담",
}
Q27 = "qwen3.8:27b-q4_K_M"
Q4 = "Qwen/Qwen3.5-4B"
GEMMA = "neo4j/text-to-cypher-Gemma-3-4B-Instruct-2025.04.0"
EXPECTED_MODELS = {
    "control": (Q27, Q27, Q27),
    "hybrid": (Q27, Q27, Q4),
    "roles": (Q4, GEMMA, Q4),
}


def load_capture(model, mode, protocol, cases_hash):
    folder = DEST if model == "hybrid" else OUT
    path = folder / f"{model}-{mode}.jsonl"
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    header = lines[0]
    expected = protocol["order"] if mode == "single" else [
        f"{rep}/{con}/{case}" for rep in (1, 2, 3) for con in (1, 4) for case in protocol["panel"]
    ]
    assert header["model"] == model and header["mode"] == mode and header["sha256"] == cases_hash
    assert tuple(header["models"][name] for name in ("intent", "cypher", "answer")) == EXPECTED_MODELS[model]
    starts = [v["key"] for v in lines if v.get("event") == "start"]
    outcomes = [v for v in lines if v.get("event") == "result"]
    rows = {v["key"]: v for v in outcomes}
    assert set(starts) == set(rows) == set(expected) and len(starts) == len(outcomes) == len(expected)
    if mode == "single":
        assert starts == expected
    for v in outcomes:
        if v["outcome"] == "done":
            assert v["wire_matches_ui"] and v["chunks"] > 0 and 0 < v["first_text_ms"] <= v["total_client_ms"]
    return rows


def pagelinks(case):
    return " · ".join(f"[PDF {p}쪽](../../../../sources/curriculum-2026.pdf#page={p})" for p in case["pages"])


def evidence_body(result, nodes):
    """Reproduce the exact evidence text sent by the frozen curriculum.chat.answer."""
    record = trace(result)
    document = record["intent"]["route"] == "document"
    available = 21500
    lines = []
    for item in record["evidence"]:
        node = nodes[item["id"]]
        assert node["excerpt_page"] == item["page"] and available > 0
        allowance = available if document and node.get("kind", "원문") == "원문" else min(900, available)
        entry = f"[발췌 {item['page']}쪽] {node['text'][:allowance]}"
        lines.append(entry)
        available -= len(entry)
    return "\n".join(lines) or "(해당되는 근거 없음)"


def context_digest(result, nodes):
    if "evidence" not in trace(result):
        return None
    return hashlib.sha256(evidence_body(result,nodes).encode("utf-8")).hexdigest()


def timing_text(r):
    return f"첫 본문 {duration(r,'first_text_ms')} · 완료 {duration(r,'total_client_ms')}"


def write_items(cases, rows, marks):
    manifest = []
    issues = ["# 혼합 구성의 오답·부분 정답·사람 검토", "",
              "각 문항 링크에서 질문, 정답 근거, 세 구성의 실제 답변과 시간을 확인할 수 있다.", "",
              "| 문항 | 혼합 구성 판정 | 판정 이유 |", "|---|---|---|"]
    notes = read(OUT / "source-discrepancies.json")
    (DEST / "items").mkdir(exist_ok=True)
    for group, slug in GROUPS.items():
        subset = [q for q in cases if q["group"] == group]
        for start in range(0, len(subset), 45):
            block = subset[start:start + 45]
            file = f"{slug}-{start//45+1}.md"
            manifest.append(f"- [{group} {start+1}–{start+len(block)}](items/{file})")
            doc = [f"# {group} {start+1}–{start+len(block)}", ""]
            for case in block:
                k = case["id"]
                src = case["source"]
                if group == "교수":src += " · [교수 원답](../../../../evaluation/professor-public-dev.yaml)"
                if group == "조교":src += " · [인터뷰 원답](../../../../evaluation/questions.json)"
                if case.get("fixture"):src += " · [샘플 성적표](../../excel.md)"
                doc.extend([f"## {k}", "", case["question"], "", src+" · "+pagelinks(case) if case["pages"] else src, "",
                            literal(notes.get(case["family"], {}).get("source") or rub_text(case)), ""])
                if case.get("ambiguity"):doc.extend([case["ambiguity"], ""])
                for m, label in MODELS.items():
                    v = rows[m][k]; j = marks[k][m]
                    doc.extend([f"**{label} · {GRADES[j['grade']]}**", "", literal(v["text"] or "표시된 답변 없음"), "",
                                j["reason"], "", timing_text(v)+" · 전달된 근거 쪽 "+evidence(v), ""])
                h = marks[k]["hybrid"]
                if h["grade"] != "P":
                    reason = h["reason"].replace("|", "／").replace("\n", " ")
                    issues.append(f"| [{k}](items/{file}#{k.lower()}) | {GRADES[h['grade']]} | {reason} |")
            save(DEST / "items" / file, doc)
    save(DEST / "issues.md", issues)
    return manifest


def main():
    cases = read(HERE / "cases.json")
    protocol = read(HERE / "protocol.json")
    digest = hashlib.sha256((HERE / "cases.json").read_bytes()).hexdigest()
    rows = {m: load_capture(m,"single",protocol,digest) for m in MODELS}
    panels = {m: load_capture(m,"panel",protocol,digest) for m in MODELS}
    marks = read(OUT / "judgments.json")
    hybrid = read(DEST / "judgments.json")
    assert set(marks) == set(hybrid) == set(protocol["order"])
    for k, mark in hybrid.items():
        marks[k]["hybrid"] = mark
    with gzip.open(HERE.parents[1]/"data/curriculum.json.gz","rt",encoding="utf-8") as f:
        nodes = {n["id"]: n["properties"] for n in json.load(f)["nodes"]}
    hashes = {k: {m: context_digest(rows[m][k],nodes) for m in MODELS} for k in marks}
    (DEST/"evidence-hashes.json").write_text(json.dumps(hashes,indent=2)+"\n",encoding="utf-8")
    summary = ["# 같은 630문항의 세 구성 비교", "",
               "①은 11월 2일 시연 Qwen 3.8 27B가 세 단계를 담당한다. ②는 같은 27B가 의도 분석과 Cypher 생성을 맡고 GPU 3의 Qwen3.5-4B가 한국어 답변을 작성한다. ③은 기존 분담 구성으로 Qwen3.5-4B가 의도와 한국어 출력을, GPU 2의 Gemma 4B가 Cypher 생성을 맡는다. 27B는 GPU 0에 상주했다.", "",
               "①·③은 이미 기록한 630개 최초 답과 각 48회 반복 실측을 재사용했고 ②만 새로 실행했다. 앱, 그래프, 화면, 질문 파일, 정답 판정 기준, 스트리밍 방식과 문항 순서는 동일하다. 실제 27B 요청 옵션 및 4B 출력 옵션을 각각 원래 구성과 대조했다. 3개 모델 조합은 공유 GPU를 사용했으며 ②의 측정 시간대는 다르다.", "",
               "| 구성 | 정답 | 부분 | 오답 | 사람 검토 | 실행 오류 | 첫 본문 중앙값 / p95 | 완료 중앙값 / p95 |",
               "|---|---:|---:|---:|---:|---:|---:|---:|"]
    by_group = ["# 문항군별 정확도 및 답변 품질", "", "| 문항군 | ① 27B 단독 | ② 혼합 | ③ 기존 4B |", "|---|---:|---:|---:|"]
    timing = ["# 응답 시간과 단계별 실측", "", "단위는 초이며 각 칸은 중앙값 / 95백분위다. 첫 본문은 브라우저에 보인 첫 텍스트, 완료는 응답 완료가 화면에 반영된 시점이다. 업로드 시간은 별도다.", "",
              "| 구성 | 조건 | 완료/시도 | 첫 본문 | 완료 |","|---|---|---:|---:|---:|"]
    stages = ["","| 구성 | 의도 분석 | Cypher 생성 | 생성 시도 | 쿼리 오류 | DB 조회 | 작성 시작→첫 조각 | 작성 완료 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    quality = ["","| 구성 | 세 표현 모두 정답 / 180 | 정식 / 180 | 구어 / 180 | 오타 / 180 | 불필요하거나 빗나간 설명 | 자기모순 |",
               "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for m, label in MODELS.items():
        sample = list(rows[m].values())
        valid = [v for v in sample if v["outcome"] == "done"]
        counts = Counter(v[m]["grade"] for v in marks.values())
        first = stats(r["first_text_ms"] for r in valid)
        total = stats(r["total_client_ms"] for r in valid)
        summary.append(f"| {label} | {pct(counts['P'],len(cases))} | {counts['S']} | {counts['F']} | {counts['H']} | {counts['E']} | {first} | {total} |")
        timing.append(f"| {label} | 630문항 단독 | {len(valid)}/{len(sample)} | {first} | {total} |")
        for concurrency in (1,4):
            sample_panel = [v for k,v in panels[m].items() if int(k.split('/')[1]) == concurrency]
            done = [v for v in sample_panel if v["outcome"] == "done"]
            timing.append(f"| {label} | 대표 8문항 동시 {concurrency} × 3회 | {len(done)}/{len(sample_panel)} | {stats(v['first_text_ms'] for v in done)} | {stats(v['total_client_ms'] for v in done)} |")
        ts = [v["terminal"]["timings"] for v in valid]
        def stage(key):
            return stats(t.get(key) for t in ts if key != "cypher_ms" or t.get(key, 0)>0)
        attempts = sum(bool(trace(v).get("query") or trace(v).get("query_error")) for v in sample)
        errors = sum(bool(trace(v).get("query_error")) for v in sample)
        stages.append(f"| {label} | {stage('intent_ms')} | {stage('cypher_ms')} | {attempts} | {errors} | {stage('db_ms')} | {stage('answer_first_ms')} | {stage('answer_ms')} |")
        variants = Counter(); families = defaultdict(list)
        for q in cases:
            if q["variant"] != "기존":
                g = marks[q["id"]][m]["grade"]
                families[q["family"]].append(g)
                if g == "P":variants[q["variant"]] += 1
        flags = Counter(f for v in marks.values() for f in v[m]["flags"])
        quality.append(f"| {label} | {sum(all(g=='P' for g in family) for family in families.values())} | {variants['정식']} | {variants['구어']} | {variants['오타']} | {flags['V']+flags['O']} | {flags['C']} |")
    for g in GROUPS:
        ids = [q["id"] for q in cases if q["group"] == g]
        by_group.append("| "+g+" | "+" | ".join(pct(sum(marks[k][m]["grade"]=="P" for k in ids),len(ids)) for m in MODELS)+" |")
    summary.extend(["","## 출력 모델과 정답 변화", "", "①과 ②는 같은 의도 분석·Cypher 모델을 실시간으로 사용했다. 평가 당시 고정 그래프, 실행 기록의 노드 순서와 본문 길이 제한으로 각 답변에 제공된 근거 문자열을 재구성해 SHA-256을 대조했다. 질문과 작성 지침은 동일하다. 아래는 완전 정답 기준이다. [문항별 근거 해시](evidence-hashes.json)", "",
                    "| ①과 ②의 근거 본문 | 문항 | 둘 다 정답 | ①만 정답 | ②만 정답 | 둘 다 완전 정답에 미달 |",
                    "|---|---:|---:|---:|---:|---:|"])
    for z,title in [(True,"같음"),(False,"다름 또는 근거 기록 없음"),(None,"전체")]:
        keys = [k for k,h in hashes.items() if z is None or (h["control"] is not None and h["control"]==h["hybrid"])==z]
        cnt = Counter((marks[k]["control"]["grade"]=="P",marks[k]["hybrid"]["grade"]=="P") for k in keys)
        summary.append(f"| {title} | {len(keys)} | {cnt[True,True]} | {cnt[True,False]} | {cnt[False,True]} | {cnt[False,False]} |")
    summary.extend(["","[교수 문항의 근거 없는 졸업 확정 요청](items/professor-1.md#common-l7-003)과 [129학점 성적표의 부족분](items/transcript-1.md#x04-c)에서 세 구성의 실제 답을 확인할 수 있다. 혼합 구성에서 첫 응답을 완료하지 못한 2문항은 모델의 8,192토큰 문맥 한도보다 긴 입력을 받았다. 판정에는 실행 오류로 포함하고 응답 시간은 완료된 응답에서 집계했다. [실패 요청의 토큰 수](timing.md)"])
    summary.extend(["","②와 ③은 같은 4B 한국어 작성기를 사용한다. 동일 630문항에서 ②만 완전 정답인 문항은 "+str(sum(v["hybrid"]["grade"]=="P" and v["roles"]["grade"]!="P" for v in marks.values()))+"개, ③만 완전 정답인 문항은 "+str(sum(v["hybrid"]["grade"]!="P" and v["roles"]["grade"]=="P" for v in marks.values()))+"개다.",
                    "","## 엑셀 업로드와 후속 상담","",
                    "| 구성 | 판정표 기대 항목 일치 | 후속 채팅 정답 |","|---|---:|---:|"])
    for m,label in MODELS.items():
        audits = [r["audit"] for r in rows[m].values() if r.get("audit")]
        keys = [q["id"] for q in cases if q.get("fixture")]
        summary.append(f"| {label} | {sum(not a['differences'] for a in audits)}/{len(keys)} | {pct(sum(marks[k][m]['grade']=='P' for k in keys),len(keys))} |")
    summary.extend(["","샘플은 실제 학생 정보가 없는 가상 파일 25개다. 기존 앱과 같이 판정표를 띄운 뒤 같은 화면에서 개인 질문을 보냈다. 채팅에는 질문 문자열만 전달된다. 630개 중 신규 540개는 독립 주제 180개에 정식·구어·오타 표현을 적용했다. 수치는 Codex의 의미 기준 1차 판독이며 부분 정답·사람 검토를 정답 수에 포함하지 않았다.","",
                    "[문항군·품질](quality.md) · [속도·GPU](timing.md) · [혼합 구성 오답 사유](issues.md) · [반복 답변](repeats.md) · [원 실험](../README.md)", "",
                    "## 문항별 세 답변과 정답 근거", "", *write_items(cases,rows,marks)])
    save(DEST/"README.md",summary)
    save(DEST/"quality.md",by_group+quality)
    errors = read(DEST/"writer-errors.json")
    if errors:
        stages.extend(["","## 혼합 구성의 출력 단계 오류","",
                       "실패 원문에 기록된 응답은 HTTP 400이다. 재구성한 요청을 같은 서비스의 토크나이저로만 세어 입력 길이와 출력 예산을 확인했다. 최초 답을 다시 생성하지 않았다.","",
                       "| 문항 | 단일 / 반복 | 입력 토큰 | 요청한 출력 한도 | 모델 문맥 한도 |","|---|---|---:|---:|---:|"])
        for e in errors:
            stages.append(f"| {e['key']} | {e['mode']} | {e['prompt_tokens']} | {e['writer_max_tokens']} | {e['model_context_limit']} |")
    save(DEST/"timing.md",timing+stages+["","Cypher 시간은 실제로 생성한 요청의 분포다. 쿼리 오류가 생겨도 앱이 기본 조회 경로로 응답할 수 있다. 세 구성에서 생성 요청의 수가 다를 수 있다.","","[혼합 시작 환경](lab-start.json) · [혼합 종료 환경](lab-end.json) · [기준 구성 실험 환경](../timing.md)"])


if __name__ == "__main__":
    main()

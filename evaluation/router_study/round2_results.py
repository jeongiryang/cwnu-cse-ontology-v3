"""Join blind factual and source decisions to immutable per-arm streaming receipts."""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
import json
import math
from pathlib import Path
from statistics import median

from curriculum.answer_claims import teaching_hours_match
from curriculum.field_labels import FIELDS
from evaluation.student_monitor import compact, matches_term
from evaluation.router_study.round2_prepare import load


def pct95(values):
    return sorted(values)[math.ceil(len(values) * .95)-1] if values else None


def times(values):
    return {"n":len(values), "median":median(values) if values else None, "p95":pct95(values)}


def golden_columns(case, answer):
    text = compact(answer)
    missing = []
    claimed = {}
    for k, v in case.get("source", {}).items():
        if k in ("theory_hours", "practical_hours"):
            claimed["이론시수" if k == "theory_hours" else "실기시수"] = float(v)
            continue
        if k in ("year", "term", "credits"):
            unit = {"year":"학년", "term":"학기", "credits":"학점"}[k]
            n = str(int(v)) if float(v).is_integer() else str(v)
            yes = matches_term(n+unit, text) or (k == "term" and str(v) + "학기" in text)
        elif k == "category":
            s = compact(str(v))
            yes = s in text or {"전공필수":"전필","전공선택":"전선"}.get(s, s) in text
        else:
            yes = compact(str(v)) in text
        if not yes:
            missing.append(k)
    if claimed and not teaching_hours_match(claimed, answer, case.get("title","")):
        missing.extend(k for k in case["source"] if k in ("theory_hours", "practical_hours"))
    return missing


def retry_observations(obj):
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "retry_ms" and isinstance(v, (int,float)):
                found.append(v)
            else:
                found.extend(retry_observations(v))
    elif isinstance(obj, list):
        for v in obj:
            found.extend(retry_observations(v))
    return found


def exact_p(left, right):
    n = left + right
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n,k) for k in range(min(left, right)+1)) / 2**n)


def aggregate(rows):
    result = {}
    for arm in dict.fromkeys(r["arm"] for r in rows):
        selected = [r for r in rows if r["arm"] == arm]
        out = {k:sum(bool(r[k]) for r in selected) for k in
               ("correct","answer","intent","source","called","applied","fallback","error")}
        out["n"] = len(selected)
        for field in ("first_s","done_s"):
            out[field] = times([r[field] for r in selected if r[field] is not None])
        retries = [v for r in selected for v in r["writer_retry_ms"]]
        out["writer_retry_ms"] = times(retries)
        out["field_ms"] = times([r["field_ms"] for r in selected if r["field_ms"] is not None])
        out["reasons"] = dict(Counter(r["stage"] for r in selected if not r["correct"]))
        result[arm] = out
    return result


def run(root, strict):
    bank = {c["id"]:c for c in load(root / "sealed/heldout.json")}
    raw = [json.loads(l) for l in (root / "results/first-answers.jsonl").read_text(encoding="utf8").splitlines()]
    modes=load(root / "results/started.json").get("arms",["distilled","basic","none"])
    expected={(key,mode) for key in bank for mode in modes}
    assert len(raw)==len(expected) and {(r["id"],r["arm"]) for r in raw}==expected
    directory = root / "review"
    mappings = load(directory / "id-map.json")
    judgements = {i["id"]:i for x in map(json.loads,(directory/"judgments.jsonl").read_text(encoding="utf8").splitlines())
                  for i in x["items"]}
    path = directory/"adjudications.json"
    overrides = load(path) if path.is_file() else {}
    results = []
    alarms = []
    for r in raw:
        c = bank[r["id"]]
        ref = mappings[c["id"]+"|"+r["arm"]]
        short = ref["key"][:12]
        verdict = dict(judgements.get(short, {"answer":False, "intent":False,"source":False,"stage":"미확정","reason":"별도 검토 필요"}))
        if short not in judgements and short not in overrides:
            alarms.append([c["id"],r["arm"],"채점 누락"])
        if short in overrides:
            verdict.update({k:overrides[short][k] for k in ("answer","intent","source","stage","reason") if k in overrides[short]})
        auto = golden_columns(c, r["answer"])
        exact_source = c.get("source_id") and not any("과목 행" in x or "쪽수 불일치" in x for x in ref["locks"])
        if c.get("source") and short not in overrides:
            if auto and verdict["answer"]:
                alarms.append([c["id"],r["arm"],"독립 항목 검사 확인 " + str(auto)])
            if not exact_source and verdict["source"]:
                alarms.append([c["id"],r["arm"],"대체 출처 확인"])
        if r["error"]:
            verdict.update(answer=False, source=False, stage="전송·생성", reason=r["error"])
        if any("원장의 판정 불일치" in x for x in ref["locks"]):
            verdict.update(answer=False,stage="성적표 계산",reason="동일 양식의 계산 결과가 독립 기준과 다름")
        tr = r["trace"]
        field = tr.get("field_planner") or {}
        actual = (tr.get("intent") or {}).get("fields", []) or tr.get("fields") or []
        correct = bool(verdict["answer"] and verdict["source"] and not r["error"])
        if not correct and (not verdict["reason"].strip() or verdict["stage"] == "정상"):
            alarms.append([c["id"],r["arm"],"누락된 실패 사유"])
        rec = dict(id=r["id"],arm=r["arm"],position=r["position"],order=r["order"],question=c["question"],gold=c["reference"],category=c["category"],
                   expected_fields=list(c.get("source",{})),actual_fields=actual,field_label=field.get("label"),
                   called=bool(field),applied=bool(field.get("applied")),fallback=bool(field.get("fallback")),
                   target=c["target"],source_id=c.get("source_id"),source_row_in_trace=not bool(c.get("source_id")) or
                       any(e.get("id")==c["source_id"] for e in tr.get("evidence",[])),
                   field_set_covered=bool(c.get("source")) and set(c["source"])<=set(actual),
                   code=c.get("entity"),title=c.get("title"),fixture=c.get("fixture"),returned=r["answer"],sources=r["sources"],
                   source_ids=[e.get("id") for e in tr.get("evidence",[])],routes=tr.get("routes",[]),
                   field_ms=r["timings"].get("field_planner_ms"),writer_retry_ms=retry_observations(tr.get("writer",{})),
                   request_id=r["request_id"],grade_key=short,correct=correct,reason=verdict["reason"],
                   stage=verdict["stage"],answer=verdict["answer"],intent=verdict["intent"],source=verdict["source"],
                   error=r["error"],first_s=r["first_s"],done_s=r["done_s"],source_locks=ref["locks"],column_check=auto)
        results.append(rec)
    arms_by_id=defaultdict(dict)
    for r in results:
        arms_by_id[r["id"]][r["arm"]]=r
    for case, arms in arms_by_id.items():
        for a,b in combinations(arms.values(),2):
            if compact(a["returned"])==compact(b["returned"]) and a["answer"]!=b["answer"]:
                alarms.append([case,a["arm"]+"/"+b["arm"],"동일 답변 채점 불일치"])
    if strict and alarms:
        raise ValueError(f"{len(alarms)} unresolved review checks")
    called_ids = {k for k,v in arms_by_id.items() if all(v[a]["called"] for a in modes if a!="none")}
    applied_ids = {k for k,v in arms_by_id.items() if any(v[a]["applied"] for a in modes if a!="none")}
    pairs = {}
    for a,b in combinations(modes,2):
        wins = [k for k,v in arms_by_id.items() if v[a]["correct"] and not v[b]["correct"]]
        losses = [k for k,v in arms_by_id.items() if v[b]["correct"] and not v[a]["correct"]]
        pairs[a+"-"+b] = {"wins":wins,"losses":losses,"paired_exact_p":exact_p(len(wins),len(losses))}
    output = {"overall":aggregate(results),
              "common_called":aggregate([r for r in results if r["id"] in called_ids]),
              "applied_union":aggregate([r for r in results if r["id"] in applied_ids]),
              "catalogue":aggregate([r for r in results if r["source_id"]]),
              "workbooks":aggregate([r for r in results if r["fixture"]]),
              "first_position":aggregate([r for r in results if r["order"]==1]),
              "paired":pairs, "catalogue_failures":{}, "structured_intent":{}, "categories":{}, "alarms":alarms}
    for arm in modes:
        rows = [r for r in results if r["arm"]==arm and r["source_id"]]
        indicated = [r for r in rows if r["called"]]
        failures = Counter()
        for row in rows:
            if row["correct"]:
                continue
            if row["error"]:
                failures["전송·생성 실패"] += 1
            elif not row["source_row_in_trace"]:
                failures["정답 행이 최종 근거에서 빠짐"] += 1
            elif row["answer"] and not row["source"]:
                failures["답변은 맞고 인용 불충분"] += 1
            elif row["actual_fields"] and not row["field_set_covered"]:
                failures["정답 행은 도달했으나 조회 열 일부 누락"] += 1
            else:
                failures["정답 행 도달 후 작성·검증 또는 열 선택 추가 확인"] += 1
        output["catalogue_failures"][arm] = dict(failures)
        output["structured_intent"][arm]={"n":len(rows),"correct_row":sum(r["source_row_in_trace"] for r in rows),
              "fields_cover_request":sum(r["field_set_covered"] for r in rows),
              "exact_label_on_called":sum(r["target"]==r["field_label"] for r in indicated),"called":len(indicated)}
    for cat in sorted({r["category"] for r in results}):
        output["categories"][cat]=aggregate([r for r in results if r["category"]==cat])
    suffix="final" if strict else "draft"
    (directory/(suffix+"-metrics.json")).write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf8")
    with (directory/(suffix+"-decisions.jsonl")).open("w",encoding="utf8") as f:
        for r in results:f.write(json.dumps(r,ensure_ascii=False)+"\n")
    print({k:(v["correct"],v["answer"],v["intent"],v["source"]) for k,v in output["overall"].items()}, "manual flags",len(alarms))


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("round",type=Path)
    p.add_argument("--final",action="store_true")
    a=p.parse_args()
    run(a.round,a.final)

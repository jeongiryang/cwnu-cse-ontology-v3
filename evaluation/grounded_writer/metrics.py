"""Paired accuracy, wire latency and workbook integrity for the sealed historical replay."""
from collections import Counter
from math import ceil
from statistics import median

from evaluation.history_replay.replay import compare_sheet
from evaluation.student_field.fixture_errata import apply as correct_sheet_key


def distribution(rows, field):
    values=sorted(r[field] for r in rows if r.get("done") and r.get(field) is not None)
    if not values:return {"n":0,"median":None,"p95":None}
    return {"n":len(values),"median":median(values),"p95":values[ceil(.95*len(values))-1]}


def verify_inputs(base, candidate):
    if len(base)!=len(candidate):raise ValueError("Different question counts")
    for old,new in zip(base,candidate):
        for key in ("key","id","question","primer","fixture"):
            if old[key]!=new[key]:raise ValueError(f"Changed question or context: {old['id']} {key}")
        if old["primer"] and not new.get("prior",{}).get("done"):raise ValueError(f"Missing initial question: {old['id']}")
    if len({x["key"] for x in candidate})!=len(candidate):raise ValueError("Duplicate condition")


def verify_sheets(source, baseline, books):
    if len(source) != len(baseline) or len(source) != len(books):
        raise ValueError("Different number of workbook submissions")
    baseline = {r["id"]: r for r in baseline}
    if set(source) != set(baseline) or set(source) != {r["id"] for r in books}:
        raise ValueError("Workbook set changed")
    out = {}
    for r in books:
        key = r["id"]
        old = baseline[key]
        for field in ("sha256", "form"):
            if not r[field] == old[field] == source[key][field]:
                raise ValueError(f"Workbook input changed in {key}: {field}")
        differences=compare_sheet(source[key],r["actual"])
        checked=correct_sheet_key({"audit":{"fixture":key,"differences":differences}})["audit"]
        # The public audit result now includes query provenance alongside its academic decision.
        old_decision={k:v for k,v in old["actual"].items() if k!="audit_trace"}
        decision={k:v for k,v in r["actual"].items() if k!="audit_trace"}
        out[key]={"status":r["actual"]["status"],"matches_full_baseline":decision==old_decision,
                  "key_differences":checked["differences"],"rules":len(r["actual"]["rules"])}
    return out


def summarize(base, candidate, judgments):
    verify_inputs(base,candidate)
    if set(judgments)!={x["key"] for x in candidate}:raise ValueError("Missing judgments")
    for item in candidate:
        if item.get("done") and not ((item.get("writer") or {}).get("source")=="model_stream" and item["writer"].get("chunks",0)>0):
            raise ValueError(f"Unverified writer in {item['id']}")
    prior_composition={}
    for label,already_generated in (("공개판 LLM 작성",True),("공개판 코드 작성",False)):
        pairs=[(old,new) for old,new in zip(base,candidate) if ("parameterized" in old["routes"])==already_generated]
        if not pairs:continue
        before,after=zip(*pairs)
        prior_composition[label]={"count":len(pairs),"candidate_full":sum(judgments[r["key"]]["grade"]=="P" for r in after),
                                 "public":{f:distribution(before,f) for f in ("first_s","done_s")},
                                 "candidate":{f:distribution(after,f) for f in ("first_s","done_s")}}
    phases={}
    for field in ("intent_ms","cypher_ms","db_ms","answer_first_ms","answer_ms","model_queue_ms"):
        observed=[{field:r["timings"][field],"done":True} for r in candidate if r.get("done") and field in r.get("timings",{})]
        phases[field]=distribution(observed,field)
    writers=Counter((r.get("writer") or {}).get("model") for r in candidate if r.get("done"))
    return {"server_stages_ms":phases,"writer_models":dict(writers),"conditions":len(candidate),"complete":dict(Counter(judgments[r["key"]]["grade"] for r in candidate)),
            "public_generation_path":prior_composition,
            "baseline":{f:distribution(base,f) for f in ("first_s","done_s")},
            "candidate":{f:distribution(candidate,f) for f in ("first_s","done_s")},
            "generated":sum(r.get("writer",{}).get("chunks",0)>0 for r in candidate if r.get("writer")),
            "fixtures":sum(bool(r["fixture"]) for r in candidate),"primers":sum(bool(r["primer"]) for r in candidate),
            "expired_fixture_refreshes":sum(bool(r.get("refreshed_expired_file")) for r in candidate),
            "primer_anchor_matches_baseline":sum(
                old["prior"].get("followup_anchor") == r["prior"].get("followup_anchor")
                for old, r in zip(base, candidate) if r["primer"]),
            }

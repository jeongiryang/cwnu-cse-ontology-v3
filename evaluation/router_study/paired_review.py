"""Reuse a blind verdict only for identical question, answer, cited graph rows and scoring contract."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from .round2_prepare import load
from .round2_review import RUBRIC, packets, review, signature


def observations(root):
    mapping = load(root / "review/id-map.json")
    result = defaultdict(set)
    by_case = defaultdict(set)
    with (root / "results/first-answers.jsonl").open(encoding="utf8") as raw:
        for line in raw:
            row = json.loads(line)
            link = mapping[row["id"] + "|" + row["arm"]]
            key = link["key"]
            ids = sorted((item["id"], item.get("page")) for item in row["trace"].get("evidence", []))
            projection = {"lock": sorted(link["locks"]), "graph_rows": ids,
                          "sources": row["sources"], "upload": row.get("upload")}
            result[key].add(signature(projection))
            by_case[row["id"]].add(key)
    return result, by_case


def seed_unchanged(current, previous):
    expected = previous / "review"
    out = current / "review"
    if (current / "sealed/heldout.json").read_bytes() != (previous / "sealed/heldout.json").read_bytes():
        raise ValueError("The paired study must use the same sealed questions and reference criteria")
    old_packets = {row["case"]:row for row in load(expected / "blinded.json")}
    old_observed, old_cases = observations(previous)
    observed, cases = observations(current)
    old_grades = {row["case"]:row for row in map(json.loads, (expected / "judgments.jsonl").read_text(encoding="utf8").splitlines())}
    current_packets = load(out / "blinded.json")
    hashes = {key[:12]:key for keys in cases.values() for key in keys}
    old_hashes = {key[:12]:key for keys in old_cases.values() for key in keys}
    if len(set().union(*cases.values())) != len(hashes) or len(set().union(*old_cases.values())) != len(old_hashes):
        raise ValueError("Ambiguous shortened answer fingerprint")
    safe = {short for short,key in hashes.items() if old_hashes.get(short)==key and observed[key]==old_observed[key]}
    prior = {}
    ambiguous = set()
    with (expected / "final-decisions.jsonl").open(encoding="utf8") as stream:
        for line in stream:
            decision = json.loads(line)
            short = decision["grade_key"]
            verdict = {k:decision[k] for k in ("answer","source","intent","stage","reason")}
            if short in prior and prior[short] != verdict:
                ambiguous.add(short)
            prior[short] = verdict
    safe -= ambiguous
    # Reuse the whole comparison prompt, including all of its variants, or send it through blind review again.
    ledger = out / "judgments.jsonl"
    already = {row["case"] for row in map(json.loads, ledger.read_text(encoding="utf8").splitlines())} if ledger.exists() else set()
    seed = []
    for packet in current_packets:
        case = packet["case"]
        old = old_grades.get(case, {})
        want = {v["id"] for v in packet["variants"]}
        if (packet == old_packets.get(case) and old.get("rubric_sha256") == signature(RUBRIC)
                and want == {x["id"] for x in old.get("items", [])} and want <= safe):
            seed.append(case)
            if case not in already:
                with ledger.open("a",encoding="utf8") as stream:
                    stream.write(json.dumps({**old,"exact_prior_case":case},ensure_ascii=False)+"\n")
    eligible = {k:v for k,v in prior.items() if k in safe}
    target = out / "adjudications.json"
    if target.exists():eligible.update(load(target))
    target.write_text(json.dumps(eligible,ensure_ascii=False,indent=2,sort_keys=True),encoding="utf8")
    (out/"unchanged.json").write_text(json.dumps({"identical_full_cases":seed,"identical_answer_fingerprints":len(safe),
                                                  "prior_verdict_fingerprints":len(set(eligible)&safe)},indent=2),encoding="utf8")
    return len(seed)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("round",type=Path)
    parser.add_argument("previous",type=Path)
    parser.add_argument("repo",type=Path)
    parser.add_argument("--url",required=True)
    args=parser.parse_args()
    out=packets(args.round,args.repo)
    print("Identical blind question packets:",seed_unchanged(args.round,args.previous),flush=True)
    review(out,args.url)

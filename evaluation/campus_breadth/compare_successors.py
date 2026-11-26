"""Compare first attempts of two successive releases on the same development hardware."""
import argparse
import json
from pathlib import Path

from evaluation.additional_holdout.report import sealed
from evaluation.campus_breadth import paired_latency
from evaluation.campus_breadth.paired_latency import student_times
from evaluation.campus_breadth.campaign import matched_prefixes
from evaluation.campus_breadth.history_status import unresolved
from evaluation.campus_breadth.isolated_timing import import_first_capture, layout
from evaluation.campus_breadth.publication import speed_findings, verified_metrics


def arm(root, assets, build):
    closed = assets / ("history-comparison-" + build)
    proof = json.loads((closed / "delivery.json").read_bytes())
    metrics = verified_metrics(closed, build, proof)
    baseline, = set(metrics["paired_latency"]["arms"]) - {build}
    sealed(root, baseline, build, retest=True, include_internal=True)
    intervals = json.loads((assets.parent / ("single-user-retest-" + build + ".json")).read_bytes())
    if intervals["overlapping_requests"] or intervals["missing_timing"]:
        raise ValueError("Incomplete single-user timing evidence for " + build)
    folders = [root / (name + "-" + build) for name in matched_prefixes("retest")]
    raw = paired_latency.collect(folders, build, assets / "runs" / build / "scope/judgments.json")
    summary = paired_latency.summary(raw)
    if summary["n"] != 6207 or summary != metrics["paired_latency"]["arms"][build]:
        raise ValueError("First attempts differ from the sealed comparison")
    findings = json.loads((closed / "historical-review.json").read_bytes())
    source = closed / "source-review.json"
    notes = json.loads(source.read_bytes()) if source.is_file() else None
    unresolved(findings, notes)
    matched = [row for row in (notes or {}).get("items", []) if row["suite"] == "matched"]
    for note in matched:
        actual = raw[note["key"]]
        if actual["answer_sha256"] != note["answer_sha256"] or actual["grade"] == "P":
            raise ValueError("Source review is not bound to an originally disputed answer")
    reviewed = {"raw_full": summary["full"], "individually_source_supported": len(matched),
                "full_after_source_review": summary["full"] + len(matched)}
    return raw, reviewed, metrics["isolated_hardware_latency"]["profile"]


def captured_arm(root, assets, build):
    # Verify the six sealed files, student intervals and recorded CPU/GPU placement.
    import_first_capture(root, assets, build)
    folders = [root / (name + "-" + build) for name in matched_prefixes("retest")]
    raw = paired_latency.collect(folders, build, None, timing_only=True)
    profile = paired_latency.read(assets / ("closed-input-capture-" + build) / "start.json")
    return raw, None, layout(profile)


def compare(root, assets, before, after, *, timing_only=False):
    if before == after:
        raise ValueError("Two distinct measured builds are required")
    read_arm = captured_arm if timing_only else arm
    old, old_review, old_hardware = read_arm(root, assets, before)
    new, new_review, new_hardware = read_arm(root, assets, after)
    if old_hardware != new_hardware:
        raise ValueError("Development timing hardware differs between the two releases")
    old, old_streams = student_times(old)
    new, new_streams = student_times(new)
    folder = assets / ("public-to-corrected-" + before[:12] + "-" + after[:12])
    if timing_only:
        folder = folder / "captured-streams"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = paired_latency.compare(old, new, before, after, folder / "per-item-latency.jsonl.gz")
    result.update(model_hardware=old_hardware, stream_outcomes={before: old_streams, after: new_streams},
                  material_latency_changes=speed_findings(result["arms"], before, after))
    if timing_only:
        result["scope"] = "Closed first responses and streaming times before grading"
    else:
        result["source_reviews"] = {before: old_review, after: new_review}
    temp = folder / "summary.pending"
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    temp.replace(folder / "summary.json")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("assets", type=Path)
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("--timing-only", action="store_true",
                        help="Compare the closed first responses as soon as both 6,207-case captures finish")
    args = parser.parse_args()
    compare(args.root, args.assets, args.before, args.after, timing_only=args.timing_only)

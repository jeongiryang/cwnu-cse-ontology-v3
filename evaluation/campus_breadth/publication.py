"""Select the measured product commit for the public demo from the completed study."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile

from evaluation.campus_breadth.history_status import review


def read(path):
    return json.loads(path.read_bytes())


def verified_metrics(folder, build, receipt):
    package = folder / "delivery.tgz"
    if receipt["candidate"] != build or package.stat().st_size != receipt["size"]:
        raise ValueError("Different release or incomplete comparison archive")
    with package.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != receipt["sha256"]:
            raise ValueError("Comparison archive checksum differs")
    with tarfile.open(package, "r:gz") as archive:
        index = json.load(archive.extractfile("index.json"))
        if index["builds"][-1] != build:
            raise ValueError("Wrong measured release in the archive")
        raw = archive.extractfile("metrics.json").read()
        if hashlib.sha256(raw).hexdigest() != index["members"]["metrics.json"]["sha256"]:
            raise ValueError("Metrics checksum differs")
    return json.loads(raw)


def speed_findings(arms, before, after):
    findings = []
    for field, seconds in (("first_s", 0.25), ("done_s", 0.5)):
        for stat in ("median", "p95"):
            old, new = arms[before][field][stat], arms[after][field][stat]
            if old is not None and new is not None and new - old >= max(old * .2, seconds):
                findings.append(f"{field}/{stat}: {old:.3f}s -> {new:.3f}s")
    return findings


def qualified(assets):
    finished = assets / "finished"
    receipt = read(finished / "delivery.json")
    decision = read(finished / "resolution.json")
    build = receipt["candidate"]
    if (not re.fullmatch("[0-9a-f]{40}", build) or decision["candidate"] != build
            or decision["package_sha256"] != receipt["sha256"]
            or (assets / "reviewed-candidate").read_text().strip() != build):
        raise ValueError("The final resolution belongs to a different release")
    groups = {}
    timings = {}
    for name, expected, independent in (("historical", 6207, False), ("independent", 400, True)):
        pending, evidence = review(assets, build, independent)
        if pending or evidence != decision[name]:
            raise ValueError("Unresolved or changed " + name + " review")
        folder = assets / (("comparison-" if independent else "history-comparison-") + build)
        proof = read(folder / "delivery.json")
        if independent and proof != receipt:
            raise ValueError("Final delivery differs from independent review")
        metrics = verified_metrics(folder, build, proof)
        arms = metrics["paired_latency"]["arms"]
        if len(arms) != 2 or build not in arms:
            raise ValueError("Missing matched baseline")
        baseline = next(b for b in arms if b != build)
        if any(arm["n"] != expected for arm in arms.values()):
            raise ValueError("Incomplete " + name + " comparison")
        isolated = metrics.get("isolated_hardware_latency")
        if not independent and (assets / "isolation-boundary.json").is_file() and isolated is None:
            raise ValueError("Missing timing replay on the isolated development hardware")
        timed = isolated["arms"] if isolated is not None else arms
        if set(timed) != set(arms) or any(a["n"] != expected for a in timed.values()):
            raise ValueError("Missing single-user streaming times for " + name)
        outcomes = {}
        if (assets / "paired-public-baseline").is_file():
            from evaluation.campus_breadth.campaign import matched_prefixes
            from evaluation.campus_breadth.paired_latency import verified_student_times
            visible = {}
            for sha, stats in timed.items():
                if independent:
                    dirs = [assets / "runs" / sha / suite for suite in ("breadth", "replacements")]
                else:
                    capture = "retest" if isolated is not None or sha == build else "frozen"
                    dirs = [assets.parent.parent / (prefix + "-" + sha) for prefix in matched_prefixes(capture)]
                visible[sha], outcomes[sha] = verified_student_times(dirs, sha, stats, candidate=sha == build)
            timed = visible
        elif any(a[field]["n"] != expected for a in timed.values() for field in ("first_s", "done_s")):
            raise ValueError("Missing single-user streaming times for " + name)
        regressions = speed_findings(timed, baseline, build)
        if regressions:
            raise ValueError(name + " latency needs remediation: " + ", ".join(regressions))
        groups[name] = arms
        timings[name] = {"reference": "isolated frozen replay" if isolated is not None else "matched first attempts",
                         "arms": timed}
        if outcomes:
            timings[name]["stream_outcomes"] = outcomes
    result={"build": build, "evidence_sha256": receipt["sha256"], "first_attempts": groups,
            "same_hardware_latency": timings}
    if (assets/"paired-public-baseline").is_file():
        baseline=(assets/"paired-public-baseline").read_text().strip()
        if build==baseline:raise ValueError("The public build is the comparison baseline")
        study=read(assets/("public-to-corrected-"+baseline[:12]+"-"+build[:12])/"summary.json")
        arms=study["arms"]
        if (set(arms)!={baseline,build} or any(a["n"]!=6207 for a in arms.values())
                or speed_findings(arms,baseline,build)):
            raise ValueError("The comparison with the previous public build needs remediation")
        outcomes=study["stream_outcomes"]
        for sha,counts in outcomes.items():
            if (counts["attempts"]!=6207 or counts["finished"]+counts["ended_without_completion"]!=6207
                    or arms[sha]["done_s"]["n"]!=counts["finished"]
                    or arms[sha]["first_s"]["n"]!=6207-counts["no_first_text"]):
                raise ValueError("Completion or first-text counts differ from observed streams")
        if (set(outcomes)!={baseline,build} or outcomes[build]["ended_without_completion"]
                or outcomes[build]["no_first_text"]):
            raise ValueError("The corrected release has incomplete student streams")
        corrected=study["source_reviews"]
        if corrected[build]["full_after_source_review"]<corrected[baseline]["full_after_source_review"]:
            raise ValueError("Quality dropped from the previous public build")
        result["previous_public_first_attempts"]=arms
        result["previous_public_stream_outcomes"]=outcomes
        result["previous_public_source_review"]=corrected
    if (assets/"observed-course-source").is_file():
        from evaluation.campus_breadth.course_assessment import prepare, summarize
        if not (assets/"paired-public-baseline").is_file():raise ValueError("Missing public course baseline")
        source=Path((assets/"observed-course-source").read_text().strip())
        clinic=read(source/("clinical-qualification-"+build+".json"))
        if clinic["build"]!=build or not clinic["passed"]:
            raise ValueError("Reported course or workbook failures remain unresolved")
        for filename,digest in clinic["evidence"].items():
            path=(source/filename).resolve()
            if not path.is_relative_to(source.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
                raise ValueError("Changed clinical evidence")
        holdout=source/("holdout-"+baseline+"-"+build)
        prepare(source/"heldout-course-inputs.json",holdout)
        marks=summarize(holdout)
        if marks[build]["unresolved"]:raise ValueError("The independent course bank has an unresolved finding")
        result["observed_courses"]={"clinic":clinic["metrics"],"independent":marks}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not (args.assets / "finished/delivery.json").is_file():
        parser.exit(3, "Waiting for completed historical and independent tests.\n")
    report = qualified(args.assets)
    if args.output:
        temp = args.output.with_suffix(".pending")
        temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        temp.replace(args.output)
    print(report["build"])

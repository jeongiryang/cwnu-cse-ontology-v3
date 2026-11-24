#!/usr/bin/env bash
# Reuse the frozen reviewers after all student requests on the shared GPU have finished.
set -euo pipefail
demo=$1; driver=$2; extra=$3; left=$4; right=$5; mode=$6
root=$demo/private/university-2026
flags=(--internal)
if [[ "$mode" == retest ]]; then
    test -s "$root/audit-split-paired/retest-report-$right/comparison.json"
    flags+=(--retest)
else
    test -s "$root/audit-split-paired/extended-report/comparison.json"
fi
cd "$driver"
export PYTHONPATH="$driver" EVALUATION_FIXTURE_ROOT="$extra"
"$PYTHON" "$extra/report.py" verify "$root" "$left" "$right" "${flags[@]}"
for name in internal historic-rooms; do
    before=$root/$name-$left
    if [[ "$mode" == retest ]]; then
        after=$root/retest-$name-$right; work=("$after")
    else
        after=$root/$name-$right; work=("$before" "$after")
    fi
    if [[ "$name" == historic-rooms ]]; then export EVALUATION_FIXTURE_ROOT="$driver"; fi
    for directory in "${work[@]}"; do
        if [[ -s "$directory/report/summary.json" ]]; then continue; fi
        if [[ "$directory" == "$after" ]]; then
            cp "$before/cases.json" "$before/grading-cases.json"
            "$PYTHON" -m evaluation.grounded_writer.reuse "$after" "$before" --cases "$after/cases.json"
        fi
        build=${directory##*-}
        bash evaluation/university/qualify_results.sh --independent "$directory" "$root/releases/$build"
    done
    "$PYTHON" -m evaluation.university.compare_releases "$before" "$after" "$after/report/paired-comparison.json"
done
"$PYTHON" "$extra/report.py" publish "$root" "$left" "$right" "${flags[@]}"
if [[ "$mode" == retest ]]; then results=$root/audit-split-paired/retest-internal-report-$right; else results=$root/audit-split-paired/internal-report; fi
followup=$root/audit-split-paired/internal-200
"$PYTHON" "$followup/archived.py" "$driver" "$root" "$results" "$left" "$right" "$mode"
(cd "$root/releases/$right"; PYTHONPATH="$root/releases/$right" "$PYTHON" -m curriculum.university_verify > "$results/graph-readback.pending")
mv "$results/graph-readback.pending" "$results/graph-readback.json"

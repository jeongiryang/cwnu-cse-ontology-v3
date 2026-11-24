#!/usr/bin/env bash
# The shared student client finishes all four pairs before starting either semantic reader.
set -euo pipefail
action=$1; demo=$2; original_driver=$3; previous=$4; candidate=$5; extra=$6
[[ "$action" == grade ]]
root=$demo/private/university-2026
before=$root/audit-extra-$previous
after=$root/audit-extra-$candidate
cd "$original_driver"
export EVALUATION_FIXTURE_ROOT="$extra" PYTHONPATH="$original_driver"
"$PYTHON" "$extra/report.py" verify "$root" "$previous" "$candidate"
"$PYTHON" "$extra/verify_intervals.py" "$root" --require-serial
for build in "$previous" "$candidate";do
    run=$root/audit-extra-$build
    if [[ -s "$run/report/summary.json" ]];then continue;fi
    if [[ "$build" == "$candidate" ]];then
        cp "$before/cases.json" "$before/grading-cases.json"
        "$PYTHON" -m evaluation.grounded_writer.reuse "$run" "$before" --cases "$run/cases.json"
    fi
    bash evaluation/university/qualify_results.sh --independent "$run" "$root/releases/$build"
done
"$PYTHON" -m evaluation.university.compare_releases "$before" "$after" "$after/report/paired-comparison.json"
"$PYTHON" "$extra/report.py" publish "$root" "$previous" "$candidate"
followup="$root/audit-split-paired/internal-200"
if [[ -s "$followup/READY" ]]; then
    bash "$followup/grade.sh" "$demo" "$original_driver" "$extra" "$previous" "$candidate" first
fi

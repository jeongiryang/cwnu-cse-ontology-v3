#!/usr/bin/env bash
# Start on the isolated fixed build after cause review, then grade all four closed streams.
set -euo pipefail
demo=$1; driver=$2; extra=$3; fixed=$4; url=$5
graph_config=${6:-$demo/private/grounded-writer/academic-graph/neo4j.json}
root=$demo/private/university-2026
previous=7a07f95aba2c9fdf89a41816cced4a3e41231825
frozen=a38889cbee4aa19a17962972451c120c8fde25df
export PYTHON="$demo/runtime/web-venv/bin/python" PYTHONPATH="$driver" PYTHONUNBUFFERED=1
export V3_NEO4J_CONFIG="$graph_config" V3_UNIVERSITY_GRAPH=1
export V3_DISTILLED_PLANNER=http://127.0.0.1:19804 EVALUATION_FIXTURE_ROOT="$driver"
cd "$driver"
test -s "$root/audit-split-paired/extended-report/comparison.json"
exec 8>"$root/audit-split-paired/retest-$fixed.lock"
flock -n 8
# These earlier project jobs share the same answer model and may resume after the paired review.
other_jobs=(cwnu-2026-independent-verified-report cwnu-2026-bounded-full-qualification cwnu-2026-unseen-qualification)
for unit in "${other_jobs[@]}"; do
    if systemctl --user is-active --quiet "$unit"; then
        printf 'Waiting for the shared model: %s\n' "$unit"
        while systemctl --user is-active --quiet "$unit"; do sleep 20; done
    fi
done
"$PYTHON" "$extra/retest.py" "$root" "$extra" "$driver" "$previous" "$frozen" "$fixed" "$url"
followup="$root/audit-split-paired/internal-200"
if [[ -s "$followup/READY" ]]; then
    "$PYTHON" "$followup/capture.py" capture "$root" "$followup" "$extra" --fixed "$fixed" --url "$url"
    "$PYTHON" "$followup/history.py" "$root" "$followup" "$driver" --fixed "$fixed" --url "$url"
fi
"$PYTHON" "$extra/report.py" verify "$root" "$frozen" "$fixed" --retest
"$PYTHON" "$extra/verify_intervals.py" "$root" "$fixed" --require-serial
legacy=$root/retest-legacy-$fixed; prepared=$root/retest-prepared-$fixed
if [[ ! -s "$prepared/report/summary.json" ]];then
    PRIOR_LEGACY="$root/audit-legacy-$frozen" PRIOR_INDEPENDENT="$root/audit-prepared-$frozen" \
        bash evaluation/university/qualify_results.sh "$legacy" "$prepared" "$root/releases/$fixed"
fi
for lane in fresh extra;do
    run=$root/retest-$lane-$fixed; original=$root/audit-$lane-$frozen
    if [[ -s "$run/report/summary.json" ]];then continue;fi
    if [[ "$lane" == extra ]];then export EVALUATION_FIXTURE_ROOT="$extra";fi
    cp "$original/cases.json" "$original/grading-cases.json"
    "$PYTHON" -m evaluation.grounded_writer.reuse "$run" "$original" --cases "$run/cases.json"
    bash evaluation/university/qualify_results.sh --independent "$run" "$root/releases/$fixed"
done
"$PYTHON" "$extra/report.py" publish "$root" "$frozen" "$fixed" --retest
if [[ -s "$followup/READY" ]]; then
    bash "$followup/grade.sh" "$demo" "$driver" "$extra" "$frozen" "$fixed" retest
fi

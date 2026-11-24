#!/usr/bin/env bash
# Reuse the frozen reviewers after all student requests on the shared GPU have finished.
set -euo pipefail
demo=$1; driver=$2; extra=$3; left=$4; right=$5; mode=$6
root=$demo/private/university-2026
followup=$root/audit-split-paired/internal-200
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
        inputs=$("$PYTHON" "$followup/reader_context.py" "$directory")
        "$PYTHON" -u -m evaluation.grounded_writer.review "$inputs" "$directory/reader4.jsonl" --cases "$directory/cases.json" \
            --protocol vllm --url "${REVIEW4_URL:-http://127.0.0.1:19631}" --model Qwen/Qwen3.5-4B --workers 12 &
        reader_pid=$!
        "$PYTHON" -u -m evaluation.grounded_writer.review "$inputs" "$directory/reader27.jsonl" --cases "$directory/cases.json" \
            --protocol ollama --url "${REVIEW27_URL:-http://127.0.0.1:18986}" --model qwen3.8:27b-q4_K_M --workers 1
        wait "$reader_pid"
        build=${directory##*-}
        bash evaluation/university/qualify_results.sh --independent "$directory" "$root/releases/$build"
    done
    "$PYTHON" -m evaluation.university.compare_releases "$before" "$after" "$after/report/paired-comparison.json"
done
"$PYTHON" "$extra/report.py" publish "$root" "$left" "$right" "${flags[@]}"
if [[ "$mode" == retest ]]; then results=$root/audit-split-paired/retest-internal-report-$right; else results=$root/audit-split-paired/internal-report; fi
"$PYTHON" "$followup/archived.py" "$driver" "$root" "$results" "$left" "$right" "$mode"
if ! (cd "$root/releases/$right"; PYTHONPATH="$root/releases/$right" "$PYTHON" -m curriculum.university_verify > "$results/graph-readback.pending" 2>"$results/graph-readback.log"); then
    printf '%s\n' '{"verified":false,"reason":"Graph readback failed. Inspect graph-readback.log on the lab server before qualifying a build."}' > "$results/graph-readback.pending"
fi
mv "$results/graph-readback.pending" "$results/graph-readback.json"
"$PYTHON" "$followup/archive.py" "$root" "$results" "$left" "$right" "$mode"

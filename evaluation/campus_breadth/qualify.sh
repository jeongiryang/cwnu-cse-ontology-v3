#!/usr/bin/env bash
# All student captures and independent readers run under the existing one-time private comparison.
set -euo pipefail
root=$1; tools=$2; assets=$3; build=$4; arm=$5; url=$6; release=$root/releases/$build
out=$assets/runs/$build
cd "$tools"
export PYTHONPATH="$tools" EVALUATION_FIXTURE_ROOT="$tools" PYTHONUNBUFFERED=1
mkdir -p "$out"
"$PYTHON" -m evaluation.campus_breadth.campaign capture "$out/breadth" "$assets" "$tools" "$build" "$url"
"$PYTHON" -m evaluation.campus_breadth.campaign first_turns "$out/breadth" "$out/breadth-primers"
"$PYTHON" -m evaluation.campus_breadth.campaign policy_inputs "$root" "$out/scope" "$build" "$arm"
"$PYTHON" -m evaluation.campus_breadth.campaign limit_content "$root" "$tools" "$out/room-limit" "$build" "$arm"
flags=()
if [[ $arm == retest ]]; then flags+=(--retest); fi
"$PYTHON" -m evaluation.history_replay.primer_reviews extract "$root" "$assets/primer-cases.json" "$out/primers" "$build" "${flags[@]}"
for collection in breadth primers breadth-primers room-limit; do
    dir=$out/$collection
    [[ ! -s "$dir/report/summary.json" ]] || continue
    bash evaluation/university/qualify_results.sh --independent "$dir" "$release"
done
dir=$out/scope
"$PYTHON" -u -m evaluation.grounded_writer.review "$dir/reader-inputs.jsonl" "$dir/reader4.jsonl" --cases "$dir/cases.json" \
    --protocol vllm --url "${REVIEW4_URL:-http://127.0.0.1:19631}" --model Qwen/Qwen3.5-4B --workers 12 &
reader_pid=$!
"$PYTHON" -u -m evaluation.grounded_writer.review "$dir/reader-inputs.jsonl" "$dir/reader27.jsonl" --cases "$dir/cases.json" \
    --protocol ollama --url "${REVIEW27_URL:-http://127.0.0.1:18986}" --model qwen3.8:27b-q4_K_M --workers 1
wait "$reader_pid"
"$PYTHON" -m evaluation.grounded_writer.adjudicate "$dir" "$dir/judgments.json"
"$PYTHON" -m evaluation.campus_breadth.campaign summary "$root" "$out" "$build" "$arm"
"$PYTHON" -m evaluation.qa_ledger "$out/supplement.sqlite3" --run "schoolwide-$build" "$out/breadth" --run "first-turns-$build" "$out/primers" --run "schoolwide-first-$build" "$out/breadth-primers" --run "room-limit-$build" "$out/room-limit"
touch "$out/complete"

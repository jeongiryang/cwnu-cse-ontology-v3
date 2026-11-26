#!/usr/bin/env bash
# All student captures and independent readers run under the existing one-time private comparison.
set -euo pipefail
root=$1; tools=$2; assets=$3; build=$4; arm=$5; url=$6; phase=$7; release=$root/releases/$build
out=$assets/runs/$build
cd "$tools"
export PYTHONPATH="$tools" EVALUATION_FIXTURE_ROOT="$tools" PYTHONUNBUFFERED=1
mkdir -p "$out"
grade_collections() {
    for collection in "$@"; do
        directory=$out/$collection
        [[ ! -s "$directory/report/summary.json" ]] || continue
        if [[ $collection == breadth || $collection == room-limit ]]; then
            EVALUATION_ROOM_CONTEXT=1 bash evaluation/university/qualify_results.sh --independent "$directory" "$release"
        else
            bash evaluation/university/qualify_results.sh --independent "$directory" "$release"
        fi
    done
}
if [[ $phase == breadth ]]; then
    test -f "$out/history-complete"
    "$PYTHON" -m evaluation.campus_breadth.campaign capture "$out/breadth" "$assets" "$tools" "$build" "$url"
    "$PYTHON" -m evaluation.campus_breadth.campaign first_turns "$out/breadth" "$out/breadth-primers"
    "$PYTHON" -m evaluation.campus_breadth.campaign capture "$out/replacements" "$assets/deferred-unseen/bank" "$tools" "$build" "$url"
    grade_collections breadth breadth-primers replacements
    "$PYTHON" -m evaluation.qa_ledger "$out/supplement.sqlite3" --run "schoolwide-$build" "$out/breadth" \
        --run "schoolwide-first-$build" "$out/breadth-primers" --run "replacements-$build" "$out/replacements"
    touch "$out/complete"
    exit 0
fi
[[ $phase == history ]]
"$PYTHON" -m evaluation.campus_breadth.campaign past_uploads "$out/history-uploads" "$assets" "$tools" "$build" "$url"
"$PYTHON" -m evaluation.campus_breadth.campaign policy_inputs "$root" "$out/scope" "$build" "$arm"
"$PYTHON" -m evaluation.campus_breadth.campaign limit_content "$root" "$tools" "$out/room-limit" "$build" "$arm"
flags=()
if [[ $arm == retest ]]; then flags+=(--retest); fi
"$PYTHON" -m evaluation.history_replay.primer_reviews extract "$root" "$assets/primer-cases.json" "$out/primers" "$build" "${flags[@]}"
grade_collections primers room-limit
dir=$out/scope
"$PYTHON" -u -m evaluation.grounded_writer.review "$dir/reader-inputs.jsonl" "$dir/reader4.jsonl" --cases "$dir/cases.json" \
    --protocol vllm --url "${REVIEW4_URL:-http://127.0.0.1:19631}" --model Qwen/Qwen3.5-4B --workers 12 &
reader_pid=$!
"$PYTHON" -u -m evaluation.grounded_writer.review "$dir/reader-inputs.jsonl" "$dir/reader27.jsonl" --cases "$dir/cases.json" \
    --protocol ollama --url "${REVIEW27_URL:-http://127.0.0.1:18986}" --model qwen3.8:27b-q4_K_M --workers 1
wait "$reader_pid"
"$PYTHON" -m evaluation.grounded_writer.adjudicate "$dir" "$dir/judgments.json"
"$PYTHON" -m evaluation.campus_breadth.campaign summary "$root" "$out" "$build" "$arm"
mapfile -t matched < <("$PYTHON" -m evaluation.campus_breadth.campaign directories "$root" "$build" "$arm")
[[ ${#matched[@]} -eq 6 ]]
"$PYTHON" evaluation/campus_breadth/room_evidence.py --release "$release" --fixtures "$tools" \
    --build "$build" --output "$out/historical-room-evidence.jsonl.gz" "${matched[@]}"
room_review=$out/historical-room-review
"$PYTHON" -m evaluation.campus_breadth.room_findings "$out/historical-room-evidence.jsonl.gz" "$room_review" \
    --scope "$out/scope" "${matched[@]}"
"$PYTHON" -m evaluation.grounded_writer.diagnose "$room_review/responses.jsonl" "$room_review/judgments.json" \
    "$room_review/evidence.jsonl" "$room_review/diagnoses.jsonl" --cases "$room_review/cases.json" \
    --url "${REVIEW4_URL:-http://127.0.0.1:19631}"
"$PYTHON" -m evaluation.qa_ledger "$out/supplement.sqlite3" --run "first-turns-$build" "$out/primers" \
    --run "room-limit-$build" "$out/room-limit" --run "history-uploads-$build" "$out/history-uploads"
touch "$out/history-complete"

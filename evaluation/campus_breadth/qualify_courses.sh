#!/usr/bin/env bash
# Run the sealed extra course questions once both full first-attempt banks have closed.
set -euo pipefail
umask 077
demo=$1; assets=$2; build=$3
tools=$(cd "$(dirname "$0")/../.." && pwd)
python=$demo/runtime/web-venv/bin/python
baseline=$(cat "$assets/paired-public-baseline")
source=$(cat "$assets/observed-course-source")
[[ "$build" != "$baseline" && "$source" == "$demo/private/university-2026/public-rollout/observed-errors/"* ]]
out=$source/holdout-$baseline-$build
cd "$tools"
if [[ ! -s "$out/complete.json" ]]; then
    # The development gateway is independent of the public gateway and its model queue.
    bash "$tools/ops/demo/activate-slot.sh" development "$baseline"
    live=$(readlink "$HOME/.local/state/cwnu-demo/development.sock")
    candidate=$(bash "$tools/ops/demo/activate-slot.sh" development "$build" --stage-only)
    "$python" -m evaluation.campus_breadth.course_replay "$source/heldout-course-inputs.json" "$source/heldout-course-seal.json" "$out" \
        --build "$baseline" --socket "$live" --build "$build" --socket "$candidate"
fi
"$python" -m evaluation.campus_breadth.course_assessment prepare "$out" --bank "$source/heldout-course-inputs.json"
for version in "$baseline" "$build"; do
    arm=$out/$version
    "$python" -m evaluation.grounded_writer.review "$arm/responses.jsonl" "$arm/reader4.jsonl" --cases "$arm/cases.json" \
        --protocol vllm --url "${REVIEW4_URL:-http://127.0.0.1:19631}" --model Qwen/Qwen3.5-4B --workers 6
    "$python" -m evaluation.grounded_writer.review "$arm/responses.jsonl" "$arm/reader27.jsonl" --cases "$arm/cases.json" \
        --protocol ollama --url "${REVIEW27_URL:-http://127.0.0.1:18986}" --model qwen3.8:27b-q4_K_M --workers 1
    "$python" -m evaluation.grounded_writer.adjudicate "$arm" "$arm/judgments.json"
done
"$python" -m evaluation.campus_breadth.course_assessment summary "$out"

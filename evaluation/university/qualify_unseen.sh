#!/usr/bin/env bash
set -euo pipefail
root=$1;baseline=$2;candidate=$3;baseline_evidence=$4;candidate_evidence=$5
first_url=$6;second_url=$7
runner=$(cd "$(dirname "$0")/../.." && pwd)
cd "$runner"
python=${PYTHON:-python3}
for build in "$baseline" "$candidate";do
    dir="$root/unseen-extra-$build";mkdir -p "$dir"
    if [[ -e "$dir/cases.json" ]];then cmp evaluation/university/unseen-replacements.json "$dir/cases.json";else cp evaluation/university/unseen-replacements.json "$dir/cases.json";fi
    if [[ ! -e "$dir/sheets.json" ]];then echo '{}' > "$dir/sheets.json";fi
    args=();url=$first_url
    if [[ "$build" == "$candidate" ]];then url=$second_url;args=(--rooms);fi
    curl -fsS --max-time 5 "$url/api/health" > "$dir/health.json"
    "$python" -u -m evaluation.history_replay.replay "$dir" "$runner" "$build" "${args[@]}" --production "$url" --transcripts "$url" --grounded-writer qwen3.8:27b-q4_K_M
done
for build in "$baseline" "$candidate";do
    ev=$baseline_evidence;bank="$root/independent-$build"
    if [[ "$build" == "$candidate" ]];then ev=$candidate_evidence;bank="$root/rooms-independent-$build";fi
    dir="$root/unseen-extra-$build"
    bash "$runner/evaluation/university/qualify_results.sh" --independent "$dir" "$ev"
    "$python" -m evaluation.university.unseen_results "$bank" "$dir" "$dir/report/unseen-500.json"
done

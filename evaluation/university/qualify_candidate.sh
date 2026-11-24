#!/usr/bin/env bash
# Replay the same student and attachment conditions through the browser's bounded-room API.
set -euo pipefail
root=$1
original=$2
candidate=$3
endpoint=$4
python=${PYTHON:-python3}
runner=$(cd "$(dirname "$0")/../.." && pwd)
cd "$runner"
old="$root/frozen-$original"
new="$root/independent-$original"
orig_candidate="$root/rooms-legacy-$candidate"
new_candidate="$root/rooms-independent-$candidate"
for lane in legacy independent;do
    if [[ "$lane" == legacy ]];then src=$old; dest=$orig_candidate;else src=$new; dest=$new_candidate;fi
    test -s "$src/report/summary.json"
    mkdir -p "$dest"
    for f in cases.json sheets.json;do
        if [[ -e "$dest/$f" ]];then cmp "$src/$f" "$dest/$f";else cp "$src/$f" "$dest/$f";fi
    done
    if [[ -d "$src/fixtures" && ! -e "$dest/fixtures" ]];then ln -s "$(readlink -f "$src/fixtures")" "$dest/fixtures";fi
    curl -fsS --max-time 5 "$endpoint/api/health" > "$dest/health.json"
    "$python" -u -m evaluation.history_replay.replay "$dest" "$runner" "$candidate" --rooms \
        --production "$endpoint" --transcripts "$endpoint" --grounded-writer qwen3.8:27b-q4_K_M
done
export PRIOR_LEGACY="$old" PRIOR_INDEPENDENT="$new"
bash "$runner/evaluation/university/qualify_results.sh" "$orig_candidate" "$new_candidate" "$runner"
"$python" -m evaluation.university.compare_releases "$old" "$orig_candidate" "$orig_candidate/report/release-comparison.json"
"$python" -m evaluation.university.compare_releases "$new" "$new_candidate" "$new_candidate/report/release-comparison.json"

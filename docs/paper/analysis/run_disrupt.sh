#!/bin/sh
# Disruption experiment for the base seeds; appends to $RESULTS (default results_disrupt.jsonl). Resumable.
cd "$(dirname "$0")"
export SWEEP_DIR="${SWEEP_DIR:-/tmp}"
OUT="${RESULTS:-results_disrupt.jsonl}"; touch "$OUT"
while read seed variant; do
  python3 -c "import json,sys; sys.exit(any(r['seed']==$seed for r in map(json.loads, open('$OUT'))))" 2>/dev/null || continue
  out=$(SWEEP_TL=60 SOLVER_THREADS=4 python disrupt.py $seed 2>/dev/null | tail -1)
  [ -n "$out" ] && echo "$out" >> "$OUT" || echo "{\"seed\": $seed, \"problems\": [\"script crashed\"], \"cases\": []}" >> "$OUT"
done < cases_base.txt
touch "$OUT.done"

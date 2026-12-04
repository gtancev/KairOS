#!/bin/sh
# Runs every case of $CASES (default cases.txt) in $MODES (default: the three modes of the paper) and
# appends to $RESULTS (default results_ab.jsonl).
# Resumable: cases already in results_ab.jsonl are skipped. About 5.5 minutes per case and mode at 60 s
# per solve; then: python analyze.py results_ab.jsonl
cd "$(dirname "$0")"
export SWEEP_DIR="${SWEEP_DIR:-/tmp}"
OUT="${RESULTS:-results_ab.jsonl}"; touch "$OUT"
for mode in ${MODES:-aware nostab naive}; do
  while read seed variant; do
    python3 -c "import json,sys; sys.exit(any(r['seed']==$seed and r['variant']=='$variant' and r['mode']=='$mode' for r in map(json.loads, open('$OUT'))))" 2>/dev/null || continue
    out=$(SWEEP_TL=60 SOLVER_THREADS=4 python sweep_ab.py $seed $variant $mode 2>/dev/null | tail -1)
    [ -n "$out" ] && echo "$out" >> "$OUT" || echo "{\"seed\": $seed, \"variant\": \"$variant\", \"mode\": \"$mode\", \"problems\": [\"script crashed\"], \"solves\": []}" >> "$OUT"
  done < "${CASES:-cases.txt}"
done
touch "$OUT.done"

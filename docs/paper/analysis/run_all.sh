#!/bin/sh
# Runs every case of cases.txt in the three modes of the paper and appends to results_ab.jsonl.
# Resumable: cases already in results_ab.jsonl are skipped. About 5.5 minutes per case and mode at 60 s
# per solve; then: python analyze.py results_ab.jsonl
cd "$(dirname "$0")"
export SWEEP_DIR="${SWEEP_DIR:-/tmp}"
for mode in aware nostab naive; do
  while read seed variant; do
    python3 -c "import json,sys; sys.exit(any(r['seed']==$seed and r['variant']=='$variant' and r['mode']=='$mode' for r in map(json.loads, open('results_ab.jsonl'))))" 2>/dev/null || continue
    out=$(SWEEP_TL=60 SOLVER_THREADS=4 python sweep_ab.py $seed $variant $mode 2>/dev/null | tail -1)
    [ -n "$out" ] && echo "$out" >> results_ab.jsonl || echo "{\"seed\": $seed, \"variant\": \"$variant\", \"mode\": \"$mode\", \"problems\": [\"script crashed\"], \"solves\": []}" >> results_ab.jsonl
  done < cases.txt
done
touch run_all.done

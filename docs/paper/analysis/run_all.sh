#!/bin/sh
# Runs every case of cases.txt in the three modes of the paper and appends to results_ab.jsonl.
# About 5.5 minutes per case and mode at 60 s per solve; then: python analyze.py results_ab.jsonl
cd "$(dirname "$0")"
for mode in aware nostab naive; do
  while read seed variant; do
    out=$(SWEEP_TL=60 SOLVER_THREADS=4 python sweep_ab.py $seed $variant $mode 2>/dev/null | tail -1)
    [ -n "$out" ] && echo "$out" >> results_ab.jsonl || echo "{\"seed\": $seed, \"variant\": \"$variant\", \"mode\": \"$mode\", \"problems\": [\"script crashed\"], \"solves\": []}" >> results_ab.jsonl
  done < cases.txt
done

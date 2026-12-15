#!/bin/sh
# Reproducibility experiment (R10): each base seed's first plan, twice under a deterministic limit of 60
# and twice under the 60 s wall-clock limit (resumable; rerun until run_repro.done exists)
cd "$(dirname "$0")"
export SWEEP_DIR="${SWEEP_DIR:-/tmp}"
touch results_repro.jsonl
for seed in $(awk '{print $1}' cases_base.txt); do
  grep -q "\"seed\": $seed," results_repro.jsonl && continue
  out=$(SOLVER_THREADS=4 python repro.py $seed 60 2>/dev/null | tail -1)
  [ -n "$out" ] && echo "$out" >> results_repro.jsonl
done
touch run_repro.done

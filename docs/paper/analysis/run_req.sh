#!/bin/sh
# Requirement-driven experiments (resumable; rerun until run_req.done exists):
#   R2  necessity of relaxations: every case in KairOS mode, relaxed re-plans re-solved with a 600 s limit
#   R4  stability-lateness trade-off: more stability weights on the base seeds (adds to results_sens.jsonl)
#   R5/R6 window length and time limit: first plans (scale.py)
cd "$(dirname "$0")"
export SWEEP_DIR="${SWEEP_DIR:-/tmp}"
RESULTS=results_r2.jsonl MODES=aware SWEEP_RECHECK=600 sh run_all.sh
RESULTS=results_sens.jsonl CASES=cases_base.txt MODES="wstab2 wstab500 wstab2000" sh run_all.sh
touch results_scale.jsonl
for seed in $(awk '{print $1}' cases_base.txt); do
  grep -q "\"seed\": $seed," results_scale.jsonl && continue
  out=$(SOLVER_THREADS=4 python scale.py $seed 2>/dev/null | tail -1)
  [ -n "$out" ] && echo "$out" >> results_scale.jsonl
done
touch run_req.done

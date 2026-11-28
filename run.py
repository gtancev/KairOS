"""End-to-end run: data -> tactical plan -> operational schedule -> report.

    python run.py                      # synthetic data, 24 months from 2026-12
    python run.py --regen --start 2027-01
    python run.py --data path/to/erp_extract --month 2027-03
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from pharmasched.data import load_dataset
from pharmasched.operational import solve_operational, utilization
from pharmasched.report import render
from pharmasched.synthetic import generate
from pharmasched.tactical import solve_tactical
from pharmasched.validate import validate


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data", help="directory with master data CSVs")
    ap.add_argument("--out", default="output", help="directory for CSV results and the HTML report")
    ap.add_argument("--regen", action="store_true", help="regenerate the synthetic dataset")
    ap.add_argument("--start", default="2026-12", help="first month when generating data")
    ap.add_argument("--months", type=int, default=24)
    ap.add_argument("--month", help="month to schedule in detail (default: first month)")
    ap.add_argument("--tactical-time", type=int, default=60, help="seconds")
    ap.add_argument("--operational-time", type=int, default=60, help="seconds")
    ap.add_argument("--fix-lines", action="store_true", help="keep the tactical line assignment")
    args = ap.parse_args()

    data = Path(args.data)
    if args.regen or not (data / "materials.csv").exists():
        generate(data, args.start, args.months)
        print(f"Generated synthetic dataset in {data}/")
    ds = load_dataset(data)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    print("Solving tactical plan ...")
    tr = solve_tactical(ds, time_limit_s=args.tactical_time)
    tr.plan.to_csv(out / "tactical_plan.csv", index=False)
    tr.utilization.to_csv(out / "tactical_utilization.csv", index=False)
    tr.service.to_csv(out / "tactical_service.csv", index=False)
    print(f"  {tr.status}, {int(tr.plan.batches.sum())} batches over {len(ds.months())} months")

    month = args.month or ds.months()[0]
    batches = tr.batches_in(month)
    print(f"Scheduling {len(batches)} batches for {month} ...")
    res = solve_operational(ds, month, batches, time_limit_s=args.operational_time, fix_lines=args.fix_lines)
    rows = []
    for b in res.batches:
        r = dict(b)
        for k in [k for k in b if k.endswith(("_s", "_e"))]:
            r[k] = res.to_datetime(b[k]).isoformat(timespec="minutes")
        rows.append(r)
    pd.DataFrame(rows).to_csv(out / "operational_schedule.csv", index=False)
    pd.DataFrame(utilization(ds, res)).to_csv(out / "operational_utilization.csv", index=False)
    violations = validate(ds, res)
    print(f"  {res.status}, last inspection {res.to_datetime(res.makespan_h):%Y-%m-%d %H:%M}, "
          f"{len(violations)} constraint violations")
    for v in violations:
        print("   !", v)

    (out / "report.html").write_text(render(ds, tr, res, violations))
    print(f"Report: {out / 'report.html'}")


if __name__ == "__main__":
    main()

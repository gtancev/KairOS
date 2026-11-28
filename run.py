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
from pharmasched.materials import reserve
from pharmasched.operational import Order, solve_operational, utilization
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
    orders = [Order(str(1000001 + i), m, l) for i, (m, l) in enumerate(sorted(tr.batches_in(month)))]
    prior = [(r.month, r.material, int(r.batches)) for r in tr.plan.itertuples()]
    reservations = reserve(ds, month, [(o.order_no, o.material) for o in orders], prior)
    print(f"Scheduling {len(orders)} process orders for {month} ...")
    res = solve_operational(ds, month, orders, time_limit_s=args.operational_time, fix_lines=args.fix_lines,
                            reservations=reservations)
    rows = []
    for b in res.batches:
        r = {k: v for k, v in b.items() if k != "lb"}
        for k in [k for k in b if k.endswith(("_s", "_e"))]:
            r[k] = res.to_datetime(b[k]).isoformat(timespec="minutes")
        rows.append(r)
    pd.DataFrame(rows).to_csv(out / "operational_schedule.csv", index=False)
    pd.DataFrame(utilization(ds, res)).to_csv(out / "operational_utilization.csv", index=False)
    violations = validate(ds, res)
    for u in res.unscheduled:
        print(f"   not schedulable: {u['order_no']} {u['material']}: {u['reason']}")
    print(f"  {res.status}, last order packed {res.to_datetime(res.makespan_h):%Y-%m-%d %H:%M}, "
          f"{len(violations)} constraint violations")
    for v in violations:
        print("   !", v)

    (out / "report.html").write_text(render(ds, tr, res, violations))
    print(f"Report: {out / 'report.html'}")


if __name__ == "__main__":
    main()

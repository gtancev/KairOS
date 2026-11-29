"""End-to-end run: data -> capacity check (24 months) -> shop-floor schedule of the SAP process orders -> report.

    python run.py                          # synthetic data from 2026-12, window from 1 Dec
    python run.py --regen --start 2027-01
    python run.py --data path/to/erp_extract --now 2027-03-08T06:00
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from datetime import datetime

from pharmasched.data import load_dataset, month_start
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
    ap.add_argument("--now", help="planning time, start of the window (default: first day of the data)")
    ap.add_argument("--tactical-time", type=int, default=60, help="seconds")
    ap.add_argument("--operational-time", type=int, default=60, help="seconds")
    ap.add_argument("--fix-lines", action="store_true", help="keep the line of each order's SAP production version")
    args = ap.parse_args()

    data = Path(args.data)
    if args.regen or not (data / "materials.csv").exists():
        generate(data, args.start, args.months)
        print(f"Generated synthetic dataset in {data}/")
    ds = load_dataset(data)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    print("Capacity check of the supply plan (24 months) ...")
    tr = solve_tactical(ds, time_limit_s=args.tactical_time)
    tr.plan.to_csv(out / "tactical_plan.csv", index=False)
    tr.utilization.to_csv(out / "tactical_utilization.csv", index=False)
    tr.service.to_csv(out / "tactical_service.csv", index=False)
    print(f"  {tr.status}, {int(tr.plan.batches.sum())} batches over {len(ds.months())} months")

    now = datetime.fromisoformat(args.now) if args.now else month_start(ds.months()[0])
    line_of = {(m, v): l for m, lv in ds.prod_versions.items() for l, v in lv.items()}
    orders = [Order(p.order_no, p.material, line_of.get((p.material, p.prod_version)), due=p.due, status=p.status)
              for p in sorted(ds.process_orders, key=lambda p: (p.due, p.order_no)) if p.open]
    reservations = reserve(ds, "", [(o.order_no, o.material) for o in orders])
    print(f"Scheduling {len(orders)} open process orders from {now:%Y-%m-%d %H:%M} ...")
    res = solve_operational(ds, now, orders, time_limit_s=args.operational_time, fix_lines=args.fix_lines,
                            reservations=reservations, now=now)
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
    late = [b for b in res.batches if b["tardiness_h"]]
    print(f"  {res.status}, {len(late)} order(s) packed after their due date, last order packed "
          f"{res.to_datetime(res.makespan_h):%Y-%m-%d %H:%M}, {len(violations)} constraint violations")
    for v in violations:
        print("   !", v)

    (out / "report.html").write_text(render(ds, tr, res, violations))
    print(f"Report: {out / 'report.html'}")


if __name__ == "__main__":
    main()

"""Solver results -> JSON-friendly dicts for the web UI."""
from __future__ import annotations

import time

from pharmasched.data import Dataset
from pharmasched.operational import OperationalResult, utilization
from pharmasched.tactical import TacticalResult

POOL_LABEL = {"THAW": "Thaw", "DISP": "Dispensing", "VESSEL": "Vessel", "LYO": "Freeze dryer",
              "VI-VIAL": "Visual insp. vials", "VI-SYRINGE": "Visual insp. syringes", "LINE": "Filling line"}
TACTICAL_ORDER = ["THAW", "LYO", "DISP", "VESSEL", "VI-VIAL", "VI-SYRINGE"]


def tactical_json(ds: Dataset, tr: TacticalResult, data_version: float) -> dict:
    months = ds.months()
    svc = tr.service.copy()
    svc["batch_units"] = svc.material.map(lambda m: ds.materials[m].batch_units)
    per_month = []
    for t in months:
        s = svc[svc.month == t]
        per_month.append({
            "month": t,
            "demand_batches": round(float((s.demand / s.batch_units).sum()), 2),
            "backlog_batches": round(float((s.backlog / s.batch_units).sum()), 2),
            "ss_shortfall_batches": round(float((s.ss_shortfall / s.batch_units).sum()), 2),
            "inventory_batches": round(float((s.inventory / s.batch_units).sum()), 2),
        })
    resources = [{"id": l.line_id, "label": l.name, "kind": "LINE",
                  "limit": ds.params["tactical_efficiency"]["LINE"]} for l in ds.lines.values()]
    resources += [{"id": p, "label": POOL_LABEL[p], "kind": p,
                   "limit": ds.params["tactical_efficiency"][p]} for p in TACTICAL_ORDER]
    return {
        "kind": "tactical",
        "status": tr.status,
        "objective": tr.objective,
        "solved_at": time.time(),
        "data_version": data_version,
        "months": months,
        "resources": resources,
        "plan": tr.plan.to_dict(orient="records"),
        "utilization": tr.utilization.to_dict(orient="records"),
        "per_month": per_month,
    }


def operational_json(ds: Dataset, res: OperationalResult, violations: list, data_version: float) -> dict:
    iso = lambda h: res.to_datetime(h).isoformat(timespec="minutes")
    batches = []
    for b in res.batches:
        r = {k: v for k, v in b.items() if not k.endswith(("_s", "_e", "_d"))}
        mat = ds.materials[b["material"]]
        r["description"] = mat.description
        steps = [("thaw", b["thaw_unit"], b["thaw_s"], b["thaw_e"]),
                 ("dispensing", b["disp_unit"], b["disp_s"], b["disp_e"]),
                 ("compounding", b["vessel_unit"], b["comp_s"], b["comp_e"]),
                 ("vessel hold", b["vessel_unit"], b["comp_e"], b["vessel_e"]),
                 ("filling", b["line_id"], b["fill_s"], b["fill_e"])]
        if "lyo_s" in b:
            steps.append(("lyophilisation", b["lyo_unit"], b["lyo_s"], b["lyo_e"]))
            steps.append(("dryer turnaround", b["lyo_unit"], b["lyo_e"], b["lyo_busy_e"]))
        steps.append(("inspection", b["insp_unit"], b["insp_s"], b["insp_e"]))
        r["steps"] = [{"step": s, "resource": u, "start": iso(a), "end": iso(e)} for s, u, a, e in steps]
        r["fill_end"] = iso(b["fill_e"])
        r["done"] = iso(b["insp_e"])
        r["late"] = b["fill_e"] > res.month_end_h
        batches.append(r)
    resources = []
    for pool in ("THAW", "DISP", "VESSEL"):
        resources += [{"id": u, "label": f"{u} {POOL_LABEL[pool]}", "pool": pool} for u in ds.units_in(pool)]
    resources += [{"id": l.line_id, "label": f"{l.line_id} {l.name.split(' ')[0]}", "pool": "LINE",
                   "title": l.name} for l in ds.lines.values()]
    for pool in ("LYO", "VI-VIAL", "VI-SYRINGE"):
        resources += [{"id": u, "label": f"{u} {POOL_LABEL[pool]}", "pool": pool} for u in ds.units_in(pool)]
    util = utilization(ds, res)
    pools = {}
    for u in util:
        p = pools.setdefault(u["pool"], {"busy_h": 0, "avail_h": 0})
        p["busy_h"] += u["busy_h"]
        p["avail_h"] += u["avail_h"]
    return {
        "kind": "operational",
        "status": res.status,
        "month": res.month,
        "solved_at": time.time(),
        "data_version": data_version,
        "solve_time_s": res.solve_time_s,
        "window_start": iso(0),
        "month_start": iso(res.month_start_h),
        "month_end": iso(res.month_end_h),
        "makespan": iso(res.makespan_h),
        "makespan_days": (res.makespan_h - res.month_start_h) / 24,
        "resources": resources,
        "batches": batches,
        "line_events": [{**e, "start": iso(e["start"]), "end": iso(e["end"])} for e in res.line_events],
        "downtime": {r: [[iso(a), iso(b)] for a, b in ws] for r, ws in res.downtime.items() if ws},
        "utilization": util,
        "pool_utilization": {p: v["busy_h"] / v["avail_h"] if v["avail_h"] else 0 for p, v in pools.items()},
        "violations": violations,
        "products": {p.product_id: p.name for p in ds.products.values()},
    }

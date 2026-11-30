"""Key figures of the shop-floor schedule, and their history.

A snapshot is stored after every scheduling run and every publish, so the KPI page can show
trends. KPIs that need actual data from SAP (confirmations, usage decisions) or MES are listed
as not available yet instead of being estimated from the plan.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from statistics import mean

from kairos.data import OPERATIONS, Dataset

# id, label, unit, group, better ("higher" / "lower"), definition
DEFINITIONS = [
    ("on_time_share", "On time", "%", "Delivery", "higher", "Scheduled orders packed by their SAP due date."),
    ("late_orders", "Late orders", "", "Delivery", "lower", "Scheduled orders packed after their due date."),
    ("late_days", "Lateness", "days", "Delivery", "lower", "Days late, summed over all late orders."),
    ("unscheduled", "Not schedulable", "", "Delivery", "lower", "Open orders without a feasible slot (shortage, hold)."),
    ("schedule_adherence", "Schedule adherence", "%", "Execution", "higher",
     "Confirmed operations that started within the tolerance (default ±4 h) of the published plan."),
    ("start_delay_h", "Average start delay", "h", "Execution", "lower",
     "Average delay of confirmed operation starts against the published plan (early starts count as 0)."),
    ("not_started", "Overdue, not started", "", "Execution", "lower",
     "Operations whose published start has passed without a confirmation from SAP."),
    ("actual_on_time", "Actual on-time delivery", "%", "Execution", "higher",
     "Batches produced in the last 30 days that were packed by their due date (SAP confirmations)."),
    ("actual_throughput_days", "Actual throughput time", "days", "Execution", "lower",
     "Actual thaw start to packed, confirmed orders."),
    ("frozen_breaks", "Frozen-zone changes", "", "Stability", "lower",
     "Published orders inside the frozen zone whose line or fill start changed (incident, hold, unfreeze)."),
    ("nervousness", "Plan nervousness", "%", "Stability", "lower",
     "Share of published orders moved by more than 1 h or to another line."),
    ("util_lines", "Line utilisation", "%", "Capacity", "higher", "Busy share of the filling lines in the window (average)."),
    ("util_thaw", "Thawing utilisation", "%", "Capacity", "higher", "Busy share of the thaw units in the window."),
    ("util_lyo", "Freeze-dryer utilisation", "%", "Capacity", "higher", "Busy share of the freeze dryers in the window."),
    ("changeovers", "Container changeovers", "", "Capacity", "lower", "Changeovers on lines and inspection machines."),
    ("setup_share", "Cleaning + changeover share", "%", "Capacity", "lower",
     "Share of booked line time spent on cleaning, extended cleaning and changeovers."),
    ("throughput_days", "Throughput time", "days", "Flow", "lower", "Planned thaw start to packed, average."),
    ("hold_margin_h", "Tightest hold-time margin", "h", "Flow", "higher",
     "Smallest planned margin to a hold-time limit (thawed DS, dispensed material, bulk, fill → freeze dryer)."),
    ("material_waits", "Orders waiting for material", "", "Flow", "lower", "Orders whose step waits for a lot release."),
    ("incident_h", "Incident downtime (7 days)", "h", "Disruption", "lower", "Equipment hours lost to incidents in the last 7 days."),
    ("holds", "Orders on hold", "", "Disruption", "lower", "Open deviation / QA holds."),
    ("rejected", "Rejected batches", "", "Disruption", "lower", "Batches flagged as rejected, open for a decision in SAP."),
]
NOT_YET = [
    ("OEE per line", "Availability × performance × quality", "SAP confirmations or MES"),
    ("Packed → QA release", "Release lead time, actual", "SAP usage decisions"),
]
HOLDS = [("thaw", "dispensing", "max_thaw_to_dispense_h", "start", "thawed drug substance"),
         ("dispensing", "compounding", "max_dispense_to_compound_h", "start", "dispensed material"),
         ("mixing", "filtration", "max_compound_to_filter_h", "start", "bioburden (to filtration)"),
         ("filtration", "filling", "max_filter_to_fill_end_h", "end", "sterile bulk (to fill end)"),
         ("filling", "lyophilisation", "max_fill_to_lyo_h", "start", "filled vials → freeze dryer")]


def _t(x):
    return datetime.fromisoformat(x) if x else None


def _h(a, b) -> float:
    return (b - a).total_seconds() / 3600


def hold_phases(ds: Dataset, b: dict) -> list:
    """Planned hold-time phases of one batch: (label, start, end, limit_h)."""
    from .serialize import with_phases
    st = with_phases(b)
    out = []
    for a, z, key, edge, label in HOLDS:
        if a in st and z in st:
            start = _t(st[a]["end"])
            end = _t(st[z]["end"] if edge == "end" else st[z]["start"])
            out.append((label, start, end, float(ds.params[key])))
    return out


def execution(ds: Dataset, baseline: dict | None, now: datetime) -> dict:
    """Plan vs actual from SAP confirmations against the published baseline."""
    baseline = baseline or {}
    tol = float(ds.params.get("adherence_tolerance_h", 4))
    confs = ds.confirmations
    devs, by_order = [], {}
    for c in confs:
        by_order.setdefault(c.order_no, {})[c.step] = c
        b = baseline.get(c.order_no, {}).get(c.step)
        if b:
            devs.append({"order_no": c.order_no, "step": c.step, "planned": b, "actual": c.start.isoformat(timespec="minutes"),
                         "end": c.end.isoformat(timespec="minutes") if c.end else None,
                         "delay_h": round(_h(_t(b), c.start), 1)})
    done = {po.order_no for po in ds.process_orders if not po.open}
    overdue = []
    ops = {step for step, _o, _t in OPERATIONS}
    for order, steps in baseline.items():
        if order in done:
            continue
        for step, start in steps.items():
            if step not in ops:
                continue  # vessel hold, dryer turnaround: no SAP operation
            if _t(start) < now and step not in by_order.get(order, {}):
                overdue.append({"order_no": order, "step": step, "planned": start, "overdue_h": round(_h(_t(start), now), 1)})
    tp = [_h(o["thaw"].start, o["packaging"].end) / 24 for o in by_order.values()
          if "thaw" in o and "packaging" in o and o["packaging"].end]
    from .rolling import feedback_active

    live = feedback_active(ds) or bool(devs)
    return {"available": live, "tolerance_h": tol, "deviations": devs, "overdue": overdue if live else [],
            "adherence": (sum(1 for d in devs if abs(d["delay_h"]) <= tol) / len(devs)) if devs else None,
            "start_delay_h": mean(max(0.0, d["delay_h"]) for d in devs) if devs else None,
            "actual_throughput_days": mean(tp) if tp else None}


def compute(ds: Dataset, op: dict | None, published: dict | None, orders_doc: dict, incidents: list, meta: dict,
            baseline: dict | None = None) -> dict:
    now = _t(meta.get("now")) or datetime.now()
    if not op:
        return {}
    batches = op["batches"]
    n = len(batches)
    late = [b for b in batches if b.get("tardiness_h", 0) > 0]
    pub = {b["order_no"]: b for b in (published or {}).get("batches", [])}
    frozen_until = now + timedelta(hours=int(ds.params.get("frozen_h", 336)))

    def moved(b, p):
        return p["line_id"] != b["line_id"] or abs(_h(_t(p["fill_start"]), _t(b["fill_start"]))) > 1

    both = [(b, pub[b["order_no"]]) for b in batches if b["order_no"] in pub]
    frozen_breaks = sum(1 for b, p in both if now <= _t(p["fill_start"]) < frozen_until and moved(b, p))
    util = {u["resource"]: u["utilization"] for u in op.get("utilization", [])}
    lines = [util.get(l, 0) for l in ds.lines]
    ev_h = {"fill": 0.0, "clean": 0.0, "ext_clean": 0.0, "changeover": 0.0}
    for e in op.get("line_events", []):
        if e["line_id"] in ds.lines:
            ev_h[e["kind"]] = ev_h.get(e["kind"], 0) + _h(_t(e["start"]), _t(e["end"]))
    line_total = sum(ev_h.values())
    margins = [lim - _h(a, z) for b in batches for _l, a, z, lim in hold_phases(ds, b)]
    lo = now - timedelta(days=7)
    inc_h = sum(max(0.0, _h(max(_t(i["start"]), lo), min(_t(i["end"]), now))) for i in incidents)
    orders = orders_doc.get("orders", [])
    ex = execution(ds, baseline, now)
    v = {
        "schedule_adherence": ex["adherence"],
        "start_delay_h": round(ex["start_delay_h"], 1) if ex["start_delay_h"] is not None else None,
        "not_started": len(ex["overdue"]) if ex["available"] else None,
        "actual_throughput_days": round(ex["actual_throughput_days"], 2) if ex["actual_throughput_days"] else None,
        "actual_on_time": _actual_on_time(ds, meta),
        "on_time_share": (n - len(late)) / n if n else None,
        "late_orders": len(late),
        "late_days": round(sum(b["tardiness_h"] for b in late) / 24, 1),
        "unscheduled": len(op.get("unscheduled", [])),
        "frozen_breaks": frozen_breaks if published else None,
        "nervousness": (sum(1 for b, p in both if moved(b, p)) / len(both)) if both else None,
        "util_lines": mean(lines) if lines else None,
        "util_thaw": op.get("pool_utilization", {}).get("THAW"),
        "util_lyo": op.get("pool_utilization", {}).get("LYO"),
        "changeovers": op.get("changeovers", 0),
        "setup_share": (line_total - ev_h["fill"]) / line_total if line_total else None,
        "throughput_days": round(mean(_h(_t(b["steps"][0]["start"]), _t(b["packed"])) for b in batches) / 24, 2) if n else None,
        "hold_margin_h": round(min(margins), 1) if margins else None,
        "material_waits": sum(1 for b in batches if b.get("material_bound")),
        "incident_h": round(inc_h, 1),
        "holds": sum(1 for o in orders if o.get("hold_until") and _t(o["hold_until"]) > now),
        "rejected": sum(1 for o in orders if o.get("rejected")),
    }
    return {k: (round(x, 4) if isinstance(x, float) else x) for k, x in v.items()}


def snapshot(store, sid: str, trigger: str) -> dict | None:
    """Store the current key figures in the scenario's KPI history."""
    from kairos.data import load_dataset

    op = store.read_result(sid, "operational")
    if op is None:
        return None
    meta = store.get(sid)
    values = compute(load_dataset(store.data_dir(sid)), op, store.read_result(sid, "published"),
                     store.read_orders(sid) or {"orders": []}, store.incidents(sid), meta, store.read_result(sid, "baseline"))
    snap = {"at": time.time(), "now": meta.get("now"), "trigger": trigger, "values": values,
            "line_util": {u["resource"]: round(u["utilization"], 4) for u in op.get("utilization", []) if u["pool"] == "LINE"}}
    hist = store.read_result(sid, "kpi_history") or []
    hist.append(snap)
    store.write_result(sid, "kpi_history", hist[-1000:])
    return snap


def report(ds: Dataset, op, published, orders_doc, incidents, meta, history: list, baseline: dict | None = None) -> dict:
    return {
        "current": compute(ds, op, published, orders_doc, incidents, meta, baseline),
        "history": history,
        "definitions": [{"id": i, "label": l, "unit": u, "group": g, "better": bt, "definition": d}
                        for i, l, u, g, bt, d in DEFINITIONS],
        "not_yet": [{"label": l, "definition": d, "needs": n} for l, d, n in NOT_YET],
    }


def _actual_on_time(ds: Dataset, meta: dict):
    from .history import build_history

    return build_history(ds, meta, days=30)["summary"]["on_time_share"]

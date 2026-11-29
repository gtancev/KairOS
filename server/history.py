"""Production history: batches produced, with the times SAP reported.

Built from the SAP data the tool already holds (completed process orders and their
confirmations), so it needs no storage of its own and fills itself from S/4HANA.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean

from pharmasched.data import OPERATIONS, Dataset

STEP_OF_OP = {op: step for step, op, _t in OPERATIONS}


def _iso(d):
    return d.isoformat(timespec="minutes") if d else None


def build_history(ds: Dataset, meta: dict, baseline: dict | None = None, days: int | None = None,
                  include_open: bool = False) -> dict:
    """Completed orders (CNF, TECO) packed within the look-back, newest first.
    include_open: also the confirmed operations of orders still in process (for the Gantt)."""
    now = datetime.fromisoformat(meta["now"]) if meta.get("now") else datetime.now()
    days = int(days or ds.params.get("history_days", 365))
    since = now - timedelta(days=days)
    baseline = baseline or {}
    wc_res = {l.work_center: lid for lid, l in ds.lines.items() if l.work_center}
    wc_res.update({wc: u for u, wc in ds.unit_work_center.items() if wc})
    confs = defaultdict(list)
    for c in ds.confirmations:
        confs[c.order_no].append(c)
    orders = []
    for po in ds.process_orders:
        done = not po.open
        if (not done and not include_open) or po.order_no not in confs or po.material not in ds.materials:
            continue
        cs = sorted(confs[po.order_no], key=lambda c: c.start)
        steps = [{"step": STEP_OF_OP.get(c.operation, c.operation), "operation": c.operation,
                  "resource": wc_res.get(c.work_center, c.work_center), "work_center": c.work_center,
                  "start": _iso(c.start), "end": _iso(c.end)} for c in cs]
        ends = [c.end for c in cs if c.end]
        packed = max(ends) if done and ends else None
        if done and (packed is None or packed < since):
            continue
        m = ds.materials[po.material]
        fill = next((s for s in steps if s["step"] == "filling"), None)
        due_end = po.due  # end of the due day
        late_h = (packed - due_end).total_seconds() / 3600 if packed else None
        base = baseline.get(po.order_no, {})
        planned_pack = base.get("packaging")
        delay_h = None
        if planned_pack and packed:
            delay_h = (packed - (datetime.fromisoformat(planned_pack) + timedelta(hours=m.packaging_h))).total_seconds() / 3600
        orders.append({
            "order_no": po.order_no, "material": po.material, "description": m.description, "product_id": m.product_id,
            "format": m.fmt, "status": po.status, "done": done, "qty": po.qty,
            "line_id": fill["resource"] if fill else None,
            "start": steps[0]["start"], "packed": _iso(packed), "due": (po.due - timedelta(days=1)).date().isoformat(),
            "late_days": round(late_h / 24, 1) if late_h is not None and late_h > 0 else 0,
            "on_time": late_h is not None and late_h <= 0,
            "throughput_days": round((packed - cs[0].start).total_seconds() / 86400, 1) if packed else None,
            "delay_vs_plan_h": round(delay_h, 1) if delay_h is not None else None,
            "steps": steps,
        })
    done = [o for o in orders if o["done"]]
    done.sort(key=lambda o: o["packed"], reverse=True)
    month = defaultdict(list)
    for o in done:
        month[o["packed"][:7]].append(o)
    months = [{"month": k, "produced": len(v), "on_time_share": round(sum(o["on_time"] for o in v) / len(v), 3),
               "throughput_days": round(mean(o["throughput_days"] for o in v), 1),
               "late_days": round(sum(o["late_days"] for o in v), 1)} for k, v in sorted(month.items())]
    recent = [o for o in done if o["packed"] >= _iso(now - timedelta(days=30))]
    return {
        "now": _iso(now), "since": _iso(since), "days": days,
        "summary": {"produced": len(done),
                    "on_time_share": round(sum(o["on_time"] for o in done) / len(done), 3) if done else None,
                    "on_time_30d": round(sum(o["on_time"] for o in recent) / len(recent), 3) if recent else None,
                    "produced_30d": len(recent),
                    "throughput_days": round(mean(o["throughput_days"] for o in done), 1) if done else None,
                    "late_days": round(sum(o["late_days"] for o in done), 1)},
        "months": months, "orders": done,
        "in_process": [o for o in orders if not o["done"]] if include_open else [],
    }

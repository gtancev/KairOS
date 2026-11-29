"""Dashboard: where the shop floor cannot deliver what the supply plan expects.

Built from the current schedule, the published one, the SAP orders and the open incidents.
Read-only; meant for the planners and for the supply planning team (Kinaxis), who act on it
in their own system.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from pharmasched.data import Dataset, parse_day

GROUPS = [("THAW", "Thawing"), ("LYO", "Freeze dryers"), ("VI-VIAL", "Visual inspection vials"),
          ("VI-SYRINGE", "Visual inspection syringes"), ("PACK-VIAL", "Packaging vials"),
          ("PACK-SYRINGE", "Packaging syringes")]


def _t(x):
    return datetime.fromisoformat(x) if x else None


def _overlap(a, b, lo, hi) -> float:
    return max(0.0, (min(b, hi) - max(a, lo)).total_seconds() / 3600)


def min_throughput_h(ds: Dataset, material: str) -> int:
    """Shortest possible thaw -> packed time on the fastest suitable line, without any waiting."""
    m = ds.materials[material]
    prod = ds.products[m.product_id]
    P = ds.params
    fill = min((l.fill_h(m) for l in ds.lines.values() if ds.can_fill(l, m)), default=0)
    lyo = m.lyo_cycle_h if m.is_lyo else 0
    return prod.thaw_h + P["dispensing_h"] + prod.compounding_h + fill + lyo + m.inspection_h + m.assembly_h + m.packaging_h


def _reasons(ds: Dataset, b: dict, now: datetime, due: datetime | None) -> list:
    out = []
    if b.get("hold_until"):
        out.append(f"on hold until {b['hold_until'][:16].replace('T', ' ')}")
    if b.get("affected"):
        out.append("affected by an incident")
    if due is not None and now + timedelta(hours=min_throughput_h(ds, b["material"])) > due:
        out.append(f"due date is earlier than the shortest throughput time "
                   f"({min_throughput_h(ds, b['material']) / 24:.1f} days from now)")
    for m in b.get("materials", []):
        if m.get("shortage"):
            out.append(f"shortage of {m['component']} ({m['shortage']:g} {m['uom']})")
        elif m.get("binding") and m.get("ready"):
            out.append(f"waits for {m['component']} ({m['description']}), released {m['ready'][:10]}")
    first = min(_t(s["start"]) for s in b["steps"])
    if not out and first > now + timedelta(hours=24):
        steps = {s["step"]: s for s in b["steps"]}
        bottleneck = "freeze dryer" if "lyophilisation" in steps else "filling line"
        out.append(f"capacity: starts only {first:%d.%m. %H:%M} (thawing, {bottleneck} and inspection are booked)")
    if not out:
        out.append("capacity: the chain thaw → packed does not fit before the due date")
    return out


def build_dashboard(ds: Dataset, op: dict | None, published: dict | None, orders_doc: dict, incidents: list,
                    meta: dict, baseline: dict | None = None) -> dict:
    now = _t(meta.get("now")) or datetime.now()
    open_orders = {o["order_no"]: o for o in orders_doc.get("orders", [])}
    out = {"now": now.isoformat(timespec="minutes"), "scheduled": op is not None,
           "stale": bool(op and meta.get("data_version", 0) > op.get("data_version", 0)),
           "solved_at": (op or {}).get("solved_at"), "published_at": (published or {}).get("published_at")}
    if op is None:
        out.update({"at_risk": [], "capacity": {"weeks": [], "rows": []}, "lookahead": [], "materials": [],
                    "disruptions": {"incidents": [], "holds": [], "rejected": []}, "kpis": {},
                    "overdue": _overdue(ds, open_orders, {}, [], now)})
        return out
    batches = op["batches"]
    # 1 orders at risk: finishing after the SAP due date, or not schedulable at all
    at_risk = []
    for b in batches:
        due = parse_day(b["due"]) if b.get("due") else None
        if b.get("tardiness_h", 0) > 0:
            at_risk.append({"order_no": b["order_no"], "material": b["material"], "description": b["description"],
                            "product_id": b["product_id"], "status": b.get("status"), "due": b.get("due"),
                            "packed": b["packed"], "late_h": b["tardiness_h"], "line_id": b["line_id"],
                            "reasons": _reasons(ds, b, now, due)})
    for u in op.get("unscheduled", []):
        o = open_orders.get(u["order_no"], {})
        at_risk.append({"order_no": u["order_no"], "material": u["material"],
                        "description": ds.materials[u["material"]].description if u["material"] in ds.materials else "",
                        "product_id": ds.materials[u["material"]].product_id if u["material"] in ds.materials else "",
                        "status": o.get("status"), "due": o.get("due"), "packed": None, "late_h": None,
                        "line_id": None, "reasons": [f"not schedulable: {u['reason']}"]})
    at_risk.sort(key=lambda r: (r["late_h"] is not None, -(r["late_h"] or 0)))

    # 2 capacity per week of the window: busy / available hours per line and per equipment group
    w0 = _t(op["month_start"]).replace(hour=0, minute=0)
    w0 -= timedelta(days=w0.weekday())
    w_end = _t(op["month_end"])
    weeks = []
    while w0 < w_end:
        weeks.append((w0, w0 + timedelta(days=7)))
        w0 += timedelta(days=7)
    busy = defaultdict(list)  # resource -> [(start, end)]
    for b in batches:
        for s in b["steps"]:
            if s["resource"] not in ds.lines:
                busy[s["resource"]].append((_t(s["start"]), _t(s["end"])))
    for e in op.get("line_events", []):
        if e["line_id"] in ds.lines:
            busy[e["line_id"]].append((_t(e["start"]), _t(e["end"])))
    down = {r: [(_t(a), _t(z)) for a, z in ws] for r, ws in op.get("downtime", {}).items()}

    def load(resources: list, lo, hi):
        b = sum(_overlap(a, z, lo, hi) for r in resources for a, z in busy.get(r, []))
        av = sum((hi - lo).total_seconds() / 3600 - sum(_overlap(a, z, lo, hi) for a, z in down.get(r, []))
                 for r in resources)
        return {"busy_h": round(b), "avail_h": round(av), "load": round(b / av, 3) if av > 0 else None}

    rows = [{"id": l.line_id, "label": f"{l.line_id} {l.name}", "kind": "line",
             "weeks": [load([l.line_id], lo, hi) for lo, hi in weeks]} for l in ds.lines.values()]
    for pool, label in GROUPS:
        us = ds.units_in(pool)
        if us:
            rows.append({"id": pool, "label": f"{label} ({len(us)})", "kind": "group",
                         "weeks": [load(us, lo, hi) for lo, hi in weeks]})
    capacity = {"weeks": [lo.date().isoformat() for lo, _ in weeks], "rows": rows}

    # look-ahead: firmed planned orders after the window, per week and format
    la = defaultdict(lambda: {"VIAL": 0, "LYO": 0, "PFS": 0})
    for p in op.get("lookahead", []):
        st = _t(p["start"])
        wk = (st - timedelta(days=st.weekday())).date().isoformat()
        la[wk][p["format"]] += 1
    lookahead = [{"week": k, **v, "total": sum(v.values())} for k, v in sorted(la.items())]

    # 3 material readiness: components not released yet, or short, for scheduled orders
    mats = []
    for b in batches:
        start_of = {s["step"]: _t(s["start"]) for s in b["steps"]}
        for m in b.get("materials", []):
            step = {"THAW": "thaw", "DISPENSING": "dispensing", "FILLING": "filling", "ASSEMBLY": "assembly",
                    "PACKAGING": "packaging"}.get(m["step"], "packaging")
            need = start_of.get(step) or start_of.get("packaging")
            pending = [l for l in m["lots"] if not l["released"]]
            if not (m.get("shortage") or pending):
                continue
            ready = _t(m["ready"]) if m.get("ready") else None
            slack = (need - ready).total_seconds() / 3600 if (ready and need) else None
            mats.append({"order_no": b["order_no"], "material": b["material"], "component": m["component"],
                         "description": m["description"], "step": m["step"],
                         "lots": [{"lot": l["lot"], "status": l["status"], "release_date": l["release_date"]} for l in pending],
                         "shortage": m.get("shortage", 0), "needed": need.isoformat(timespec="minutes") if need else None,
                         "ready": m.get("ready"), "slack_h": round(slack) if slack is not None else None,
                         "critical": bool(m.get("shortage")) or (slack is not None and slack < 24) or m.get("binding", False)})
    mats.sort(key=lambda r: (not r["critical"], r["needed"] or ""))

    # 5 disruptions
    open_inc = [i for i in incidents if _t(i["end"]) > now]
    affected = {b["order_no"] for b in batches if b.get("affected")}
    holds = [{"order_no": o["order_no"], "material": o["material"], "until": o["hold_until"], "reason": o.get("hold_reason")}
             for o in open_orders.values() if o.get("hold_until") and _t(o["hold_until"]) > now]
    rejected = [{"order_no": o["order_no"], "material": o["material"], "reason": o.get("reject_reason"),
                 "status": o.get("status")} for o in open_orders.values() if o.get("rejected")]
    disruptions = {"incidents": [{**i, "open_h": round(max(0, (now - _t(i["start"])).total_seconds() / 3600))}
                                 for i in open_inc],
                   "affected": sorted(affected), "holds": holds, "rejected": rejected}

    # 6 key figures
    n = len(batches)
    late = [b for b in batches if b.get("tardiness_h", 0) > 0]
    pub = {b["order_no"]: b for b in (published or {}).get("batches", [])}
    moved = sum(1 for b in batches if b["order_no"] in pub and
                (pub[b["order_no"]]["line_id"] != b["line_id"] or
                 abs((_t(pub[b["order_no"]]["fill_start"]) - _t(b["fill_start"])).total_seconds()) > 3600))
    line_util = {u["resource"]: round(u["utilization"], 3) for u in op.get("utilization", []) if u["pool"] == "LINE"}
    kpis = {"open_orders": len(open_orders), "scheduled": n, "unscheduled": len(op.get("unscheduled", [])),
            "on_time_share": round((n - len(late)) / n, 3) if n else None, "late_orders": len(late),
            "late_days": round(sum(b["tardiness_h"] for b in late) / 24, 1),
            "line_utilization": line_util, "changeovers": op.get("changeovers", 0),
            "moved_since_publish": moved if published else None, "new_since_publish":
                sum(1 for b in batches if b["order_no"] not in pub) if published else None,
            "frozen": sum(1 for b in batches if b.get("frozen")), "lookahead_orders": len(op.get("lookahead", [])),
            "horizon_days": op.get("horizon_days")}
    out.update({"at_risk": at_risk, "capacity": capacity, "lookahead": lookahead, "materials": mats,
                "disruptions": disruptions, "kpis": kpis,
                "adherence": _adherence(ds, baseline, now),
                "overdue": _overdue(ds, open_orders, {b["order_no"]: b for b in batches}, op.get("unscheduled", []), now)})
    return out


def _overdue(ds: Dataset, open_orders: dict, by_no: dict, unscheduled: list, now: datetime) -> dict:
    """Open process orders whose SAP due date (end of the basic finish day) has already passed."""
    unsched = {u["order_no"]: u["reason"] for u in unscheduled}
    rows = []
    for no, o in open_orders.items():
        if not o.get("due"):
            continue
        due_end = parse_day(o["due"])
        if due_end > now:
            continue
        b = by_no.get(no)
        mat = ds.materials.get(o["material"])
        row = {"order_no": no, "material": o["material"], "description": mat.description if mat else "",
               "product_id": mat.product_id if mat else "", "status": o.get("status"), "due": o["due"],
               "overdue_days": round((now - due_end).total_seconds() / 86400, 1), "packed": None,
               "late_days": None, "progress": None, "steps_done": 0, "steps": 0, "note": None}
        if o.get("rejected"):
            row["note"] = "rejected: cancel or replace in SAP"
        elif b:
            steps = b["steps"]
            started = [s for s in steps if _t(s["start"]) < now]
            running = next((s for s in steps if _t(s["start"]) <= now < _t(s["end"])), None)
            row.update({"packed": b["packed"], "late_days": round(b.get("tardiness_h", 0) / 24, 1),
                        "steps_done": len([s for s in steps if _t(s["end"]) <= now]), "steps": len(steps),
                        "progress": f"running: {running['step']}" if running else
                                    (f"after {started[-1]['step']}" if started else "not started")})
            if _t(b["packed"]) <= now:  # done according to the plan, but SAP has not confirmed it
                row["progress"] = "packed per plan"
                row["note"] = "SAP confirmation (CNF) missing"
        else:
            row["note"] = f"not schedulable: {unsched[no]}" if no in unsched else "not in the schedule"
        rows.append(row)
    rows.sort(key=lambda r: -r["overdue_days"])
    return {"orders": rows, "count": len(rows),
            "not_started": sum(1 for r in rows if r["progress"] == "not started"),
            "in_process": sum(1 for r in rows if r["progress"] and r["progress"] not in ("not started", "packed per plan")),
            "unconfirmed": sum(1 for r in rows if r["progress"] == "packed per plan"),
            "oldest_days": rows[0]["overdue_days"] if rows else None,
            "total_days": round(sum(r["overdue_days"] for r in rows), 1)}


def _adherence(ds: Dataset, baseline: dict | None, now: datetime) -> dict:
    from .kpis import execution

    ex = execution(ds, baseline, now)
    late = sorted((d for d in ex["deviations"] if d["delay_h"] > ex["tolerance_h"]), key=lambda d: -d["delay_h"])
    out = {"available": ex["available"], "tolerance_h": ex["tolerance_h"], "share": ex["adherence"],
           "start_delay_h": ex["start_delay_h"], "confirmed": len(ex["deviations"]), "late": late[:15],
           "overdue": sorted(ex["overdue"], key=lambda d: -d["overdue_h"])[:15]}
    if not ex["available"]:
        out["note"] = ("No confirmations from SAP yet. Fetch them on the SAP interface page (or run a demo day): the plan "
                       "then starts from what was actually reported.")
    return out

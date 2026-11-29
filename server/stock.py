"""Component stock monitor for the scheduled window and the look-ahead.

Supply: released lots now, lots in quality inspection and planned receipts at their expected
release date (blocked lots never count). Demand: the components of the scheduled orders at the
start of the step that consumes them, and of the firmed planned orders after the window at their
start date (estimate). Finished-goods coverage is the supply planning system's job and not shown.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from pharmasched.data import Dataset

STEP = {"THAW": "thaw", "DISPENSING": "dispensing", "FILLING": "filling", "ASSEMBLY": "assembly", "PACKAGING": "packaging"}


def _t(x):
    return datetime.fromisoformat(x) if x else None


def _iso(d):
    return d.isoformat(timespec="minutes") if d else None


def build_stock(ds: Dataset, op: dict | None, meta: dict) -> dict:
    now = _t(meta.get("now")) or datetime.now()
    w_end = _t(op["month_end"]) if op else now + timedelta(days=int(ds.params.get("horizon_days", 42)))
    h_end = w_end + timedelta(days=int(ds.params.get("lookahead_days", 56)))
    days = max(1, (w_end - now).days)

    # demand events: (time, qty, order, kind)
    demand = defaultdict(list)
    lot_needs = defaultdict(list)  # (component, lot) -> [(time, order)]
    for b in (op or {}).get("batches", []):
        start = {s["step"]: _t(s["start"]) for s in b["steps"]}
        for m in b.get("materials", []):
            t = start.get(STEP.get(m["step"], "packaging")) or start.get("packaging")
            if t is None or t < now:
                continue  # already consumed
            demand[m["component"]].append((t, m["qty"], b["order_no"], "scheduled"))
            for l in m["lots"]:
                lot_needs[m["component"], l["lot"]].append((t, b["order_no"]))
    for p in (op or {}).get("lookahead", []):
        for it in ds.bom.get(p["material"], []):
            demand[it.component].append((_t(p["start"]), it.qty, p["planned_order"], "planned"))

    lots = defaultdict(list)
    for l in ds.lots:
        lots[l.component].append(l)

    rows = []
    for comp, c in sorted(ds.components.items()):
        ls = lots.get(comp, [])
        evs = sorted(demand.get(comp, []), key=lambda e: e[0])
        if not ls and not evs:
            continue
        unres = sum(l.qty for l in ls if l.status == "UNRESTRICTED" or (not l.status and l.release_date <= now))
        quality = sum(l.qty for l in ls if l.status == "QUALITY")
        planned = sum(l.qty for l in ls if l.status == "PLANNED" or (not l.status and l.release_date > now))
        blocked = sum(l.qty for l in ls if l.status == "BLOCKED")
        receipts = sorted((max(l.release_date, now), l.qty) for l in ls
                          if l.usable and l.status != "UNRESTRICTED" and not (not l.status and l.release_date <= now))
        need_w = sum(q for t, q, _o, k in evs if k == "scheduled")
        need_la = sum(q for t, q, _o, k in evs if k == "planned")
        # walk through receipts and consumption in time order
        bal, bal_sched, released_only = unres, unres, unres  # all demand / scheduled orders only
        first_short, first_short_sched, first_qc = None, None, None
        day = now.replace(hour=0, minute=0)
        merged = sorted([(t, q, "in") for t, q in receipts] + [(t, q, k) for t, q, _o, k in evs],
                        key=lambda e: (e[0], e[2] != "in"))
        series = []
        for t, q, kind in merged:
            while day <= t and day <= h_end:
                series.append(round(bal, 3))
                day += timedelta(days=1)
            if kind == "in":
                bal += q
                bal_sched += q
                continue
            bal -= q
            if bal < -1e-6 and first_short is None:
                first_short = t
            if kind == "scheduled":
                bal_sched -= q
                released_only -= q
                if bal_sched < -1e-6 and first_short_sched is None:
                    first_short_sched = t
                if released_only < -1e-6 and first_qc is None:
                    first_qc = t
        while day <= h_end:
            series.append(round(bal, 3))
            day += timedelta(days=1)
        daily = need_w / days
        # the scheduled orders are firm; demand of planned orders (look-ahead) is an estimate
        if first_short_sched:
            status = "short"
        elif first_qc:
            status = "qc"
        elif first_short:
            status = "lookahead_short"
        else:
            status = "ok"
        rows.append({
            "component": comp, "description": c.description, "kind": c.kind, "uom": c.uom,
            "unrestricted": round(unres, 3), "quality": round(quality, 3), "planned": round(planned, 3),
            "blocked": round(blocked, 3), "need_window": round(need_w, 3), "need_lookahead": round(need_la, 3),
            "end_balance": round(bal, 3), "first_shortage": _iso(first_short_sched or first_short),
            "needs_qc_from": _iso(first_qc),
            "coverage_days": round(unres / daily, 1) if daily > 0 else None, "status": status, "series": series,
            "next_release": _iso(receipts[0][0]) if receipts else None,
        })
    order = {"short": 0, "qc": 1, "lookahead_short": 2, "ok": 3}
    rows.sort(key=lambda r: (order[r["status"]], r["first_shortage"] or r["needs_qc_from"] or "9", r["component"]))

    # QC pipeline: lots still to be released, and when the schedule first needs them
    pipeline = []
    for l in ds.lots:
        if l.status in ("QUALITY", "PLANNED") and l.release_date <= h_end:
            needs = sorted(lot_needs.get((l.component, l.lot), []))
            first = needs[0] if needs else None
            slack = (first[0] - l.release_date).total_seconds() / 3600 if first else None
            pipeline.append({"component": l.component, "description": ds.components[l.component].description
                             if l.component in ds.components else "", "lot": l.lot, "status": l.status, "qty": l.qty,
                             "release_date": _iso(l.release_date), "overdue": l.release_date < now,
                             "first_need": _iso(first[0]) if first else None, "first_order": first[1] if first else None,
                             "orders": len({o for _t2, o in needs}), "slack_h": round(slack) if slack is not None else None})
    pipeline.sort(key=lambda r: (r["first_need"] is None, r["slack_h"] if r["slack_h"] is not None else 1e9, r["release_date"]))

    # expiry: lots expiring before their planned use, or soon
    expiry = []
    soon = now + timedelta(days=90)
    for l in ds.lots:
        if l.expiry is None or l.status == "BLOCKED":
            continue
        needs = sorted(lot_needs.get((l.component, l.lot), []))
        after = [o for t, o in needs if t > l.expiry]
        if after or l.expiry <= soon:
            expiry.append({"component": l.component, "lot": l.lot, "status": l.status, "qty": l.qty,
                           "expiry": l.expiry.date().isoformat(), "expired": l.expiry <= now,
                           "days_left": (l.expiry - now).days, "used_after_expiry": after})
    expiry.sort(key=lambda r: (not r["used_after_expiry"], r["expiry"]))

    # drug substance: frozen stock, coverage, thaw slots booked
    thaws = defaultdict(int)
    for b in (op or {}).get("batches", []):
        st = next((s for s in b["steps"] if s["step"] == "thaw"), None)
        if st and now <= _t(st["start"]) < w_end:
            thaws[b["product_id"]] += 1
    ds_rows = []
    for r in rows:
        if r["kind"] == "DRUG_SUBSTANCE":
            pid = r["component"].replace("DS-", "")
            ds_rows.append({**{k: r[k] for k in ("component", "description", "uom", "unrestricted", "quality", "planned",
                                                 "need_window", "coverage_days", "next_release", "status")},
                            "product": ds.products[pid].name if pid in ds.products else pid, "thaws_booked": thaws.get(pid, 0)})
    blocked = [{"component": l.component, "lot": l.lot, "qty": l.qty, "uom": ds.components[l.component].uom
                if l.component in ds.components else "", "release_date": _iso(l.release_date)}
               for l in ds.lots if l.status == "BLOCKED"]
    return {
        "now": _iso(now), "window_end": _iso(w_end), "horizon_end": _iso(h_end), "scheduled": op is not None,
        "summary": {"short": sum(r["status"] == "short" for r in rows), "qc_dependent": sum(r["status"] == "qc" for r in rows),
                    "lookahead_short": sum(r["status"] == "lookahead_short" for r in rows),
                    "late_releases": sum(1 for p in pipeline if p["slack_h"] is not None and p["slack_h"] < 24),
                    "expiring_before_use": sum(1 for e in expiry if e["used_after_expiry"]),
                    "blocked_lots": len(blocked)},
        "components": rows, "pipeline": pipeline, "expiry": expiry, "drug_substance": ds_rows, "blocked": blocked,
    }

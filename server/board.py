"""Line board: what every line and equipment unit does at the planning time, campaign and
media-fill status per line, hold-time clocks of the batches in process, and the work in progress.

Until SAP confirmations are read, "now" is the planning time and the state comes from the
schedule, not from the shop floor.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from kairos.data import Dataset

from .kpis import hold_phases

POOL_LABEL = {"THAW": "Thawing", "DISP": "Dispensing", "VESSEL": "Compounding vessels", "RECV": "Storage vessels", "LYO": "Freeze dryers",
              "VI-VIAL": "Visual inspection vials", "VI-SYRINGE": "Visual inspection syringes", "VI-LYO": "Visual inspection lyo", "ASSEMBLY": "Assembly",
              "PACK-VIAL": "Packaging vials", "PACK-SYRINGE": "Packaging syringes"}
EVENT_LABEL = {"clean": "cleaning + sterilisation", "ext_clean": "extended cleaning", "changeover": "container changeover"}


def _t(x):
    return datetime.fromisoformat(x) if x else None


def _iso(d):
    return d.isoformat(timespec="minutes") if d else None


def build_board(ds: Dataset, op: dict | None, meta: dict) -> dict:
    now = _t(meta.get("now")) or datetime.now()
    if not op:
        return {"now": _iso(now), "scheduled": False, "lines": [], "equipment": [], "holds": [], "wip": []}
    camp = int(ds.params["campaign_size"])
    batches = op["batches"]
    by_res = {}
    for b in batches:
        for s in b["steps"]:
            by_res.setdefault(s["resource"], []).append((_t(s["start"]), _t(s["end"]), b, s["step"]))
    for v in by_res.values():
        v.sort(key=lambda x: x[0])
    down = {r: [(_t(d["start"]), _t(d["end"]), d["kind"], d["reason"]) for d in evs]
            for r, evs in (op.get("downtime_events") or {}).items()}

    lines = []
    for lid, line in ds.lines.items():
        evs = sorted((_t(e["start"]), _t(e["end"]), e) for e in op.get("line_events", []) if e["line_id"] == lid)
        fills = [(a, z, b) for a, z, b, st in by_res.get(lid, []) if st == "filling"]
        state, detail, until, batch = "idle", "", None, None
        cur = next(((a, z, b) for a, z, b in fills if a <= now < z), None)
        if cur:
            state, until, batch = "filling", cur[1], cur[2]
            detail = f"{cur[2]['order_no']} · {cur[2]['description']}"
        else:
            e = next((x for x in evs if x[2]["kind"] != "fill" and x[0] <= now < x[1]), None)
            d = next((x for x in down.get(lid, []) if x[0] <= now < x[1]), None)
            if e:
                state, until, detail = e[2]["kind"], e[1], EVENT_LABEL.get(e[2]["kind"], e[2]["kind"]) + (
                    f" ({e[2]['detail']})" if e[2].get("detail") else "")
            elif d:
                state, until, detail = d[2].lower(), d[1], d[3]
        nxt = next(((a, z, b) for a, z, b in fills if a > now), None)
        # campaign: batches since the last extended cleaning
        start_count = int((op.get("line_start") or {}).get(lid, {}).get("count", 0))
        count, seen_ext = start_count, False
        for a, z, e in evs:
            if a > now:
                break
            if e["kind"] == "fill":
                count += 1
            elif e["kind"] == "ext_clean" and z <= now:
                count, seen_ext = 0, True
        next_ext = next((a for a, z, e in evs if e["kind"] == "ext_clean" and a >= now), None)
        mfs = [m for m in ds.media_fills(lid)]
        last_mf = max((m.end for m in mfs if m.end <= now), default=None)
        next_mf = min((m.start for m in mfs if m.start > now), default=None)
        maint = sorted((d.start, d.end) for d in ds.downtime if d.resource == lid and d.kind == "MAINTENANCE" and d.end > now)
        lines.append({
            "line_id": lid, "name": line.name, "line_type": line.line_type, "state": state, "detail": detail,
            "until": _iso(until), "batch": batch["order_no"] if batch else None,
            "product_id": batch["product_id"] if batch else None,
            "next": {"order_no": nxt[2]["order_no"], "description": nxt[2]["description"], "start": _iso(nxt[0])} if nxt else None,
            "campaign": {"count": count % camp if seen_ext else count, "size": camp, "next_ext_clean": _iso(next_ext)},
            "media_fill": {"last": _iso(last_mf), "next": _iso(next_mf),
                           "days_since": (now - last_mf).days if last_mf else None,
                           "limit_days": int(ds.params.get("media_fill_max_interval_days", 190))},
            "next_maintenance": {"start": _iso(maint[0][0]), "end": _iso(maint[0][1])} if maint else None,
            "fills_next_24h": sum(1 for a, z, b in fills if now <= a < now + timedelta(hours=24)),
        })

    equipment = []
    for pool, label in POOL_LABEL.items():
        units = []
        for u in ds.units_in(pool):
            occ = by_res.get(u, [])
            cur = next((x for x in occ if x[0] <= now < x[1]), None)
            d = next((x for x in down.get(u, []) if x[0] <= now < x[1]), None)
            nxt = next((x for x in occ if x[0] > now), None)
            units.append({"unit": u, "name": ds.label(u), "state": "busy" if cur else (d[2].lower() if d else "idle"),
                          "order_no": cur[2]["order_no"] if cur else None, "step": cur[3] if cur else None,
                          "product_id": cur[2]["product_id"] if cur else None,
                          "until": _iso(cur[1] if cur else d[1] if d else None),
                          "reason": d[3] if (d and not cur) else None,
                          "next": {"order_no": nxt[2]["order_no"], "step": nxt[3], "start": _iso(nxt[0])} if nxt else None})
        if units:
            equipment.append({"pool": pool, "label": label, "units": units})

    holds, wip = [], []
    for b in batches:
        first = _t(b["steps"][0]["start"])
        packed = _t(b["packed"])
        for label, a, z, lim in hold_phases(ds, b):
            planned = (z - a).total_seconds() / 3600
            active = a <= now < z
            soon = now <= a < now + timedelta(hours=72)
            if not (active or (soon and planned > 0.8 * lim)):
                continue
            elapsed = max(0.0, (now - a).total_seconds() / 3600) if active else 0.0
            holds.append({"order_no": b["order_no"], "description": b["description"], "product_id": b["product_id"],
                          "hold": label, "start": _iso(a), "end": _iso(z), "limit_h": lim,
                          "planned_h": round(planned, 1), "elapsed_h": round(elapsed, 1),
                          "remaining_h": round(lim - elapsed, 1), "active": active,
                          "level": "over" if planned > lim else "tight" if planned > 0.8 * lim else "ok"})
        if first <= now < packed:
            running = [s for s in b["steps"] if _t(s["start"]) <= now < _t(s["end"])]
            nxt = next((s for s in b["steps"] if _t(s["start"]) > now), None)
            wip.append({"order_no": b["order_no"], "description": b["description"], "product_id": b["product_id"],
                        "status": b.get("status"), "due": b.get("due"), "late": b.get("late"),
                        "current": [{"step": s["step"], "resource": s["resource"], "end": s["end"]} for s in running],
                        "next": {"step": nxt["step"], "resource": nxt["resource"], "start": nxt["start"]} if nxt else None,
                        "packed": b["packed"]})
    holds.sort(key=lambda h: (not h["active"], h["remaining_h"] if h["active"] else 0.0, h["start"]))
    wip.sort(key=lambda w: w["packed"])
    from .rolling import feedback_active
    live = feedback_active(ds)
    return {"now": _iso(now), "scheduled": True, "live": live, "follow_real_time": bool(meta.get("follow_real_time")),
            "products": op.get("products", {}), "lines": lines,
            "equipment": equipment, "holds": holds, "wip": wip}

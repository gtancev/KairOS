"""Rolling planning: planning time ("now"), frozen zone with disruptions, carry-over
from the previous month, and rolling the horizon forward by one month.

The frozen zone is deliberately not absolute. Published orders that fill within
`frozen_h` of now stay where they are, except
  * orders hit by an incident (equipment down) or on hold (deviation, QA),
  * orders the planner explicitly unfroze,
  * and, if the freeze still cannot be kept, it becomes a strong target (reported).
Beyond the frozen zone, moving a published order costs a little (stability).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from pharmasched.data import Dataset, Downtime, add_months, month_start
from pharmasched.materials import reserve
from pharmasched.operational import Order


def when(x):
    return datetime.fromisoformat(x) if x else None


def apply_incidents(ds: Dataset, incidents: list, now: datetime | None, prev: dict | None) -> None:
    """Incidents become downtime of their resource. A step that was already running on
    that resource when the incident started (it started before now) finishes first."""
    # on a filling line, a fill that has started is followed by its cleaning: one block
    clean_end = {}
    for ev in (prev or {}).get("line_events", []):
        if ev["kind"] in ("clean", "ext_clean"):
            k = (ev["line_id"], ev["batch_id"])
            clean_end[k] = max(clean_end.get(k, ev["end"]), ev["end"])
    for inc in incidents:
        s, e = when(inc["start"]), when(inc["end"])
        if prev and now:
            for b in prev.get("batches", []):
                for st in b["steps"]:
                    a, z = when(st["start"]), when(st["end"])
                    if st["step"] == "filling":
                        z = max(z, when(clean_end.get((st["resource"], b["order_no"]), st["end"])))
                    if st["resource"] == inc["resource"] and a < now and a < s < z:
                        s = z
        if e > s:
            ds.downtime.append(Downtime(inc["resource"], s, e, f"Incident: {inc['reason']}", "INCIDENT", derived=True))


def carry_over(ds: Dataset, month: str, prev_month_result: dict | None) -> dict:
    """Steps of the previous month that run into this month's window block their
    resources; each line starts with the container and campaign count it ended with.
    Returns line_start {line: {container, count}}."""
    if not prev_month_result:
        return {}
    window = month_start(month) - timedelta(hours=int(ds.params["pre_thaw_h"]))
    for b in prev_month_result.get("batches", []):
        for st in b["steps"]:
            a, z = when(st["start"]), when(st["end"])
            if z > window and st["resource"] in set(ds.units) | set(ds.lines):
                ds.downtime.append(Downtime(st["resource"], max(a, window), z,
                                            f"{b['order_no']} {st['step']} (previous month)", "CARRY_OVER", derived=True))
    for e in prev_month_result.get("line_events", []):
        a, z = when(e["start"]), when(e["end"])
        if e["kind"] != "fill" and z > window and e["line_id"] in ds.lines:
            ds.downtime.append(Downtime(e["line_id"], max(a, window), z, f"{e['kind'].replace('_', ' ')} (previous month)",
                                        "CARRY_OVER", derived=True))
    camp = int(ds.params["campaign_size"])
    start = {}
    by_line = defaultdict(list)
    for e in prev_month_result.get("line_events", []):
        if e["line_id"] in ds.lines:
            by_line[e["line_id"]].append(e)
    cont = {b["order_no"]: b.get("container") for b in prev_month_result.get("batches", [])}
    for lid, evs in by_line.items():
        evs.sort(key=lambda e: (e["start"], e["kind"] != "fill"))
        fills = [e for e in evs if e["kind"] == "fill"]
        if not fills:
            continue
        since_ext = 0
        for e in evs:
            if e["kind"] == "fill":
                since_ext += 1
            elif e["kind"] == "ext_clean":
                since_ext = 0
        start[lid] = {"container": cont.get(fills[-1]["batch_id"]), "count": since_ext % camp}
    return start


def build_orders(doc: dict, published: dict | None, now: datetime | None, frozen_h: int,
                 incidents: list) -> tuple:
    """Process orders -> solver Orders with freeze pins and stability targets.
    Returns (orders, frozen, affected, cancelled)."""
    pub = {b["order_no"]: b for b in (published or {}).get("batches", [])}
    frozen_until = now + timedelta(hours=frozen_h) if now else None
    windows = [(i["resource"], when(i["start"]), when(i["end"])) for i in incidents]
    orders, frozen, affected, cancelled = [], set(), set(), []
    for o in doc["orders"]:
        if o.get("status") == "cancelled":
            cancelled.append(o["order_no"])
            continue
        b = pub.get(o["order_no"])
        hold = when(o.get("hold_until"))
        hit = bool(hold and (not now or hold > now))
        if b and not hit:
            for st in b["steps"]:
                a, z = when(st["start"]), when(st["end"])
                if any(r == st["resource"] and a < e and s < z for r, s, e in windows):
                    hit = True
                    break
        if hit:
            affected.add(o["order_no"])
        pin_line, pin_fill = o.get("pin_line"), when(o.get("pin_fill_start"))
        target = None
        if b and not hit and not pin_fill and not o.get("not_before"):
            fill = when(b["fill_start"])
            if now and now <= fill < frozen_until and not o.get("unfrozen"):
                pin_line, pin_fill = b["line_id"], fill
                frozen.add(o["order_no"])
            else:
                target = fill
        orders.append(Order(o["order_no"], o["material"], o.get("planned_line"), pin_line, pin_fill,
                            when(o.get("not_before")), hold, target))
    return orders, frozen, affected, cancelled


def roll_forward(store, sid: str) -> dict:
    """Close the first month of the horizon: its production goes into stock, its component
    use is taken off the lots, its demand leaves the horizon and a new month is added."""
    from pharmasched.data import load_dataset

    ds = load_dataset(store.data_dir(sid))
    months = ds.months()
    if len(months) < 2:
        raise ValueError("nothing to roll: the horizon has fewer than two months")
    m, nxt = months[0], months[1]
    op = store.read_result(sid, f"operational_{m}")
    tac = store.read_result(sid, "tactical")
    if op:
        made = [(b["order_no"], b["material"]) for b in op["batches"]]
    elif tac:
        made = [(f"{m}-{i}", r["material"]) for i, r in enumerate(r for r in tac["plan"] if r["month"] == m)
                for _ in range(int(r["batches"]))]
    else:
        made = []
    produced = Counter(mat for _, mat in made)

    # stock: + production - demand of the closed month (no negative stock; unmet demand is lost)
    inv = store.read_table(sid, "inventory")
    for r in inv["rows"]:
        mat = r["material"]
        units = ds.materials[mat].batch_units if mat in ds.materials else 0
        new = float(r["on_hand_units"]) + produced.get(mat, 0) * units - ds.demand.get((mat, m), 0.0)
        r["on_hand_units"] = str(round(max(0.0, new)))
    # component lots: take off what the closed month's batches used (FIFO, as reserved)
    used = Counter()
    for items in reserve(ds, m, made).values():
        for it in items:
            for u in it["lots"]:
                used[it["component"], u["lot"]] += u["qty"]
    lots = store.read_table(sid, "lots")
    keep = []
    for r in lots["rows"]:
        q = float(r["qty"]) - used.get((r["component"], r["lot"]), 0)
        if q > 1e-6:
            r["qty"] = str(round(q, 3))
            keep.append(r)
    # demand: the closed month leaves, a new last month comes in (same month a year earlier +3 %)
    dem = store.read_table(sid, "demand")
    rows = [r for r in dem["rows"] if r["month"] != m]
    last = max(r["month"] for r in rows)
    new_m = add_months(last, 1)
    year_ago = add_months(new_m, -12)
    by = {(r["material"], r["month"]): float(r["demand_units"]) for r in dem["rows"]}
    for mat in sorted({r["material"] for r in rows}):
        base = by.get((mat, year_ago), by.get((mat, last), 0.0))
        rows.append({"material": mat, "month": new_m, "demand_units": str(round(base * 1.03))})

    store.write_table(sid, "inventory", inv)
    store.write_table(sid, "lots", {"columns": lots["columns"], "rows": keep})
    store.write_table(sid, "demand", {"columns": dem["columns"], "rows": rows})
    meta = store.get(sid)
    meta["now"] = month_start(nxt).isoformat(timespec="minutes")
    meta.setdefault("history", []).append({"month": m, "batches": len(made), "rolled_at": datetime.now().isoformat(timespec="seconds")})
    store._save_meta(sid, meta)
    return {"closed": m, "first_month": nxt, "new_month": new_m, "batches_closed": len(made),
            "lots_consumed": len(used)}

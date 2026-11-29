"""Rolling shop-floor planning: planning time ("now"), process orders from SAP with the
planner's decisions, frozen zone with disruptions, carry-over of completed orders, and a
demo simulation of what SAP would report as time passes.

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

from pharmasched.data import Dataset, Downtime, parse_day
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


def carry_over(ds: Dataset, origin: datetime, prev: dict | None, keep: set, now: datetime | None = None) -> dict:
    """Orders of the previous schedule that are no longer scheduled (confirmed in SAP, or
    rejected) but whose steps or cleanings run past the window origin block their resources.
    Each line starts with the container and campaign count it had after them.
    keep: order numbers scheduled again; now: steps of dropped orders that had not started by then
    (a rejected batch) block nothing. Returns line_start {line: {container, count}}."""
    if not prev:
        return {}
    gone = {b["order_no"] for b in prev.get("batches", [])} - keep
    for b in prev.get("batches", []):
        if b["order_no"] not in gone:
            continue
        for st in b["steps"]:
            a, z = when(st["start"]), when(st["end"])
            if now is not None and a >= now:
                continue
            if z > origin and st["resource"] in set(ds.units) | set(ds.lines):
                ds.downtime.append(Downtime(st["resource"], max(a, origin), z,
                                            f"{b['order_no']} {st['step']} (completed order)", "CARRY_OVER", derived=True))
    # cleanings after a fill that had started still happen, even for a rejected batch
    started = {e["batch_id"] for e in prev.get("line_events", []) if e["kind"] == "fill" and (now is None or when(e["start"]) < now)}
    for e in prev.get("line_events", []):
        a, z = when(e["start"]), when(e["end"])
        if e.get("batch_id") in gone and e.get("batch_id") not in started:
            continue
        if e.get("batch_id") in gone and e["kind"] != "fill" and z > origin and e["line_id"] in ds.lines:
            ds.downtime.append(Downtime(e["line_id"], max(a, origin), z, f"{e['kind'].replace('_', ' ')} (completed order)",
                                        "CARRY_OVER", derived=True))
    camp = int(ds.params["campaign_size"])
    start = {}
    by_line = defaultdict(list)
    for e in prev.get("line_events", []):
        if e["line_id"] in ds.lines and e.get("batch_id") in gone and e.get("batch_id") in started:
            by_line[e["line_id"]].append(e)
    cont = {b["order_no"]: b.get("container") for b in prev.get("batches", [])}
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


def rebase_hint(prev: dict | None, origin: datetime) -> dict | None:
    """Placements of the previous schedule in hours of the new window (its origin moved)."""
    if not prev or "origin" not in prev:
        return None
    shift = round((when(prev["origin"]) - origin).total_seconds() / 3600)
    out = {}
    for b in prev.get("batches", []):
        h = dict(b.get("h") or {})
        for k, v in list(h.items()):
            if k.endswith("_s"):
                h[k] = v + shift
        if h:
            out[b["order_no"]] = h
    return out or None


def build_orders(doc: dict, published: dict | None, now: datetime | None, frozen_h: int,
                 incidents: list) -> tuple:
    """Process orders -> solver Orders with freeze pins and stability targets.
    Returns (orders, frozen, affected, cancelled)."""
    pub = {b["order_no"]: b for b in (published or {}).get("batches", [])}
    frozen_until = now + timedelta(hours=frozen_h) if now else None
    windows = [(i["resource"], when(i["start"]), when(i["end"])) for i in incidents]
    orders, frozen, affected, cancelled = [], set(), set(), []
    for o in doc["orders"]:
        if o.get("rejected"):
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
                            when(o.get("not_before")), hold, target, parse_day(o["due"]) if o.get("due") else None,
                            o.get("status", "")))
    orders.sort(key=lambda x: (x.due or datetime.max, x.order_no))  # earlier due dates draw materials first
    return orders, frozen, affected, cancelled


def simulate_sap(store, sid: str, days: float) -> dict:
    """Demo without SAP: what the shop floor and SAP would report after `days`.

    * "now" moves forward,
    * orders packed before the new now are confirmed (CNF): stock +, their lots are used up,
    * orders that have started become partly confirmed (PCNF), orders starting soon released (REL),
    * firmed planned orders that enter the opening period are converted into process orders
      (new numbers), and the supply plan adds new planned orders at the end of the look-ahead.
    With an S/4HANA connection the fetch of process orders, planned orders and lots replaces this."""
    from pharmasched.data import load_dataset

    ds = load_dataset(store.data_dir(sid))
    meta = store.get(sid)
    now = when(meta.get("now")) or datetime.now()
    new_now = now + timedelta(days=days)
    op = store.read_result(sid, "operational") or {"batches": []}
    sched = {b["order_no"]: b for b in op["batches"]}
    po = store.read_table(sid, "process_orders")
    confirmed, released, partial = [], 0, 0
    for r in po["rows"]:
        b = sched.get(r["order_no"])
        if not b or r.get("status") in ("CNF", "TECO", "DLT"):
            continue
        first = min(when(st["start"]) for st in b["steps"])
        if when(b["packed"]) <= new_now:
            r["status"] = "CNF"
            confirmed.append((r["order_no"], r["material"]))
        elif first <= new_now:
            partial += r.get("status") != "PCNF"
            r["status"] = "PCNF"
        elif first <= new_now + timedelta(days=2) and r.get("status") == "CRTD":
            r["status"] = "REL"
            released += 1
    # confirmed batches: finished goods into stock, components taken off their lots
    inv = store.read_table(sid, "inventory")
    made = Counter(m for _, m in confirmed)
    for r in inv["rows"]:
        if r["material"] in made and r["material"] in ds.materials:
            r["on_hand_units"] = str(round(float(r["on_hand_units"]) + made[r["material"]] * ds.materials[r["material"]].batch_units))
    used = Counter()
    for items in reserve(ds, "", confirmed).values():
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
    # conversion of planned orders entering the opening period (the planner's COR7/COR8)
    horizon = int(ds.params.get("horizon_days", 42))
    plo = store.read_table(sid, "planned_orders")
    nxt = max([int(r["order_no"]) for r in po["rows"] if r["order_no"].isdigit()] + [int(ds.params.get("order_number_start", 1000001)) - 1]) + 1
    last_pl = max([int(r["planned_order"]) for r in plo["rows"] if r["planned_order"].isdigit()] or [50010000])
    rest, converted, added = [], 0, 0
    for r in plo["rows"]:
        if datetime.fromisoformat(r["start_date"]) < new_now + timedelta(days=horizon):
            pv = sorted(ds.prod_versions.get(r["material"], {}).values()) or [""]
            po["rows"].append({"order_no": str(nxt), "material": r["material"], "qty": r["qty"], "uom": r.get("uom", "ST"),
                               "prod_version": pv[0], "due_date": r["due_date"], "status": "CRTD",
                               "planned_order": r["planned_order"]})
            nxt += 1
            converted += 1
            # the supply plan keeps rolling: a planned order for the same material ~17 weeks later
            last_pl += 1
            s0 = datetime.fromisoformat(r["start_date"]) + timedelta(weeks=17)
            d0 = datetime.fromisoformat(r["due_date"]) + timedelta(weeks=17)
            rest.append({**r, "planned_order": str(last_pl), "start_date": s0.date().isoformat(),
                         "due_date": d0.date().isoformat()})
            added += 1
        else:
            rest.append(r)
    for table, payload in (("process_orders", po), ("planned_orders", {"columns": plo["columns"], "rows": rest}),
                           ("inventory", inv), ("lots", {"columns": lots["columns"], "rows": keep})):
        store.write_table(sid, table, payload, via="sap")
    meta = store.get(sid)
    meta["now"] = new_now.isoformat(timespec="minutes")
    meta.setdefault("history", []).append({"until": meta["now"], "confirmed": len(confirmed), "converted": converted,
                                           "at": datetime.now().isoformat(timespec="seconds")})
    store._save_meta(sid, meta)
    return {"now": meta["now"], "confirmed": len(confirmed), "partly_confirmed": partial, "released": released,
            "converted": converted, "planned_added": added, "lots_consumed": len(used)}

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

import math
import random

from kairos.data import OPERATIONS, Dataset, Downtime, parse_day
from kairos.materials import reserve
from kairos.operational import Order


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


STEP_KEY = {"thaw": ("thaw_s", "thaw_unit"), "dispensing": ("disp_s", "disp_unit"), "compounding": ("comp_s", "vessel_unit"),
            "filling": ("fill_s", "line_id"), "lyophilisation": ("lyo_s", "lyo_unit"), "inspection": ("insp_s", "insp_unit"),
            "assembly": ("asm_s", "asm_unit"), "packaging": ("pack_s", "pack_unit")}


def feedback_active(ds: Dataset) -> bool:
    """SAP reports confirmations for orders still in process: the shop floor's actual times replace
    the assumption that everything before now ran as planned. Confirmations of completed orders
    alone (history) do not switch this on."""
    open_orders = {po.order_no for po in ds.process_orders if po.open}
    return any(c.order_no in open_orders for c in ds.confirmations)


def apply_actuals(ds: Dataset, hint: dict | None, orders: list, origin: datetime, now: datetime) -> tuple:
    """Merge SAP confirmations into the placements the scheduler treats as executed.

    * a finished operation is fixed so that it ends at its actual end (planned duration),
    * a running operation is fixed at its actual start,
    * an operation planned before now without a confirmation has not started: it is released
      to start at now or later.
    Rounding to the hour grid is conservative: a confirmed operation occupies its unit until its actual end
    rounded up, and the exact end of every confirmed operation (in hours, with minutes) is kept in
    hint[order]["exact_end"], so that hold deadlines are computed from it and rounded down.
    Returns (hint, actual) with actual = {order: {step: {start, end}}} for reporting."""
    hint = dict(hint or {})
    if not feedback_active(ds):
        return hint or None, {}
    now_h = round((now - origin).total_seconds() / 3600)
    exact = lambda d: (d - origin).total_seconds() / 3600
    to_h = lambda d: math.ceil(exact(d) - 1e-9)  # outward: a unit is busy until the hour after the actual end
    wc_res = {l.work_center: lid for lid, l in ds.lines.items() if l.work_center}
    wc_res.update({wc: u for u, wc in ds.unit_work_center.items() if wc})
    conf = {}
    for c in ds.confirmations:
        conf.setdefault(c.order_no, {})[c.step] = c
    actual = {}
    P = ds.params
    for o in orders:
        mat = ds.materials[o.material]
        prod = ds.products[mat.product_id]
        h = dict(hint.get(o.order_no) or {})
        cs = conf.get(o.order_no, {})
        dur_of = {"thaw": prod.thaw_h, "dispensing": P["dispensing_h"], "compounding": prod.compounding_h,
                  "lyophilisation": mat.lyo_cycle_h, "inspection": mat.inspection_h, "assembly": mat.assembly_h,
                  "packaging": mat.packaging_h}
        shift, after = 0, None  # unconfirmed steps move later together, keeping their planned spacing
        for step, (key, ukey) in STEP_KEY.items():
            c = cs.get(step)
            if c is None:
                if key in h:
                    lb = max(now_h, after if after is not None else now_h)
                    planned = h[key] + shift
                    if planned < lb:
                        shift += lb - planned
                        planned = lb
                    if key == "comp_s" and "filt_s" in h:  # the filtration phase moves with its compounding
                        h["filt_s"] += planned - h[key]
                    h[key] = planned  # not before now: SAP has no confirmation, so it has not started
                continue
            res = wc_res.get(c.work_center)
            if step == "filling":
                line = ds.lines.get(res) or ds.lines.get(h.get("line_id", ""))
                dur = line.fill_h(mat) if line else int(h.get("fill_d", 6))
                h["fill_d"] = dur
            else:
                dur = dur_of[step]
            if step == "compounding":
                # one SAP operation from the start of mixing to the end of the microbial filtration into the
                # storage vessel; the filtration phase is the last filtration_h hours of a finished operation
                if c.end:
                    filt = min(to_h(c.end) - P["filtration_h"], now_h - P["filtration_h"])
                    c0 = to_h(c.start) if c.start else filt - dur
                    c0 = min(max(c0, filt - dur - P["max_compound_to_filter_h"]), filt - dur)
                    h[key], h["filt_s"] = c0, filt
                    h.setdefault("exact_end", {})["filt_s"] = exact(c.end)  # sterile hold runs from here
                    after = filt + P["filtration_h"]
                else:
                    h[key] = min(to_h(c.start), now_h)  # rounded up, at most to now (it is running)
                    h.setdefault("exact_end", {})["comp_s"] = exact(c.start) + dur  # end of mixing: bioburden hold
                    h.pop("filt_s", None)  # still mixing or filtering: the scheduler places the filtration
                    after = h[key] + dur + P["filtration_h"]
                # SAP records neither vessel: the scheduler picks a free compounding vessel; the filtered bulk
                # stays in the storage vessel the plan chose (the one it was filtered into)
                h.pop(ukey, None)
                actual.setdefault(o.order_no, {})[step] = {"start": c.start.isoformat(timespec="minutes"),
                                                           "end": c.end.isoformat(timespec="minutes") if c.end else None}
                continue
            start = to_h(c.end) - dur if c.end else to_h(c.start)
            h[key] = min(start, now_h - 1) if c.end else min(start, now_h)
            h.setdefault("exact_end", {})[key] = exact(c.end) if c.end else exact(c.start) + dur
            after = h[key] + dur
            if res:
                h[ukey] = res
            actual.setdefault(o.order_no, {})[step] = {"start": c.start.isoformat(timespec="minutes"),
                                                       "end": c.end.isoformat(timespec="minutes") if c.end else None}
        if h:
            hint[o.order_no] = h
    # contradictory actuals (two operations at once on one resource) would make the plan
    # infeasible: the later one is moved behind the earlier, or released if that passes now
    fixed = {}
    for o in orders:
        h = hint.get(o.order_no) or {}
        mat = ds.materials[o.material]
        prod = ds.products[mat.product_id]
        for step, (key, ukey) in STEP_KEY.items():
            if step in actual.get(o.order_no, {}) and key in h and h.get(ukey) and step != "compounding":
                dur = (h.get("fill_d") if step == "filling" else
                       {"thaw": prod.thaw_h, "dispensing": P["dispensing_h"], "compounding": prod.compounding_h,
                        "lyophilisation": mat.lyo_cycle_h + P["lyo_turnaround_h"], "inspection": mat.inspection_h,
                        "assembly": mat.assembly_h, "packaging": mat.packaging_h}[step])
                fixed.setdefault(h[ukey], []).append([h[key], dur, o.order_no, key])
    for res, ivs in fixed.items():
        ivs.sort()
        for a, b in zip(ivs, ivs[1:]):
            if b[0] < a[0] + a[1]:
                b[0] = a[0] + a[1]
                hint[b[2]][b[3]] = b[0] if b[0] < now_h else now_h
    return hint or None, actual


def relax_units(hint: dict | None, actual: dict) -> dict | None:
    """Last resort when the actuals cannot be scheduled: keep the actual times, let the scheduler
    choose the equipment of confirmed operations."""
    if not hint:
        return hint
    out = {}
    for no, h in hint.items():
        h = dict(h)
        for step in actual.get(no, {}):
            if step != "filling":  # the line of a confirmed fill is known (production version)
                h.pop(STEP_KEY[step][1], None)
            if step == "compounding":  # and the storage vessel it filtered into
                h.pop("recv_unit", None)
        out[no] = h
    return out


def release_running(hint: dict | None, actual: dict, origin: datetime, now: datetime) -> dict | None:
    """Very last resort: operations reported as running cannot be placed as reported (they break a
    rule of the model, e.g. a fill without the cleaning before it): plan them from now on."""
    if not hint:
        return hint
    now_h = round((now - origin).total_seconds() / 3600)
    out = {}
    for no, h in hint.items():
        h = dict(h)
        for step, a in actual.get(no, {}).items():
            if a["end"] is None:
                h[STEP_KEY[step][0]] = now_h
        out[no] = h
    return out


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
                            o.get("status", ""), line_soft=o["order_no"] in frozen and not o.get("pin_line")))
    orders.sort(key=lambda x: (x.due or datetime.max, x.order_no))  # earlier due dates draw materials first
    return orders, frozen, affected, cancelled


def simulate_sap(store, sid: str, days: float) -> dict:
    """Demo without SAP: what the shop floor and SAP would report after `days`.

    * "now" moves forward,
    * the shop floor confirms the operations that started (with some delays: 70 % on time, 20 % 1-3 h,
      10 % 4-8 h late), finished ones with their actual end,
    * orders whose last operation is finished are confirmed (CNF): stock +, their lots are used up;
      started ones are partly confirmed (PCNF), orders starting soon are released (REL),
    * firmed planned orders that enter the opening period are converted into process orders
      (new numbers), and the supply plan adds new planned orders at the end of the look-ahead.
    With an S/4HANA connection the fetch of process orders, planned orders and lots replaces this."""
    from kairos.data import load_dataset

    ds = load_dataset(store.data_dir(sid))
    meta = store.get(sid)
    now = when(meta.get("now")) or datetime.now()
    new_now = now + timedelta(days=days)
    op = store.read_result(sid, "operational") or {"batches": []}
    po = store.read_table(sid, "process_orders")
    status = {r["order_no"]: r for r in po["rows"]}
    # the shop floor reports: operations that started by the new now, with some delays
    confs = store.read_table(sid, "confirmations")
    have = {(r["order_no"], r["operation"]): r for r in confs["rows"]}
    op_of = {step: opno for step, opno, _t in OPERATIONS}
    rng = random.Random(f"{sid}{new_now.isoformat()}")
    busy = {}  # work centre -> free again at (a resource never runs two operations at once)
    for r in have.values():
        if r.get("actual_start"):
            end = datetime.fromisoformat(r["actual_end"]) if r.get("actual_end") else datetime.max
            busy[r["work_center"]] = max(busy.get(r["work_center"], datetime.min), end)
    for b in sorted(op["batches"], key=lambda x: min(s["start"] for s in x["steps"])):
        if status.get(b["order_no"], {}).get("status") in ("CNF", "TECO", "DLT"):
            continue
        prev_end, comp_wc, fill_end, filt_end = None, None, None, None
        # the storage vessel has no SAP operation of its own: it is the one the schedule chose
        recv_wc = next((ds.work_center(s["resource"]) for s in b["steps"] if s["step"] == "storage hold"), None)
        for st in b["steps"]:
            opno = op_of.get(st["step"])
            if not opno:
                continue
            r = have.get((b["order_no"], opno))
            if r and r.get("actual_end"):
                prev_end = datetime.fromisoformat(r["actual_end"])
                if st["step"] == "compounding":  # ends with the filtration into the storage vessel
                    comp_wc, filt_end = r["work_center"], prev_end
                if st["step"] == "filling":
                    fill_end = prev_end
                continue
            if r:  # running: maybe finished now
                a0 = datetime.fromisoformat(r["actual_start"])
            else:
                a0 = when(st["start"])
                u = rng.random()
                a0 += timedelta(hours=0 if u < .7 else rng.randint(1, 3) if u < .9 else rng.randint(4, 8))
                if prev_end and a0 < prev_end:
                    a0 = prev_end
                wc = ds.work_center(st["resource"])
                if st["step"] == "filling":  # changeover before this fill, as planned
                    co = next((e for e in op.get("line_events", []) if e["kind"] == "changeover"
                               and e.get("batch_id") == b["order_no"] and e["line_id"] == st["resource"]), None)
                    if co and busy.get(wc) and busy[wc] < datetime.max - timedelta(days=1):
                        busy[wc] = busy[wc] + (when(co["end"]) - when(co["start"]))
                if busy.get(wc) and a0 < busy[wc]:
                    a0 = busy[wc]
                if st["step"] == "compounding" and recv_wc and busy.get(recv_wc) and a0 < datetime.max:
                    # compounding ends with the filtration into the storage vessel: that vessel must be free
                    # (emptied by the previous fill and cleaned) when the filtration starts
                    filt_lead = when(st["end"]) - when(st["start"]) - timedelta(hours=int(ds.params.get("filtration_h", 3)))
                    if busy[recv_wc] == datetime.max:
                        a0 = datetime.max
                    elif a0 + filt_lead < busy[recv_wc]:
                        a0 = busy[recv_wc] - filt_lead
                if a0 >= new_now:
                    break  # has not started yet; later steps neither
            dur = when(st["end"]) - when(st["start"])
            end = a0 + dur
            # an operation already reported as running stays on its work centre, wherever the plan now has it
            wc_row = r["work_center"] if r and r.get("work_center") else ds.work_center(st["resource"])
            row = {"order_no": b["order_no"], "operation": opno, "work_center": wc_row,
                   "actual_start": a0.isoformat(timespec="minutes"),
                   "actual_end": end.isoformat(timespec="minutes") if end <= new_now else "",
                   "final": "X" if end <= new_now else ""}
            have[(b["order_no"], opno)] = row
            busy[row["work_center"]] = end if end <= new_now else datetime.max
            if st["step"] == "filling" and end <= new_now:  # cleaning (and campaign-end cleaning) after the fill
                cl = [when(e["end"]) - when(e["start"]) for e in op.get("line_events", [])
                      if e["kind"] in ("clean", "ext_clean") and e.get("batch_id") == b["order_no"]]
                busy[row["work_center"]] = end + sum(cl, timedelta())
            if st["step"] == "thaw" and end <= new_now:  # cleaning of the thaw unit (thaw_clean_h, often 0)
                busy[row["work_center"]] = end + timedelta(hours=int(ds.params.get("thaw_clean_h", 0)))
            if st["step"] == "lyophilisation" and end <= new_now:  # unload, defrost, CIP/SIP of the dryer
                busy[row["work_center"]] = end + timedelta(hours=int(ds.params.get("lyo_turnaround_h", 8)))
            if st["step"] == "compounding":
                comp_wc, filt_end = row["work_center"], (end if end <= new_now else None)
            if st["step"] == "filling" and end <= new_now:
                fill_end = end
            if end > new_now:
                break
            prev_end = end
        clean = timedelta(hours=int(ds.params.get("vessel_clean_h", 4)))
        if comp_wc and recv_wc and recv_wc != comp_wc:
            # the compounding vessel is free once filtration has ended and it is cleaned; the filtered bulk
            # waits in the storage vessel until the fill has ended, then that vessel is cleaned
            # (batches are visited in planned order, not in the order they used the vessel: keep the later
            # time, or a batch that compounded earlier would free a vessel another batch occupies)
            busy[comp_wc] = max(busy.get(comp_wc, datetime.min), filt_end + clean if filt_end else datetime.max)
            busy[recv_wc] = max(busy.get(recv_wc, datetime.min), fill_end + clean if fill_end else datetime.max)
        elif comp_wc:  # no storage vessel: the bulk stays in the compounding vessel until the fill has ended
            busy[comp_wc] = max(busy.get(comp_wc, datetime.min), (fill_end + clean) if fill_end else datetime.max)
    conf_rows = list(have.values())
    by_order = {}
    for r in conf_rows:
        by_order.setdefault(r["order_no"], []).append(r)
    confirmed, released, partial = [], 0, 0
    for r in po["rows"]:
        if r.get("status") in ("CNF", "TECO", "DLT"):
            continue
        b = next((x for x in op["batches"] if x["order_no"] == r["order_no"]), None)
        rs = by_order.get(r["order_no"], [])
        last_op = op_of.get(b["steps"][-1]["step"]) if b else None
        if any(x["operation"] == last_op and x.get("actual_end") for x in rs):
            r["status"] = "CNF"
            confirmed.append((r["order_no"], r["material"]))
        elif rs:
            partial += r.get("status") != "PCNF"
            r["status"] = "PCNF"
        elif b and min(when(x["start"]) for x in b["steps"]) <= new_now + timedelta(days=2) and r.get("status") == "CRTD":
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
    ops_tab = store.read_table(sid, "order_operations")
    ops_rows = list(ops_tab["rows"])
    for r in plo["rows"]:
        if datetime.fromisoformat(r["start_date"]) < new_now + timedelta(days=horizon):
            pv = sorted(ds.prod_versions.get(r["material"], {}).values()) or [""]
            po["rows"].append({"order_no": str(nxt), "material": r["material"], "qty": r["qty"], "uom": r.get("uom", "ST"),
                               "prod_version": pv[0], "due_date": r["due_date"], "status": "CRTD",
                               "planned_order": r["planned_order"]})
            if r["material"] in ds.materials:  # SAP copies the operations from the master recipe
                from kairos.synthetic import recipe_operations
                m = ds.materials[r["material"]]
                ops_rows += [{"order_no": str(nxt), "operation": op, "work_center": wc}
                             for op, wc in recipe_operations(m.product_id, m.fmt)]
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
    conf_cols = ["order_no", "operation", "work_center", "actual_start", "actual_end", "final"]
    for table, payload in (("confirmations", {"columns": conf_cols, "rows": conf_rows}),
                           ("process_orders", po), ("planned_orders", {"columns": plo["columns"], "rows": rest}),
                           ("inventory", inv), ("lots", {"columns": lots["columns"], "rows": keep}),
                           ("order_operations", {"columns": ["order_no", "operation", "work_center"], "rows": ops_rows})):
        store.write_table(sid, table, payload, via="sap")
    meta = store.get(sid)
    meta["now"] = new_now.isoformat(timespec="minutes")
    meta.setdefault("history", []).append({"until": meta["now"], "confirmed": len(confirmed), "converted": converted,
                                           "at": datetime.now().isoformat(timespec="seconds")})
    store._save_meta(sid, meta)
    return {"now": meta["now"], "confirmed": len(confirmed), "partly_confirmed": partial, "released": released,
            "confirmations": len(conf_rows),
            "converted": converted, "planned_added": added, "lots_consumed": len(used)}

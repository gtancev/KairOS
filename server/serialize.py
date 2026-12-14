"""Solver results -> JSON-friendly dicts for the web UI."""
from __future__ import annotations

import time

from datetime import timedelta

from kairos.data import Dataset
from kairos.materials import all_released
from kairos.operational import OperationalResult, utilization
from kairos.tactical import TacticalResult

POOL_LABEL = {"THAW": "Thaw", "DISP": "Dispensing", "VESSEL": "Compounding vessel", "RECV": "Storage vessel", "LYO": "Freeze dryer",
              "VI-VIAL": "Visual insp. vials", "VI-SYRINGE": "Visual insp. syringes", "VI-LYO": "Visual insp. lyo", "LINE": "Filling line",
              "ASSEMBLY": "Assembly", "PACK-VIAL": "Packaging vials", "PACK-SYRINGE": "Packaging syringes"}
TACTICAL_ORDER = ["THAW", "LYO", "DISP", "VESSEL", "RECV", "VI-VIAL", "VI-SYRINGE", "VI-LYO", "ASSEMBLY", "PACK-VIAL", "PACK-SYRINGE"]
STEP_OF_BOM = {"THAW": "thaw", "DISPENSING": "dispensing", "FILLING": "filling",
               "ASSEMBLY": "assembly", "PACKAGING": "packaging"}
# raw schedule values kept per order so a re-optimisation can warm-start from them
HINT_KEYS = ("thaw_s", "disp_s", "comp_s", "filt_s", "fill_s", "fill_d", "lyo_s", "insp_s", "asm_s", "pack_s",
             "thaw_unit", "disp_unit", "vessel_unit", "recv_unit", "lyo_unit", "insp_unit", "asm_unit", "pack_unit",
             "line_id", "line_slot")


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
                   "limit": ds.params["tactical_efficiency"].get(p, 0.85)} for p in TACTICAL_ORDER if ds.units_in(p)]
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
        "warnings": ds.media_fill_warnings(),
        "binding_materials": tr.binding_materials or [],
    }


def lookahead(ds: Dataset, window_end) -> list:
    """Firmed planned orders after the window (look-ahead, not scheduled in detail)."""
    lim = window_end + timedelta(days=int(ds.params.get("lookahead_days", 56)))
    out = []
    for p in sorted(ds.planned_orders, key=lambda p: (p.start, p.planned_order)):
        if p.start < lim and p.material in ds.materials:
            m = ds.materials[p.material]
            out.append({"planned_order": p.planned_order, "material": p.material, "description": m.description,
                        "product_id": m.product_id, "format": m.fmt, "qty": p.qty, "firmed": p.firmed,
                        "start": p.start.isoformat(timespec="minutes"), "due": (p.due - timedelta(days=1)).date().isoformat()})
    return out


def operational_json(ds: Dataset, res: OperationalResult, violations: list, data_version: float,
                     extra: dict | None = None) -> dict:
    """extra (rolling planning): now, frozen_h, frozen/affected/cancelled order sets, incidents, published_at."""
    extra = extra or {}
    iso = lambda h: res.to_datetime(h).isoformat(timespec="minutes")
    as_of = extra.get("now") or res.to_datetime(res.month_start_h)  # lots released before it are "released"
    sap = extra.get("orders", {})
    qa_days = ds.params.get("qa_release_days", 10)
    lot_status = {(l.component, l.lot): l.status for l in ds.lots}
    batches = []
    for b in res.batches:
        mat = ds.materials[b["material"]]
        r = {k: b[k] for k in ("order_no", "batch_id", "material", "product_id", "format", "container", "planned_line", "line_id")}
        r["description"] = mat.description
        steps = [("thaw", b["thaw_unit"], b["thaw_s"], b["thaw_e"])]
        if int(ds.params.get("thaw_clean_h", 0)) > 0:  # the thaw unit is cleaned before its next use
            steps.append(("unit cleaning", b["thaw_unit"], b["thaw_e"], b["thaw_e"] + int(ds.params["thaw_clean_h"])))
        steps += [
                 ("dispensing", b["disp_unit"], b["disp_s"], b["disp_e"]),
                 ("compounding", b["vessel_unit"], b["comp_s"], b["filt_e"])]  # mixing, then filtration
        clean = int(ds.params.get("vessel_clean_h", 4))  # a vessel cannot be used again before its CIP/SIP
        if b.get("recv_unit"):  # filtered into the storage vessel, which holds the bulk until the fill has ended
            steps.append(("vessel cleaning", b["vessel_unit"], b["vessel_e"] - clean, b["vessel_e"]))
            steps.append(("storage hold", b["recv_unit"], b["filt_s"], b["recv_e"] - clean))
            steps.append(("vessel cleaning", b["recv_unit"], b["recv_e"] - clean, b["recv_e"]))
        else:  # no storage vessels in the data: the bulk stays in the compounding vessel until the fill has ended
            steps.append(("vessel hold", b["vessel_unit"], b["filt_e"], b["vessel_e"] - clean))
            steps.append(("vessel cleaning", b["vessel_unit"], b["vessel_e"] - clean, b["vessel_e"]))
        steps.append(("filling", b["line_id"], b["fill_s"], b["fill_e"]))
        if "lyo_s" in b:
            steps.append(("lyophilisation", b["lyo_unit"], b["lyo_s"], b["lyo_e"]))
            steps.append(("dryer turnaround", b["lyo_unit"], b["lyo_e"], b["lyo_busy_e"]))
        steps.append(("inspection", b["insp_unit"], b["insp_s"], b["insp_e"]))
        if "asm_s" in b:
            steps.append(("assembly", b["asm_unit"], b["asm_s"], b["asm_e"]))
        if "pack_s" in b:
            steps.append(("packaging", b["pack_unit"], b["pack_s"], b["pack_e"]))
        pool_of = {"thaw": "THAW", "dispensing": "DISP", "compounding": "VESSEL", "lyophilisation": "LYO",
                   "inspection": mat.inspection_pool, "assembly": "ASSEMBLY", "packaging": mat.packaging_pool}
        r["steps"] = [{"step": s, "resource": u, "unit_name": ds.label(u), "start": iso(a), "end": iso(e),
                       **({"sap_unit": True} if s in pool_of and ds.unit_fixed_by_sap(pool_of[s], b["order_no"]) else {})}
                      for s, u, a, e in steps]
        # phases inside compounding: mixing ends, (bioburden hold,) filtration into the storage vessel
        comp = next(x for x in r["steps"] if x["step"] == "compounding")
        comp["phases"] = {"mixing_end": iso(b["comp_e"]), "filtration_start": iso(b["filt_s"])}
        start_of = {s: a for s, _u, a, _e in steps}
        # linked materials: reserved lots, release status, and whether the step waited for them
        items = res.reservations.get(b["order_no"], [])
        mats = []
        for it in items:
            step = STEP_OF_BOM.get(it["step"], it["step"].lower())
            st = start_of.get(step, start_of.get("packaging"))
            ready_h = None if it["ready"] is None else (it["ready"] - res.origin).total_seconds() / 3600
            mats.append({
                "component": it["component"], "description": it["description"], "kind": it["kind"],
                "step": it["step"], "qty": it["qty"], "uom": it["uom"], "shortage": it["shortage"],
                "lots": [{"lot": u["lot"], "qty": u["qty"], "release_date": u["release_date"].isoformat(timespec="minutes"),
                          "released": u["release_date"] <= as_of,
                          "status": lot_status.get((it["component"], u["lot"])) or
                          ("UNRESTRICTED" if u["release_date"] <= as_of else "QUALITY")} for u in it["lots"]],
                "ready": it["ready"].isoformat(timespec="minutes") if it["ready"] and it["ready"].year > 1 else None,
                "released": it["ready"] is not None and it["ready"] <= as_of,
                "binding": ready_h is not None and st is not None and ready_h > res.month_start_h and st - ready_h <= 2,
            })
        r["materials"] = mats
        r["material_bound"] = any(m["binding"] for m in mats)
        last_lot = all_released(items)
        packed = res.to_datetime(b["end"])
        qa = packed + timedelta(days=qa_days)
        if last_lot is not None and last_lot > qa:
            qa = last_lot
        r["fill_start"] = iso(b["fill_s"])
        r["fill_end"] = iso(b["fill_e"])
        r["packed"] = packed.isoformat(timespec="minutes")
        r["qa_release"] = qa.isoformat(timespec="minutes")
        r["done"] = iso(b["insp_e"])
        o = sap.get(b["order_no"], {})
        r["due"] = o.get("due")
        r["status"] = o.get("status") or b.get("status", "")
        r["qty"] = o.get("qty")
        r["prod_version"] = o.get("prod_version")
        r["planned_order"] = o.get("planned_order")
        r["tardiness_h"] = b.get("tardiness_h", 0)
        r["actual"] = extra.get("actual", {}).get(b["order_no"], {})  # SAP confirmations per step
        r["late"] = r["tardiness_h"] > 0
        r["pin_line"] = b.get("pin_line")
        r["pin_fill_start"] = iso(b["pin_fill_start_h"]) if b.get("pin_fill_start_h") is not None else None
        r["not_before"] = iso(b["not_before_h"]) if b.get("not_before_h") is not None else None
        r["h"] = {k: b[k] for k in HINT_KEYS if k in b}
        r["frozen"] = b["order_no"] in extra.get("frozen", ())
        r["affected"] = b["order_no"] in extra.get("affected", ())
        r["margin_used"] = b.get("margin_used", {})
        r["executed"] = len(b.get("executed", []))  # steps that had started before "now"
        r["hold_until"] = iso(b["hold_until_h"]) if b.get("hold_until_h") is not None else None
        batches.append(r)
    mark_equipment_waits(ds, batches, res.line_events, iso)
    resources = []
    for pool in ("THAW", "DISP", "VESSEL", "RECV"):
        resources += [{"id": u, "label": ds.unit_name.get(u) or f"{u} {POOL_LABEL[pool]}", "title": f"{u} · {POOL_LABEL[pool]}",
                       "pool": pool} for u in ds.units_in(pool)]
    resources += [{"id": l.line_id, "label": l.name or l.line_id, "pool": "LINE",
                   "title": l.name, "line_type": l.line_type} for l in ds.lines.values()]
    for pool in ("LYO", "VI-VIAL", "VI-SYRINGE", "VI-LYO", "ASSEMBLY", "PACK-VIAL", "PACK-SYRINGE"):
        resources += [{"id": u, "label": ds.unit_name.get(u) or f"{u} {POOL_LABEL[pool]}", "title": f"{u} · {POOL_LABEL[pool]}",
                       "pool": pool} for u in ds.units_in(pool)]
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
        "objective": res.objective,
        "bound": res.bound,
        "rule_based": res.rule_based,
        "stages": res.stages,
        "origin": res.origin.isoformat(timespec="minutes"),
        "window_start": iso(0),
        "month_start": iso(res.month_start_h),  # window start (kept name for the UI)
        "month_end": iso(res.month_end_h),  # window end
        "horizon_days": (res.month_end_h - res.month_start_h) / 24,
        "makespan": iso(res.makespan_h),
        "makespan_days": (res.makespan_h - res.month_start_h) / 24,
        "lookahead": lookahead(ds, res.to_datetime(res.month_end_h)),
        "material_policy": ds.params.get("material_policy", "strict"),
        "resources": resources,
        "batches": batches,
        "line_events": [{**e, "start": iso(e["start"]), "end": iso(e["end"])} for e in res.line_events],
        "downtime": {r: [[iso(a), iso(b)] for a, b in ws] for r, ws in res.downtime.items() if ws},
        "downtime_events": {
            r: [{"start": d.start.isoformat(timespec="minutes"), "end": d.end.isoformat(timespec="minutes"),
                 "kind": d.kind, "reason": d.reason}
                for d in ds.downtime_events(r, res.origin, res.to_datetime(res.month_end_h + 24 * 70))]
            for r in list(ds.lines) + list(ds.units)
        },
        "utilization": util,
        "pool_utilization": {p: v["busy_h"] / v["avail_h"] if v["avail_h"] else 0 for p, v in pools.items()},
        "violations": violations,
        "notes": res.notes,
        "unscheduled": res.unscheduled,
        "pins_missed": [{**p, "wanted": iso(p["wanted_h"]), "got": iso(p["got_h"])} for p in res.pins_missed],
        "products": {p.product_id: p.name for p in ds.products.values()},
        "now": extra["now"].isoformat(timespec="minutes") if extra.get("now") else None,
        "frozen_until": (extra["now"] + timedelta(hours=extra.get("frozen_h", 0))).isoformat(timespec="minutes")
        if extra.get("now") else None,
        "cancelled": sorted(extra.get("cancelled", [])),
        "incidents": extra.get("incidents", []),
        "published_at": extra.get("published_at"),
        "line_start": res.line_start,
        "lines": {l.line_id: {"name": l.name, "line_type": l.line_type} for l in ds.lines.values()},
        "changeovers": sum(1 for e in res.line_events if e["kind"] == "changeover"),
        "changeover_h": {"filling": ds.params.get("fill_changeover_h", 0),
                         "inspection": ds.params.get("inspection_changeover_h", 0)},
    }


# a step's predecessor in the chain of a batch (thaw has none: it waits for material or the planning time)
PREDECESSOR = {"dispensing": ("thaw",), "compounding": ("dispensing",),
               "filling": ("compounding",), "lyophilisation": ("filling",),
               "inspection": ("lyophilisation", "filling"), "assembly": ("inspection",),
               "packaging": ("assembly", "inspection")}
EVENT_LABEL = {"clean": "cleaning", "ext_clean": "extended cleaning", "changeover": "container changeover"}


def mark_equipment_waits(ds: Dataset, batches: list, line_events: list, iso) -> None:
    """Steps that start later than their predecessor ended because their unit was still occupied by another
    batch (its step, waiting time or cleaning) or by a line cleaning / changeover: r["waits"] per batch."""
    from datetime import datetime
    t = datetime.fromisoformat
    occ = {}  # resource -> [(start, end, order, what)]
    for b in batches:
        for st in b["steps"]:
            occ.setdefault(st["resource"], []).append((t(st["start"]), t(st["end"]), b["order_no"], st["step"]))
    for e in line_events:
        if e["kind"] != "fill":
            occ.setdefault(e["line_id"], []).append((t(iso(e["start"])), t(iso(e["end"])), e.get("batch_id"),
                                                     EVENT_LABEL.get(e["kind"], e["kind"])))
    for b in batches:
        steps = {st["step"]: st for st in b["steps"]}
        waits = []
        for i, st in enumerate(b["steps"]):
            pred = next((steps[p] for p in PREDECESSOR.get(st["step"], ()) if p in steps), None)
            if pred is None:
                continue
            ready, start = t(pred["end"]), t(st["start"])
            if (start - ready).total_seconds() < 3600:
                continue
            blockers = sorted((o for o in occ.get(st["resource"], []) if o[2] != b["order_no"] and o[0] < start and o[1] > ready),
                              key=lambda o: o[0])
            # only if the unit was occupied the whole time from "ready" until the step started (1 h tolerance)
            covered, slack = ready, 3600
            for o in blockers:
                if (o[0] - covered).total_seconds() > slack:
                    break
                covered = max(covered, o[1])
            if not blockers or (start - covered).total_seconds() > slack:
                continue  # it waited for something else (a hold time, the line sequence, material, the plan's choice)
            last = max(blockers, key=lambda o: o[1])
            waits.append({"index": i, "step": st["step"], "h": round((start - ready).total_seconds() / 3600),
                          "unit": ds.label(st["resource"]), "by": last[2], "what": last[3]})
        b["waits"] = waits


def with_phases(b: dict) -> dict:
    """Steps of a serialized batch by name, plus the two phases of compounding as pseudo-steps
    ("mixing" ends when the bioburden hold starts; "filtration" ends when the sterile bulk hold starts)."""
    st = {s["step"]: s for s in b["steps"]}
    comp = st.get("compounding")
    if comp:
        ph = comp.get("phases") or {}
        st["mixing"] = {"step": "mixing", "resource": comp["resource"], "start": comp["start"],
                        "end": ph.get("mixing_end", comp["end"])}
        st["filtration"] = {"step": "filtration", "resource": comp["resource"],
                            "start": ph.get("filtration_start", comp["end"]), "end": comp["end"]}
    return st

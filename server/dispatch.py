"""Dispatch lists: what each area has to do in a shift, from the current schedule.

Per task: time, order, step and equipment, the components to stage with their lots, and the
hold-time deadline that follows from it (e.g. thawed drug substance must be dispensed by …).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from kairos.data import Dataset

AREA = {"thaw": "Thawing", "dispensing": "Dispensing", "compounding": "Compounding", "filtration": "Compounding", "vessel cleaning": "Compounding", "unit cleaning": "Thawing", "lyophilisation": "Freeze drying",
        "inspection": "Visual inspection", "assembly": "Assembly", "packaging": "Packaging"}
AREA_ORDER = ["Thawing", "Dispensing", "Compounding", "Filling", "Freeze drying", "Visual inspection", "Assembly", "Packaging"]
BOM_STEP = {"thaw": "THAW", "dispensing": "DISPENSING", "filling": "FILLING", "assembly": "ASSEMBLY", "packaging": "PACKAGING"}
SHIFT_NAMES = ["Early", "Late", "Night"]
EVENT = {"clean": "Cleaning + sterilisation", "ext_clean": "Extended cleaning", "changeover": "Container changeover"}


def _t(x):
    return datetime.fromisoformat(x) if x else None


def _iso(d):
    return d.isoformat(timespec="minutes") if d else None


def shifts_of(ds: Dataset, day: date) -> list:
    starts = sorted(int(h) for h in ds.params.get("shifts", [6, 14, 22]))
    base = datetime(day.year, day.month, day.day)
    out = []
    for i, h in enumerate(starts):
        a = base + timedelta(hours=h)
        z = base + timedelta(hours=starts[i + 1]) if i + 1 < len(starts) else base + timedelta(days=1, hours=starts[0])
        out.append({"name": SHIFT_NAMES[i] if i < len(SHIFT_NAMES) else f"Shift {i + 1}", "start": a, "end": z})
    return out


def build_dispatch(ds: Dataset, op: dict | None, meta: dict, day: str | None = None) -> dict:
    now = _t(meta.get("now")) or datetime.now()
    d = date.fromisoformat(day) if day else (now - timedelta(hours=min(int(h) for h in ds.params.get("shifts", [6])))).date()
    shifts = shifts_of(ds, d)
    if not op:
        return {"date": d.isoformat(), "now": _iso(now), "scheduled": False, "shifts": [
            {"name": s["name"], "start": _iso(s["start"]), "end": _iso(s["end"]), "areas": []} for s in shifts]}
    P = ds.params
    line_area = lambda lid: f"Filling · {ds.lines[lid].name}" if lid in ds.lines and ds.lines[lid].name else f"Filling {lid}"
    margin = lambda lim: int(int(lim) * float(P.get("hold_margin_pct", 0)) / 100)  # same rounding as the solver
    from .rolling import feedback_active
    live = feedback_active(ds)
    tasks = []
    for b in op["batches"]:
        st = {s["step"]: s for s in b["steps"]}
        mats = {}
        for m in b.get("materials", []):
            mats.setdefault(m["step"], []).append(m)
        deadline = {
            "thaw": ("dispense by", st.get("thaw", {}).get("end"), P["max_thaw_to_dispense_h"]),
            "dispensing": ("compound by", st.get("dispensing", {}).get("end"), P["max_dispense_to_compound_h"]),
            "compounding": ("filter by", st.get("compounding", {}).get("end"), P["max_compound_to_filter_h"]),
            "filtration": ("fill must end by", st.get("filtration", {}).get("end"), P["max_filter_to_fill_end_h"]),
            "filling": ("load freeze dryer by", st.get("filling", {}).get("end"), P["max_fill_to_lyo_h"]) if "lyophilisation" in st else None,
        }
        for s in b["steps"]:
            if s["step"] in ("vessel hold", "storage hold", "dryer turnaround"):
                continue
            area = line_area(s["resource"]) if s["step"] == "filling" else AREA.get(s["step"], s["step"])
            dl = deadline.get(s["step"])
            act = (b.get("actual") or {}).get(s["step"])
            tasks.append({
                "kind": "step", "area": area, "start": _t(s["start"]), "end": _t(s["end"]), "order_no": b["order_no"],
                "material": b["material"], "description": b["description"], "product_id": b["product_id"],
                "step": s["step"], "resource": ds.label(s["resource"]), "work_center": ds.work_center(s["resource"]),
                "materials": [{"component": m["component"], "description": m["description"], "qty": m["qty"], "uom": m["uom"],
                               "lots": [l["lot"] for l in m["lots"]], "released": m["released"]}
                              for m in mats.get(BOM_STEP.get(s["step"], ""), [])],
                "deadline": {"label": dl[0], "at": _iso(_t(dl[1]) + timedelta(hours=dl[2] - margin(dl[2]))),
                             "limit": _iso(_t(dl[1]) + timedelta(hours=dl[2])) if margin(dl[2]) else None}
                if dl and dl[1] else None,
                "status": ("done" if act and act["end"] else "running" if act else
                           "overdue" if (_t(s["start"]) < now and live and s["step"] in BOM_STEP | AREA and not s["step"].endswith("cleaning")) else
                           "running" if _t(s["start"]) < now < _t(s["end"]) else "done" if _t(s["end"]) <= now else "planned"),
                "flags": [x for x, on in (("frozen", b.get("frozen")), ("affected", b.get("affected")),
                                          ("on hold", b.get("hold_until")), ("late", b.get("late"))) if on],
            })
    # completed orders (SAP confirmations): what actually happened in past shifts
    from .history import build_history
    day0 = datetime(d.year, d.month, d.day)
    if day0 < now:
        for o in build_history(ds, meta, days=max(2, (now - day0).days + 2))["orders"]:
            for st in o["steps"]:
                if not st["end"]:
                    continue
                area = line_area(st["resource"]) if st["step"] == "filling" else AREA.get(st["step"], st["step"])
                tasks.append({"kind": "step", "area": area, "start": _t(st["start"]), "end": _t(st["end"]),
                              "order_no": o["order_no"], "material": o["material"], "description": o["description"],
                              "product_id": o["product_id"], "step": st["step"], "resource": st["resource"],
                              "work_center": st["work_center"], "materials": [], "deadline": None,
                              "status": "done", "flags": ["late"] if o["late_days"] else []})
    for e in op.get("line_events", []):
        if e["kind"] == "fill" or e["line_id"] not in ds.lines:
            continue
        tasks.append({"kind": "event", "area": line_area(e["line_id"]), "start": _t(e["start"]), "end": _t(e["end"]),
                      "order_no": e.get("batch_id"), "step": EVENT.get(e["kind"], e["kind"]) + (f" ({e['detail']})" if e.get("detail") else ""),
                      "resource": e["line_id"], "materials": [], "deadline": None, "flags": [],
                      "status": "planned" if _t(e["start"]) >= now else "done" if _t(e["end"]) <= now else "running"})
    out = []
    for s in shifts:
        areas = {}
        for t in tasks:
            if t["start"] < s["end"] and t["end"] > s["start"]:
                areas.setdefault(t["area"], []).append({**t, "start": _iso(t["start"]), "end": _iso(t["end"]),
                                                        "carried_over": t["start"] < s["start"]})
        rank = lambda a: (next((i for i, x in enumerate(AREA_ORDER) if a.startswith(x)), 99), a)
        out.append({"name": s["name"], "start": _iso(s["start"]), "end": _iso(s["end"]),
                    "current": s["start"] <= now < s["end"],
                    "areas": [{"area": a, "tasks": sorted(ts, key=lambda t: (t["start"], t["order_no"] or ""))}
                              for a, ts in sorted(areas.items(), key=lambda kv: rank(kv[0]))]})
    return {"date": d.isoformat(), "now": _iso(now), "scheduled": True, "products": op.get("products", {}), "shifts": out}

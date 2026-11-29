"""Synthetic but realistic dataset for an aseptic fill-finish site.

10 products (fictional brands such as Nomirexa, Ovitreza, Ketrinza) in liquid vials (2, 5, 10 mL), lyophilised vials (2, 5, 10 mL) and
prefilled syringes (1, 2 mL): 35 ERP material numbers, about 32 batches per month,
4 filling lines (legacy + high-speed for vials, legacy + high-speed for syringes),
3 thaw units, 2 freeze dryers. Thawing and lyophilisation are the intended
bottlenecks; a change of container size costs a changeover on lines and inspection.
"""
from __future__ import annotations

import csv
import json
import math
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from .data import DEFAULT_PARAMS, FORMATS, add_months, month_start

PRODUCTS = [
    # id, brand (fictional), thaw_h, compounding_h, lyo_cycle_h
    ("P01", "Nomirexa", 36, 3, 72),
    ("P02", "Ovitreza", 42, 3, 84),
    ("P03", "Enzalure", 48, 3, 96),
    ("P04", "Durvanto", 54, 4, 108),
    ("P05", "Fusarelle", 60, 3, 90),
    ("P06", "Peptivo", 36, 2, 78),
    ("P07", "Ketrinza", 48, 3, 100),
    ("P08", "Thyvenza", 60, 3, 86),
    ("P09", "Bivantra", 42, 4, 92),
    ("P10", "Calvorin", 54, 3, 80),
]
CONTAINERS = [
    # container, kind, volume mL, fill speed factor, vial size / stopper size
    ("VIAL-2ML", "VIAL", 2, 1.15, "2R", "13"),
    ("VIAL-5ML", "VIAL", 5, 1.0, "6R", "20"),
    ("VIAL-10ML", "VIAL", 10, 0.8, "10R", "20"),
    ("SYR-1ML", "SYRINGE", 1, 1.0, "", ""),
    ("SYR-2ML", "SYRINGE", 2, 0.85, "", ""),
]
# fictional substance names (modality in brackets), shown next to the brand
SUBSTANCE = {
    "P01": "nomirumab (mAb)", "P02": "ovaglutide (peptide)", "P03": "enzalase alfa (enzyme)",
    "P04": "durlimab (mAb)", "P05": "fusacept (fusion protein)", "P06": "pevatide (peptide)",
    "P07": "ketrizumab (mAb)", "P08": "thyvase alfa (enzyme)", "P09": "bivantamab (bispecific)",
    "P10": "calvokimab (mAb)",
}
FORMAT_LABEL = {"VIAL": "liquid vial", "LYO": "lyophilised vial", "PFS": "prefilled syringe"}
# presentations per product: (format, fill volume mL)
PRESENTATIONS = {
    "P01": [("VIAL", 2), ("VIAL", 10), ("LYO", 5), ("PFS", 1)],
    "P02": [("VIAL", 5), ("LYO", 10), ("PFS", 1), ("PFS", 2)],
    "P03": [("VIAL", 10), ("LYO", 2), ("PFS", 1)],
    "P04": [("VIAL", 5), ("LYO", 5), ("PFS", 2)],
    "P05": [("VIAL", 2), ("VIAL", 5), ("LYO", 10), ("PFS", 1)],
    "P06": [("VIAL", 2), ("LYO", 2), ("PFS", 1)],
    "P07": [("VIAL", 10), ("LYO", 5), ("LYO", 10), ("PFS", 2)],
    "P08": [("VIAL", 5), ("LYO", 5), ("PFS", 1)],
    "P09": [("VIAL", 2), ("LYO", 10), ("PFS", 1), ("PFS", 2)],
    "P10": [("VIAL", 5), ("LYO", 2), ("PFS", 1)],
}
BATCH_UNITS = {("VIAL", 2): 30000, ("VIAL", 5): 20000, ("VIAL", 10): 12000,
               ("LYO", 2): 18000, ("LYO", 5): 12000, ("LYO", 10): 8000,
               ("PFS", 1): 25000, ("PFS", 2): 18000}
LYO_FACTOR = {2: 0.8, 5: 1.0, 10: 1.3}  # drying time vs. a 5 mL fill
# Step times = set-up + batch units / effective rate (units per hour). Effective rates are
# well below the nominal machine speeds (vial fillers 50-600/min, automatic inspection
# 300-600/min) because they include set-up checks, ramp-up, interventions, AQL sampling
# and reconciliation; calibrated to ~6 h filling and ~8 h visual inspection per batch.
INSPECTION = {"VIAL": (1.5, 3000), "LYO": (1.5, 2400), "PFS": (1.5, 3500)}  # cake inspection is slower
ASSEMBLY = {"PFS": (1.0, 4000)}
PACKAGING = {"VIAL": (1.0, 4000), "LYO": (1.0, 3500), "PFS": (1.0, 4000)}
DS_G_PER_ML = {"VIAL": 0.03, "LYO": 0.02, "PFS": 0.03}  # drug substance concentration
LINES = [
    # id, name, type, setup_h, clean_h, ext_clean_h, preference_cost, rates
    # effective fill rates in units/hour (lyo: slower, partial stoppering and dryer loading)
    ("L1", "VFL-1 legacy vial line", "VIAL", 2, 8, 24, 1.0, {"VIAL": 3000, "LYO": 2400}, "FILV01"),
    ("L2", "VFL-2 high-speed vial line", "VIAL", 2, 6, 24, 0.0, {"VIAL": 6000, "LYO": 4800}, "FILV02"),
    ("L3", "SFL-1 legacy syringe line", "SYRINGE", 2, 8, 24, 1.0, {"PFS": 3600}, "FILS01"),
    ("L4", "SFL-2 high-speed syringe line", "SYRINGE", 2, 6, 24, 0.0, {"PFS": 7500}, "FILS02"),
]
UNITS = [  # unit, pool, SAP work centre / resource
    ("TH1", "THAW", "THAW01"), ("TH2", "THAW", "THAW02"), ("TH3", "THAW", "THAW03"),
    ("DB1", "DISP", "DISP01"),
    ("V1", "VESSEL", "COMP01"), ("V2", "VESSEL", "COMP02"), ("V3", "VESSEL", "COMP03"),
    ("LY1", "LYO", "LYOP01"), ("LY2", "LYO", "LYOP02"),
    ("VIV1", "VI-VIAL", "AVIV01"), ("VIS1", "VI-SYRINGE", "AVIS01"),
    ("ASM1", "ASSEMBLY", "ASSY01"), ("PKV1", "PACK-VIAL", "PACK01"), ("PKS1", "PACK-SYRINGE", "PACK02"),
]
# production versions: which line may make which material; 2 mL syringes are only
# validated on the high-speed syringe line (one line), everything else on both lines of its type
SINGLE_LINE = {"SYR-2ML": "L4"}
# excipients in kg per litre of bulk
EXCIPIENTS = [
    ("EXC-HIS", "L-histidine buffer salts", ("VIAL", "LYO", "PFS"), 0.013),
    ("EXC-PS80", "Polysorbate 80", ("VIAL", "LYO", "PFS"), 0.0003),
    ("EXC-SUC", "Sucrose", ("LYO",), 0.067),
    ("EXC-NACL", "Sodium chloride", ("VIAL", "PFS"), 0.025),
]
# deliberately tight supply in the first month, so the schedule shows material waits:
# component -> day of the first month on which its next lot is released
LATE_LOTS = {"DS-P04": 15, "ROD-1ML": 10, "CTN-51000732": 18}
TARGET_BATCHES_PER_MONTH = {"VIAL": 6.5, "LYO": 6.5, "PFS": 6.5}  # about 500 batches in 24 months


def container_of(fmt: str, vol: float) -> str:
    return f"SYR-{vol:g}ML" if fmt == "PFS" else f"VIAL-{vol:g}ML"


def material_number(p_idx: int, fmt: str, vol: float) -> str:
    size_idx = {2: 1, 5: 2, 10: 3}[vol] if fmt != "PFS" else {1: 1, 2: 2}[vol]
    return f"5100{p_idx:02d}{FORMATS.index(fmt) + 1}{size_idx}"


def primary_packaging(fmt: str, vol: float):
    """(component, description, kind, step) used per unit for this presentation."""
    if fmt == "PFS":
        v = f"{vol:g}"
        return [(f"SYR-{v}ML", f"Syringe {v} mL, nested, staked needle", "PRIMARY_PACKAGING", "FILLING"),
                (f"PLG-{v}ML", f"Plunger stopper {v} mL", "PRIMARY_PACKAGING", "FILLING"),
                (f"ROD-{v}ML", f"Plunger rod {v} mL", "DEVICE", "ASSEMBLY"),
                (f"NSD-{v}ML", f"Needle safety device {v} mL", "DEVICE", "ASSEMBLY")]
    _c, _k, _v, _f, glass, stop = next(c for c in CONTAINERS if c[0] == container_of(fmt, vol))
    stopper = (f"LSTOP-{stop}", f"Lyo stopper {stop} mm") if fmt == "LYO" else (f"STOP-{stop}", f"Stopper {stop} mm")
    return [(f"VIAL-{glass}", f"Glass vial {glass}, ready-to-use", "PRIMARY_PACKAGING", "FILLING"),
            (stopper[0], stopper[1], "PRIMARY_PACKAGING", "FILLING"),
            (f"CAP-{stop}", f"Flip-off cap {stop} mm", "PRIMARY_PACKAGING", "FILLING")]


def _first_monday(year: int, month: int) -> date:
    d = date(year, month, 1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def _downtime_rows(start: str, months: int):
    first = month_start(start).year
    last = month_start(add_months(start, months - 1)).year
    rows = []
    for y in range(first - 1, last + 1):
        rows.append(("SITE", datetime(y, 12, 24), datetime(y + 1, 1, 2), "Site shutdown (year end)", "SHUTDOWN"))
        s = _first_monday(y, 8)
        rows.append(("SITE", datetime(s.year, s.month, s.day), datetime(s.year, s.month, s.day) + timedelta(days=14),
                     "Site shutdown (summer)", "SHUTDOWN"))
        # filling lines: planned maintenance twice a year, 4 weeks each, staggered so the two
        # lines of one type are never down together (a media fill follows automatically)
        for res, months_ in [("L1", (3, 9)), ("L2", (5, 11)), ("L3", (4, 10)), ("L4", (1, 7))]:
            for mon in months_:
                s = _first_monday(y, mon)
                s = datetime(s.year, s.month, s.day)
                rows.append((res, s, s + timedelta(days=28), "Planned maintenance (4 weeks)", "MAINTENANCE"))
        for res, mon, reason in [
            ("LY1", 4, "Freeze dryer requalification"), ("LY2", 11, "Freeze dryer requalification"),
            ("TH2", 6, "Thaw unit requalification"),
        ]:
            s = _first_monday(y, mon)
            s = datetime(s.year, s.month, s.day)
            rows.append((res, s, s + timedelta(days=5), reason, "REQUALIFICATION"))
    lo, hi = month_start(start), month_start(add_months(start, months))
    return [r for r in rows if r[2] > lo and r[1] < hi]


def generate(out_dir: str | Path, start: str = "2026-12", months: int = 24, seed: int = 42) -> Path:
    rng = random.Random(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    def write(name, header, rows):
        with open(out / name, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    write("products.csv", ["product_id", "name", "thaw_h", "compounding_h", "lyo_cycle_h", "substance"],
          [p + (SUBSTANCE[p[0]],) for p in PRODUCTS])
    write("containers.csv", ["container", "kind", "volume_ml", "fill_speed_factor"], [c[:4] for c in CONTAINERS])

    mats = []  # material, product, format, batch units, inspection h, description, assembly h, packaging h, container, lyo h, volume
    for pi, (pid, pname, _thaw, _comp, lyo_base) in enumerate(PRODUCTS, start=1):
        for fmt, vol in PRESENTATIONS[pid]:
            units = BATCH_UNITS[fmt, vol]
            step_h = lambda spec: math.ceil(spec[0] + units / spec[1]) if spec else 0
            mats.append((material_number(pi, fmt, vol), pid, fmt, units, step_h(INSPECTION[fmt]),
                         f"{pname}, {FORMAT_LABEL[fmt]} {vol:g} mL", step_h(ASSEMBLY.get(fmt)),
                         step_h(PACKAGING[fmt]), container_of(fmt, vol),
                         round(lyo_base * LYO_FACTOR[vol]) if fmt == "LYO" else "", vol))
    write("materials.csv", ["material", "product_id", "format", "container", "batch_units", "inspection_h",
                            "assembly_h", "packaging_h", "lyo_cycle_h", "description"],
          [(m[0], m[1], m[2], m[8], m[3], m[4], m[6], m[7], m[9], m[5]) for m in mats])

    write(
        "lines.csv",
        ["line_id", "name", "line_type", "setup_h", "clean_h", "ext_clean_h", "preference_cost"]
        + [f"rate_{f}" for f in FORMATS] + ["work_center"],
        [l[:7] + tuple(l[7].get(f, "") for f in FORMATS) + (l[8],) for l in LINES],
    )
    write("units.csv", ["unit_id", "pool", "work_center"], UNITS)
    pv_rows = []
    for m in mats:
        mat, fmt, cont = m[0], m[2], m[8]
        ltype = "SYRINGE" if fmt == "PFS" else "VIAL"
        lines_ok = [SINGLE_LINE[cont]] if cont in SINGLE_LINE else [l[0] for l in LINES if l[2] == ltype]
        for i, lid in enumerate(lines_ok, 1):
            pv_rows.append((mat, f"{i:04d}", lid, start + "-01", "9999-12-31"))
    write("production_versions.csv", ["material", "prod_version", "line_id", "valid_from", "valid_to"], pv_rows)

    # Demand: product mix per format, autumn seasonality, 3 %/yr growth, noise.
    weights = {}
    for fmt in FORMATS:
        raw = {m[0]: rng.uniform(0.5, 1.5) for m in mats if m[2] == fmt}
        tot = sum(raw.values())
        weights.update({k: v / tot for k, v in raw.items()})
    demand_rows, inv_rows = [], []
    for mat, _pid, fmt, units, *_ in mats:
        base = TARGET_BATCHES_PER_MONTH[fmt] * weights[mat] * units
        for t in range(months):
            mon = add_months(start, t)
            moy = int(mon[5:])
            season = 1 + 0.10 * math.cos(2 * math.pi * (moy - 10) / 12)
            growth = 1 + 0.03 * t / 12
            noise = rng.lognormvariate(0, 0.15)
            demand_rows.append((mat, mon, round(base * season * growth * noise)))
        inv_rows.append((mat, round(base * rng.uniform(1.3, 1.9)), round(base)))  # 1.3-1.9 months on hand
    write("demand.csv", ["material", "month", "demand_units"], demand_rows)
    write("inventory.csv", ["material", "on_hand_units", "safety_stock_units"], inv_rows)
    _write_materials(write, rng, mats, demand_rows, start, months)
    _write_orders(write, rng, mats, demand_rows, start)

    write(
        "downtime.csv",
        ["resource", "start", "end", "reason", "kind"],
        [(r, s.isoformat(), e.isoformat(), why, kind) for r, s, e, why, kind in _downtime_rows(start, months)],
    )
    (out / "params.json").write_text(json.dumps(DEFAULT_PARAMS, indent=2) + "\n")
    return out


LOOKAHEAD_MONTHS = 4  # planned orders exist in SAP this far ahead (the supply plan goes further)
FIRST_PLANNED_ORDER = 50010001


def lead_days(fmt: str, lyo_h) -> int:
    """Rough throughput time thaw -> packed, used to place planned start dates."""
    return 6 + (math.ceil((int(lyo_h or 0) + 8) / 24) if fmt == "LYO" else 0)


def _write_orders(write, rng, mats, demand_rows, start):
    """Supply plan as SAP holds it: firmed planned orders (from the supply planning system), of
    which those starting within the opening period are already converted into process orders."""
    now = month_start(start)
    horizon = DEFAULT_PARAMS["horizon_days"]
    info = {m[0]: m for m in mats}
    batches = []  # (due, material)
    carry = {}
    for mat, mon, d in sorted(demand_rows, key=lambda r: (r[0], r[1])):
        if mon >= add_months(start, LOOKAHEAD_MONTHS):
            continue
        exact = d / info[mat][3] + carry.get(mat, 0.0)
        n = int(round(exact))
        carry[mat] = exact - n
        ms = month_start(mon)
        days = (month_start(add_months(mon, 1)) - ms).days
        for k in range(n):
            due = ms + timedelta(days=int((k + 0.5) * days / n) + rng.randint(-2, 2))
            batches.append((due, mat))
    batches.sort()
    po, plo = [], []
    order_no, plan_no = DEFAULT_PARAMS["order_number_start"], FIRST_PLANNED_ORDER
    for due, mat in batches:
        m = info[mat]
        lead = lead_days(m[2], m[9])
        due = max(due, now + timedelta(days=lead + 2))
        begin = due - timedelta(days=lead)
        pv = "0001"
        if begin < now + timedelta(days=horizon):
            status = "REL" if begin < now + timedelta(days=7) else "CRTD"
            po.append((str(order_no), mat, m[3], "ST", pv, (due - timedelta(days=1)).date().isoformat(), status, str(plan_no)))
            order_no += 1
        else:
            plo.append((str(plan_no), mat, m[3], "ST", begin.date().isoformat(), (due - timedelta(days=1)).date().isoformat(), "X"))
        plan_no += 1
    write("process_orders.csv", ["order_no", "material", "qty", "uom", "prod_version", "due_date", "status",
                                 "planned_order"], po)
    write("planned_orders.csv", ["planned_order", "material", "qty", "uom", "start_date", "due_date", "firmed"], plo)
    # confirmations come from the shop floor (SAP); none yet at the start of the demo
    write("confirmations.csv", ["order_no", "operation", "work_center", "actual_start", "actual_end", "final"], [])


def _write_materials(write, rng, mats, demand_rows, start, months):
    """Components, bill of materials and component lots with QC release dates."""
    comps, bom, seen = [], [], set()

    def comp(c, desc, kind, uom):
        if c not in seen:
            seen.add(c)
            comps.append((c, desc, kind, uom))

    for pid, pname, *_ in PRODUCTS:
        comp(f"DS-{pid}", f"{pname} drug substance, {SUBSTANCE[pid].split(' (')[0]}, frozen", "DRUG_SUBSTANCE", "kg")
        comp(f"LFT-{pid}", f"{pname} patient leaflet", "SECONDARY_PACKAGING", "pc")
    for c, desc, _fmts, _q in EXCIPIENTS:
        comp(c, desc, "EXCIPIENT", "kg")
    comp("LBL-VIAL", "Vial label stock", "SECONDARY_PACKAGING", "pc")
    comp("LBL-SYR", "Syringe label stock", "SECONDARY_PACKAGING", "pc")
    for mat, pid, fmt, units, _insp, desc, _asm, _pack, _cont, _lyo, vol in mats:
        litres = units * vol / 1000
        bom.append((mat, f"DS-{pid}", round(litres * DS_G_PER_ML[fmt], 2), "THAW"))
        for c, _d, fmts, q in EXCIPIENTS:
            if fmt in fmts:
                bom.append((mat, c, round(litres * q, 3), "DISPENSING"))
        for c, d, kind, step in primary_packaging(fmt, vol):
            comp(c, d, kind, "pc")
            bom.append((mat, c, round(units * (1.01 if step == "ASSEMBLY" else 1.03)), step))
        comp(f"CTN-{mat}", f"Folding carton, {desc}", "SECONDARY_PACKAGING", "pc")
        bom.append((mat, "LBL-SYR" if fmt == "PFS" else "LBL-VIAL", round(units * 1.02), "PACKAGING"))
        bom.append((mat, f"CTN-{mat}", units, "PACKAGING"))
        bom.append((mat, f"LFT-{pid}", units, "PACKAGING"))
    write("components.csv", ["component", "description", "kind", "uom"], comps)
    write("bom.csv", ["material", "component", "qty", "step"], bom)

    # monthly need per component from average demand (in batches)
    avg_batches = {}
    units_of = {m[0]: m[3] for m in mats}
    for mat, _mon, d in demand_rows:
        avg_batches[mat] = avg_batches.get(mat, 0) + d / units_of[mat] / months
    need, per_batch = {}, {}
    for mat, comp, qty, _step in bom:
        need[comp] = need.get(comp, 0) + qty * avg_batches[mat]
        per_batch[comp] = max(per_batch.get(comp, 0), qty)  # a lot must cover at least one batch
    t0 = month_start(start)
    lots, seq = [], 1
    for comp, *_ in comps:
        monthly = need.get(comp, 0)
        if monthly <= 0:
            continue
        every = 1 if comp.startswith("DS-") else 2  # DS monthly, everything else every 2 months
        late_day = LATE_LOTS.get(comp)
        ds = comp.startswith("DS-")  # drug substance: frozen stock usually covers more than a month
        floor = (3.0 if late_day else 1.5) * per_batch[comp]  # the deliberately late lot must not create a shortage
        init = monthly * 0.15 if late_day else max(monthly * (2.0 if ds else every + 0.6), floor)
        lots.append((comp, f"{seq:07d}", _round(init), (t0 - timedelta(days=rng.randint(5, 60))).isoformat()))
        seq += 1
        for k in range(0, months + 1, every):
            rel = month_start(add_months(start, k)) - timedelta(days=5 + rng.randint(-3, 3))
            if k == 0 and late_day:
                rel = t0 + timedelta(days=late_day - 1, hours=8)
            elif k == 0:
                continue  # already covered by the initial released stock
            lots.append((comp, f"{seq:07d}", _round(max(monthly * every * (1.25 if ds else 1.15), floor)), rel.isoformat()))
            seq += 1
    # SAP-like stock status: released before the planning start; in quality inspection if expected within
    # 6 weeks; otherwise a planned receipt (purchase order / inbound delivery, still to be tested)
    def status(rel: str) -> str:
        r = datetime.fromisoformat(rel)
        if r <= t0:
            return "UNRESTRICTED"
        return "QUALITY" if r <= t0 + timedelta(days=42) else "PLANNED"
    # shelf life from release (months) per kind; one released leaflet lot expires soon and one drug
    # substance lot is blocked, so the stock monitor has something to show
    kind_of = {c[0]: c[2] for c in comps}
    life = {"DRUG_SUBSTANCE": 18, "EXCIPIENT": 36, "PRIMARY_PACKAGING": 60, "SECONDARY_PACKAGING": 48, "DEVICE": 48}
    rows, first_leaflet, blocked = [], True, False
    for comp, lot, qty, rel in lots:
        st = status(rel)
        exp = datetime.fromisoformat(rel) + timedelta(days=30 * life.get(kind_of.get(comp, ""), 36))
        if first_leaflet and comp.startswith("LFT-") and st == "UNRESTRICTED":
            exp, first_leaflet = t0 + timedelta(days=25), False
        if not blocked and comp.startswith("DS-") and st == "PLANNED":
            st, blocked = "BLOCKED", True
        rows.append((comp, lot, qty, rel, st, exp.date().isoformat()))
    write("lots.csv", ["component", "lot", "qty", "release_date", "status", "expiry_date"], rows)


def _round(q: float) -> float:
    if q >= 1000:
        return float(round(q, -2))
    return round(q, 1)

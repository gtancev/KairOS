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
    ("L1", "Vial line 1 (legacy)", "VIAL", 2, 8, 24, 1.0, {"VIAL": 3000, "LYO": 2400}, "FILV01"),
    ("L2", "Vial line 2 (high-speed)", "VIAL", 2, 6, 24, 0.0, {"VIAL": 6000, "LYO": 4800}, "FILV02"),
    ("L3", "Syringe line 1 (legacy)", "SYRINGE", 2, 8, 24, 1.0, {"PFS": 3600}, "FILS01"),
    ("L4", "Syringe line 2 (high-speed)", "SYRINGE", 2, 6, 24, 0.0, {"PFS": 7500}, "FILS02"),
]
UNITS = [  # unit, pool, SAP work centre / resource
    ("TH1", "THAW", "THAW01"), ("TH2", "THAW", "THAW02"), ("TH3", "THAW", "THAW03"),
    ("DB1", "DISP", "DISP01"),
    ("V1", "VESSEL", "COMP01"), ("V2", "VESSEL", "COMP02"), ("V3", "VESSEL", "COMP03"),
    ("R1", "RECV", "STOR01"), ("R2", "RECV", "STOR02"), ("R3", "RECV", "STOR03"), ("R4", "RECV", "STOR04"),
    ("LY1", "LYO", "LYOP01"), ("LY2", "LYO", "LYOP02"),
    ("VIV1", "VI-VIAL", "AVIV01"), ("VIS1", "VI-SYRINGE", "AVIS01"),
    ("ASM1", "ASSEMBLY", "ASSY01"), ("PKV1", "PACK-VIAL", "PACK01"), ("PKS1", "PACK-SYRINGE", "PACK02"),
]
# master recipes (as SAP copies them into each process order): every operation names an area work
# centre; which compounding and storage vessels a material may use comes from the equipment matrix
# (from the manufacturing instructions), and the scheduler picks among them


def recipe_operations(product_id: str, fmt: str) -> list:
    """(operation, work centre) of a process order of this product, as copied from the master recipe."""
    ops = [("0010", "THAW"), ("0020", "DISP"), ("0030", "COMP"), ("0035", "STOR"), ("0040", "FILL")]
    if fmt == "LYO":
        ops.append(("0050", "LYOP"))
    ops.append(("0060", "AVI"))
    if fmt == "PFS":
        ops.append(("0070", "ASSY"))
    return ops + [("0080", "PACK")]


def allowed_vessels(material: str) -> dict:
    """Equipment matrix of the demo plant: two of three compounding vessels and two of four storage vessels
    per material number."""
    n = int("".join(c for c in material if c.isdigit()) or 0)
    return {"VESSEL": [f"V{n % 3 + 1}", f"V{(n + 1) % 3 + 1}"], "RECV": [f"R{n % 4 + 1}", f"R{(n + 2) % 4 + 1}"]}


# readable names of the units (shown in the screens; the unit id stays the key)
UNIT_NAMES = {
    "TH1": "Thaw unit 1", "TH2": "Thaw unit 2", "TH3": "Thaw unit 3", "DB1": "Dispensing booth",
    "V1": "Compounding vessel 1", "V2": "Compounding vessel 2", "V3": "Compounding vessel 3",
    "R1": "Storage vessel 1", "R2": "Storage vessel 2", "R3": "Storage vessel 3", "R4": "Storage vessel 4",
    "LY1": "Freeze dryer 1", "LY2": "Freeze dryer 2", "VIV1": "Inspection machine vials",
    "VIS1": "Inspection machine syringes", "ASM1": "Assembly line", "PKV1": "Packaging line vials",
    "PKS1": "Packaging line syringes",
}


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
    write("units.csv", ["unit_id", "pool", "work_center", "name"], [(u, p, w, UNIT_NAMES.get(u, "")) for u, p, w in UNITS])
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


HISTORY_DAYS = 365
HISTORY_BATCHES_PER_MONTH = 20


def _history(rng, mats, now):
    """One year of production before the demo start: completed process orders (CNF, TECO) with
    their confirmations, placed on the equipment without overlaps (as SAP would report them)."""
    prod = {p[0]: p for p in PRODUCTS}
    cont = {c[0]: c for c in CONTAINERS}
    wc = {u: w for u, _p, w in UNITS} | {l[0]: l[8] for l in LINES}
    pool = {}
    for u, pl, _w in UNITS:
        pool.setdefault(pl, []).append(u)
    free = {r: now - timedelta(days=HISTORY_DAYS + 10) for r in wc}
    line_state = {l[0]: [0, None] for l in LINES}  # batches since extended cleaning, last container
    n = int(HISTORY_BATCHES_PER_MONTH * 12)
    t0 = now - timedelta(days=HISTORY_DAYS)
    targets = sorted(t0 + timedelta(hours=rng.uniform(0, (HISTORY_DAYS - 4) * 24)) for _ in range(n))
    h = lambda x: timedelta(hours=x)
    rows = []
    for target in targets:
        m = rng.choice(mats)
        mat, pid, fmt, units, insp_h, _desc, asm_h, pack_h, container, lyo_h, _vol = m
        _p, _n, thaw_h, comp_h, _lb = prod[pid]
        ltype = "SYRINGE" if fmt == "PFS" else "VIAL"
        lines = [l for l in LINES if l[2] == ltype and (container not in SINGLE_LINE or l[0] == SINGLE_LINE[container])]
        fill_of = {l[0]: math.ceil(l[3] + units / (l[7][fmt] * cont[container][3])) for l in lines}
        lead = thaw_h + 3 + comp_h + 3 + 2  # thaw -> fill start, without waiting
        allowed = allowed_vessels(mat)
        best = None
        for l in lines:
            co = h(6) if line_state[l[0]][1] not in (None, container) else h(0)
            fs = max(target + h(lead), free[l[0]] + co)
            for _ in range(200):  # move later until thaw unit, booth and vessel are free for the chain
                fl = fs - h(3 + rng.choice((0, 1, 2)))  # filtration start
                cs = fl - h(comp_h + rng.choice((0, 1)))
                ds = cs - h(3 + rng.choice((0, 1, 2)))
                te = ds - h(rng.choice((0, 2, 4, 6)))
                ts = te - h(thaw_h)
                tu = min(pool["THAW"], key=lambda u: free[u])
                vu = min(allowed["VESSEL"], key=lambda u: free[u])
                ru = min(allowed["RECV"], key=lambda u: free[u])
                late = max(free[tu] - ts, free["DB1"] - ds, free[vu] - cs, free[ru] - fl, timedelta(0))
                if late == timedelta(0):
                    break
                fs += late
            cand = (fs, l, ts, te, ds, cs, tu, vu, co, fl, ru)
            if best is None or cand[0] < best[0]:
                best = cand
        fs, l, ts, te, ds, cs, tu, vu, co, fl, ru = best
        fe = fs + h(fill_of[l[0]])
        ops = [("0010", tu, ts, te), ("0020", "DB1", ds, ds + h(3)), ("0030", vu, cs, cs + h(comp_h)),
               ("0035", ru, fl, fl + h(3)), ("0040", l[0], fs, fe)]
        ready = fe
        if fmt == "LYO":
            lu = min(pool["LYO"], key=lambda u: free[u])
            ls = max(fe + h(rng.choice((0, 1))), free[lu])
            ops.append(("0050", lu, ls, ls + h(int(lyo_h))))
            free[lu] = ls + h(int(lyo_h) + 8)
            ready = ls + h(int(lyo_h))
        vi = pool["VI-SYRINGE" if fmt == "PFS" else "VI-VIAL"][0]
        is_ = max(ready + h(rng.choice((0, 2, 4))), free[vi])
        ops.append(("0060", vi, is_, is_ + h(insp_h)))
        free[vi] = is_ + h(insp_h)
        last = is_ + h(insp_h)
        if asm_h:
            a_ = max(last, free["ASM1"])
            ops.append(("0070", "ASM1", a_, a_ + h(asm_h)))
            free["ASM1"] = last = a_ + h(asm_h)
        pk = pool["PACK-SYRINGE" if fmt == "PFS" else "PACK-VIAL"][0]
        p_ = max(last + h(rng.choice((0, 2, 6))), free[pk])
        ops.append(("0080", pk, p_, p_ + h(pack_h)))
        free[pk] = packed = p_ + h(pack_h)
        if packed >= now - timedelta(hours=12):
            continue  # would still be running at the demo start
        free[tu], free["DB1"], free[vu], free[ru] = te, ds + h(3), fl + h(3 + 4), fe + h(4)
        cnt = line_state[l[0]][0] + 1
        after = l[4] + (l[5] if cnt % 5 == 0 else 0)
        line_state[l[0]] = [cnt % 5, container]
        free[l[0]] = fe + h(after)
        rows.append((packed, mat, units, l[0], ops))
    rows.sort(key=lambda r: r[4][0][2])
    return rows, wc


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
    # one year of history before the start: completed orders and their confirmations
    hist, wc = _history(rng, mats, now)
    first = DEFAULT_PARAMS["order_number_start"] - len(hist)
    hist_po, conf = [], []
    for i, (packed, mat, units, lid, ops) in enumerate(hist):
        no = str(first + i).zfill(7)
        due = (packed + timedelta(days=rng.choice((-6, -3, -1, 1, 2, 3, 5, 8, 10)))).date()
        hist_po.append((no, mat, units, "ST", "0001", due.isoformat(), "TECO" if packed < now - timedelta(days=30) else "CNF", ""))
        for opno, res, a, z in ops:
            conf.append((no, opno, wc[res], a.isoformat(timespec="minutes"), z.isoformat(timespec="minutes"), "X"))
    write("process_orders.csv", ["order_no", "material", "qty", "uom", "prod_version", "due_date", "status",
                                 "planned_order"], hist_po + po)
    write("planned_orders.csv", ["planned_order", "material", "qty", "uom", "start_date", "due_date", "firmed"], plo)
    write("confirmations.csv", ["order_no", "operation", "work_center", "actual_start", "actual_end", "final"], conf)
    write("equipment_matrix.csv", ["material", "unit"],
          [(m[0], u) for m in mats for pool_units in allowed_vessels(m[0]).values() for u in pool_units])
    write("order_operations.csv", ["order_no", "operation", "work_center"],
          [(r[0], op, wc) for r in po for op, wc in recipe_operations(info[r[1]][1], info[r[1]][2])])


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

"""Synthetic but realistic dataset for an aseptic fill-finish site.

10 products x 3 formats (liquid vial, lyophilised vial, prefilled syringe)
= 30 ERP material numbers, about 33 batches per month, 4 filling lines
(legacy + high-speed for vials, legacy + high-speed for syringes),
3 thaw units, 2 freeze dryers. Thawing and lyophilisation are the
intended bottlenecks.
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
    # id, name, thaw_h, compounding_h, lyo_cycle_h
    ("P01", "Alpha mAb", 36, 6, 72),
    ("P02", "Beta peptide", 42, 8, 84),
    ("P03", "Gamma enzyme", 48, 6, 96),
    ("P04", "Delta mAb", 54, 7, 108),
    ("P05", "Epsilon fusion protein", 60, 8, 90),
    ("P06", "Zeta peptide", 36, 6, 78),
    ("P07", "Eta mAb", 48, 7, 100),
    ("P08", "Theta enzyme", 60, 6, 86),
    ("P09", "Iota bispecific", 42, 8, 92),
    ("P10", "Kappa mAb", 54, 7, 80),
]
FORMAT_SPEC = {  # batch units, visual inspection h, label, assembly h, packaging h
    "VIAL": (20000, 10, "liquid vial", 0, 8),
    "LYO": (12000, 8, "lyophilised vial", 0, 6),
    "PFS": (25000, 12, "prefilled syringe", 10, 10),
}
LINES = [
    # id, name, type, setup_h, clean_h, ext_clean_h, preference_cost, rates
    ("L1", "VFL-1 legacy vial line", "VIAL", 3, 8, 24, 1.0, {"VIAL": 1800, "LYO": 1500}),
    ("L2", "VFL-2 high-speed vial line", "VIAL", 3, 6, 24, 0.0, {"VIAL": 4000, "LYO": 3200}),
    ("L3", "SFL-1 legacy syringe line", "SYRINGE", 3, 8, 24, 1.0, {"PFS": 2400}),
    ("L4", "SFL-2 high-speed syringe line", "SYRINGE", 3, 6, 24, 0.0, {"PFS": 6000}),
]
UNITS = [
    ("TH1", "THAW"), ("TH2", "THAW"), ("TH3", "THAW"),
    ("DB1", "DISP"),
    ("V1", "VESSEL"), ("V2", "VESSEL"), ("V3", "VESSEL"),
    ("LY1", "LYO"), ("LY2", "LYO"),
    ("VIV1", "VI-VIAL"), ("VIS1", "VI-SYRINGE"),
    ("ASM1", "ASSEMBLY"), ("PKV1", "PACK-VIAL"), ("PKS1", "PACK-SYRINGE"),
]
# drug substance per batch (kg) by format
DS_KG = {"VIAL": 2.0, "LYO": 1.2, "PFS": 2.5}
SHARED_COMPONENTS = [
    # component, description, kind, uom, formats, step, qty per batch (None: per unit x factor)
    ("EXC-HIS", "L-histidine buffer salts", "EXCIPIENT", "kg", "VIAL LYO PFS", "DISPENSING", 0.8),
    ("EXC-PS80", "Polysorbate 80", "EXCIPIENT", "kg", "VIAL LYO PFS", "DISPENSING", 0.02),
    ("EXC-SUC", "Sucrose", "EXCIPIENT", "kg", "LYO", "DISPENSING", 4.0),
    ("EXC-NACL", "Sodium chloride", "EXCIPIENT", "kg", "VIAL PFS", "DISPENSING", 1.5),
    ("VIAL-6R", "Glass vial 6R, ready-to-use", "PRIMARY_PACKAGING", "pc", "VIAL", "FILLING", 1.03),
    ("VIAL-10R", "Glass vial 10R, ready-to-use", "PRIMARY_PACKAGING", "pc", "LYO", "FILLING", 1.03),
    ("STOP-20", "Stopper 20 mm", "PRIMARY_PACKAGING", "pc", "VIAL", "FILLING", 1.03),
    ("STOP-LYO", "Lyo stopper 20 mm", "PRIMARY_PACKAGING", "pc", "LYO", "FILLING", 1.03),
    ("CAP-20", "Flip-off cap 20 mm", "PRIMARY_PACKAGING", "pc", "VIAL LYO", "FILLING", 1.03),
    ("SYR-1ML", "Syringe 1 mL, nested, staked needle", "PRIMARY_PACKAGING", "pc", "PFS", "FILLING", 1.03),
    ("PLG-1ML", "Plunger stopper 1 mL", "PRIMARY_PACKAGING", "pc", "PFS", "FILLING", 1.03),
    ("ROD-1ML", "Plunger rod 1 mL", "DEVICE", "pc", "PFS", "ASSEMBLY", 1.01),
    ("NSD-1ML", "Needle safety device 1 mL", "DEVICE", "pc", "PFS", "ASSEMBLY", 1.01),
    ("LBL-VIAL", "Vial label stock", "SECONDARY_PACKAGING", "pc", "VIAL LYO", "PACKAGING", 1.02),
    ("LBL-SYR", "Syringe label stock", "SECONDARY_PACKAGING", "pc", "PFS", "PACKAGING", 1.02),
]
# deliberately tight supply in the first month, so the schedule shows material waits:
# component -> day of the first month on which its next lot is released
LATE_LOTS = {"DS-P04": 15, "ROD-1ML": 10, "CTN-51000730": 18}
TARGET_BATCHES_PER_MONTH = {"VIAL": 10.0, "LYO": 10.0, "PFS": 10.0}


def material_number(p_idx: int, f_idx: int) -> str:
    return f"5100{p_idx:02d}{f_idx + 1}0"


def _first_monday(year: int, month: int) -> date:
    d = date(year, month, 1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def _downtime_rows(start: str, months: int):
    first = month_start(start).year
    last = month_start(add_months(start, months - 1)).year
    rows = []
    for y in range(first - 1, last + 1):
        rows.append(("SITE", datetime(y, 12, 24), datetime(y + 1, 1, 2), "Site shutdown (year end)"))
        s = _first_monday(y, 8)
        rows.append(("SITE", datetime(s.year, s.month, s.day), datetime(s.year, s.month, s.day) + timedelta(days=14),
                     "Site shutdown (summer)"))
        for res, mon, reason in [
            ("L1", 3, "Annual maintenance"), ("L2", 5, "Annual maintenance"),
            ("L3", 9, "Annual maintenance"), ("L4", 10, "Annual maintenance"),
            ("LY1", 4, "Freeze dryer requalification"), ("LY2", 11, "Freeze dryer requalification"),
            ("TH2", 6, "Thaw unit requalification"),
        ]:
            s = _first_monday(y, mon)
            s = datetime(s.year, s.month, s.day)
            rows.append((res, s, s + timedelta(days=7 if res[0] in "L" else 5), reason))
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

    write("products.csv", ["product_id", "name", "thaw_h", "compounding_h", "lyo_cycle_h"], PRODUCTS)

    mats = []
    for pi, (pid, pname, *_rest) in enumerate(PRODUCTS, start=1):
        for fi, fmt in enumerate(FORMATS):
            units, insp, label, asm, pack = FORMAT_SPEC[fmt]
            mats.append((material_number(pi, fi), pid, fmt, units, insp, f"{pname}, {label}", asm, pack))
    write("materials.csv", ["material", "product_id", "format", "batch_units", "inspection_h", "description",
                            "assembly_h", "packaging_h"], mats)

    write(
        "lines.csv",
        ["line_id", "name", "line_type", "setup_h", "clean_h", "ext_clean_h", "preference_cost"]
        + [f"rate_{f}" for f in FORMATS],
        [l[:7] + tuple(l[7].get(f, "") for f in FORMATS) for l in LINES],
    )
    write("units.csv", ["unit_id", "pool"], UNITS)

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
        inv_rows.append((mat, round(base * rng.uniform(0.8, 1.4)), round(base)))
    write("demand.csv", ["material", "month", "demand_units"], demand_rows)
    write("inventory.csv", ["material", "on_hand_units", "safety_stock_units"], inv_rows)
    _write_materials(write, rng, mats, demand_rows, start, months)

    write(
        "downtime.csv",
        ["resource", "start", "end", "reason"],
        [(r, s.isoformat(), e.isoformat(), why) for r, s, e, why in _downtime_rows(start, months)],
    )
    (out / "params.json").write_text(json.dumps(DEFAULT_PARAMS, indent=2) + "\n")
    return out


def _write_materials(write, rng, mats, demand_rows, start, months):
    """Components, bill of materials and component lots with QC release dates."""
    comps, bom = [], []
    for pid, pname, *_ in PRODUCTS:
        comps.append((f"DS-{pid}", f"{pname} drug substance, frozen", "DRUG_SUBSTANCE", "kg"))
        comps.append((f"LFT-{pid}", f"{pname} patient leaflet", "SECONDARY_PACKAGING", "pc"))
    for c, desc, kind, uom, *_ in SHARED_COMPONENTS:
        comps.append((c, desc, kind, uom))
    for mat, pid, fmt, units, _insp, desc, *_ in mats:
        comps.append((f"CTN-{mat}", f"Folding carton, {desc}", "SECONDARY_PACKAGING", "pc"))
        bom.append((mat, f"DS-{pid}", DS_KG[fmt], "THAW"))
        for c, _d, _k, _u, fmts, step, q in SHARED_COMPONENTS:
            if fmt in fmts.split():
                bom.append((mat, c, round(q * units) if q > 0.9 and q < 1.1 else q, step))
        bom.append((mat, f"CTN-{mat}", units, "PACKAGING"))
        bom.append((mat, f"LFT-{pid}", units, "PACKAGING"))
    write("components.csv", ["component", "description", "kind", "uom"], comps)
    write("bom.csv", ["material", "component", "qty", "step"], bom)

    # monthly need per component from average demand (in batches)
    avg_batches = {}
    units_of = {m[0]: m[3] for m in mats}
    for mat, _mon, d in demand_rows:
        avg_batches[mat] = avg_batches.get(mat, 0) + d / units_of[mat] / months
    need = {}
    for mat, comp, qty, _step in bom:
        need[comp] = need.get(comp, 0) + qty * avg_batches[mat]
    t0 = month_start(start)
    lots, seq = [], 1
    for comp, *_ in comps:
        monthly = need.get(comp, 0)
        if monthly <= 0:
            continue
        every = 1 if comp.startswith("DS-") else 2  # DS monthly, everything else every 2 months
        late_day = LATE_LOTS.get(comp)
        init = monthly * (0.15 if late_day else every + 0.3)
        lots.append((comp, f"{seq:07d}", _round(init), (t0 - timedelta(days=rng.randint(5, 60))).isoformat()))
        seq += 1
        for k in range(0, months + 1, every):
            rel = month_start(add_months(start, k)) - timedelta(days=5 + rng.randint(-3, 3))
            if k == 0 and late_day:
                rel = t0 + timedelta(days=late_day - 1, hours=8)
            elif k == 0:
                continue  # already covered by the initial released stock
            lots.append((comp, f"{seq:07d}", _round(monthly * every * 1.15), rel.isoformat()))
            seq += 1
    write("lots.csv", ["component", "lot", "qty", "release_date"], lots)


def _round(q: float) -> float:
    if q >= 1000:
        return float(round(q, -2))
    return round(q, 1)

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
FORMAT_SPEC = {  # batch units, visual inspection hours, label
    "VIAL": (20000, 10, "liquid vial"),
    "LYO": (12000, 8, "lyophilised vial"),
    "PFS": (25000, 12, "prefilled syringe"),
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
]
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
            units, insp, label = FORMAT_SPEC[fmt]
            mats.append((material_number(pi, fi), pid, fmt, units, insp, f"{pname}, {label}"))
    write("materials.csv", ["material", "product_id", "format", "batch_units", "inspection_h", "description"], mats)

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

    write(
        "downtime.csv",
        ["resource", "start", "end", "reason"],
        [(r, s.isoformat(), e.isoformat(), why) for r, s, e, why in _downtime_rows(start, months)],
    )
    (out / "params.json").write_text(json.dumps(DEFAULT_PARAMS, indent=2) + "\n")
    return out

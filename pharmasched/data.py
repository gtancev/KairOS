"""Master data model, CSV loading and calendar arithmetic.

Everything the planners need is plain CSV in a data directory, so the synthetic
dataset can later be swapped for ERP extracts without touching the solvers.
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

FORMATS = ("VIAL", "LYO", "PFS")
# Lyophilised vials are filled on vial lines, then go to a freeze dryer.
LINE_TYPE_OF_FORMAT = {"VIAL": "VIAL", "LYO": "VIAL", "PFS": "SYRINGE"}
INSPECTION_POOL_OF_LINE_TYPE = {"VIAL": "VI-VIAL", "SYRINGE": "VI-SYRINGE"}
POOLS = ("THAW", "DISP", "VESSEL", "LYO", "VI-VIAL", "VI-SYRINGE")
SITE = "SITE"  # a downtime row on SITE blocks every resource

DEFAULT_PARAMS: dict = {
    "dispensing_h": 4,
    "vessel_clean_h": 4,  # CIP/SIP of the compounding vessel after the fill
    "lyo_turnaround_h": 8,  # unload, defrost, CIP/SIP of the freeze dryer
    "max_thaw_to_dispense_h": 24,  # thawed drug substance hold
    "max_dispense_to_compound_h": 12,
    "max_compound_to_fill_end_h": 36,  # bulk hold time (aseptic)
    "max_fill_to_lyo_h": 2,
    "campaign_size": 5,  # extended cleaning after every N batches on a line
    "pre_thaw_h": 72,  # thawing for the first batches may start before the month
    "tactical_efficiency": {
        "LINE": 0.85,
        "THAW": 0.90,
        "DISP": 0.90,
        "VESSEL": 0.85,
        "LYO": 0.90,
        "VI-VIAL": 0.85,
        "VI-SYRINGE": 0.85,
    },
    "cost_backlog_per_batch": 1000,
    "cost_ss_shortfall_per_batch": 50,
    "cost_holding_per_batch_month": 2,
}


@dataclass(frozen=True)
class Product:
    product_id: str
    name: str
    thaw_h: int
    compounding_h: int
    lyo_cycle_h: int


@dataclass(frozen=True)
class Material:
    material: str  # ERP material number
    product_id: str
    fmt: str
    batch_units: int
    inspection_h: int
    description: str

    @property
    def line_type(self) -> str:
        return LINE_TYPE_OF_FORMAT[self.fmt]

    @property
    def is_lyo(self) -> bool:
        return self.fmt == "LYO"

    @property
    def inspection_pool(self) -> str:
        return INSPECTION_POOL_OF_LINE_TYPE[self.line_type]


@dataclass(frozen=True)
class Line:
    line_id: str
    name: str
    line_type: str
    setup_h: int
    clean_h: int  # cleaning + sterilisation after every batch
    ext_clean_h: int  # extended cleaning after every campaign
    preference_cost: float
    rates: dict = field(hash=False, compare=False)  # format -> units per hour

    def can_fill(self, m: Material) -> bool:
        return self.line_type == m.line_type and self.rates.get(m.fmt, 0) > 0

    def fill_h(self, m: Material) -> int:
        return math.ceil(self.setup_h + m.batch_units / self.rates[m.fmt])


@dataclass(frozen=True)
class Downtime:
    resource: str
    start: datetime
    end: datetime
    reason: str


# --------------------------------------------------------------------------- calendar
def month_start(month: str) -> datetime:
    y, m = map(int, month.split("-"))
    return datetime(y, m, 1)


def month_end(month: str) -> datetime:
    s = month_start(month)
    return datetime(s.year + (s.month == 12), s.month % 12 + 1, 1)


def add_months(month: str, k: int) -> str:
    y, m = map(int, month.split("-"))
    idx = y * 12 + (m - 1) + k
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def hours(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 3600.0


def merge_windows(windows):
    out = []
    for s, e in sorted(windows):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


# --------------------------------------------------------------------------- dataset
@dataclass
class Dataset:
    products: dict
    materials: dict
    lines: dict
    units: dict  # unit_id -> pool
    demand: dict  # (material, month) -> units
    inventory: dict  # material -> (on_hand_units, safety_stock_units)
    downtime: list
    params: dict

    def units_in(self, pool: str) -> list:
        return sorted(u for u, p in self.units.items() if p == pool)

    def months(self) -> list:
        return sorted({m for _, m in self.demand})

    def product_of(self, material: str) -> Product:
        return self.products[self.materials[material].product_id]

    def downtime_windows(self, resource: str, start: datetime, end: datetime):
        ws = []
        for d in self.downtime:
            if d.resource in (resource, SITE) and d.end > start and d.start < end:
                ws.append((max(d.start, start), min(d.end, end)))
        return merge_windows(ws)

    def available_hours(self, resource: str, start: datetime, end: datetime) -> float:
        lost = sum(hours(s, e) for s, e in self.downtime_windows(resource, start, end))
        return hours(start, end) - lost

    def pool_available_hours(self, pool: str, start: datetime, end: datetime) -> float:
        return sum(self.available_hours(u, start, end) for u in self.units_in(pool))


def _rows(path: Path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def load_dataset(data_dir: str | Path) -> Dataset:
    d = Path(data_dir)
    products = {
        r["product_id"]: Product(
            r["product_id"], r["name"], int(r["thaw_h"]), int(r["compounding_h"]), int(r["lyo_cycle_h"])
        )
        for r in _rows(d / "products.csv")
    }
    materials = {
        r["material"]: Material(
            r["material"], r["product_id"], r["format"], int(r["batch_units"]),
            int(r["inspection_h"]), r["description"],
        )
        for r in _rows(d / "materials.csv")
    }
    lines = {}
    for r in _rows(d / "lines.csv"):
        rates = {f: float(r[f"rate_{f}"]) for f in FORMATS if r.get(f"rate_{f}")}
        lines[r["line_id"]] = Line(
            r["line_id"], r["name"], r["line_type"], int(r["setup_h"]), int(r["clean_h"]),
            int(r["ext_clean_h"]), float(r["preference_cost"]), rates,
        )
    units = {r["unit_id"]: r["pool"] for r in _rows(d / "units.csv")}
    demand = {(r["material"], r["month"]): float(r["demand_units"]) for r in _rows(d / "demand.csv")}
    inventory = {
        r["material"]: (float(r["on_hand_units"]), float(r["safety_stock_units"]))
        for r in _rows(d / "inventory.csv")
    }
    downtime = [
        Downtime(r["resource"], datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"]), r["reason"])
        for r in _rows(d / "downtime.csv")
    ]
    params = json.loads(json.dumps(DEFAULT_PARAMS))
    pfile = d / "params.json"
    if pfile.exists():
        user = json.loads(pfile.read_text())
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(params.get(k), dict):
                params[k].update(v)
            else:
                params[k] = v
    return Dataset(products, materials, lines, units, demand, inventory, downtime, params)

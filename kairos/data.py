"""Master data model, CSV loading and calendar arithmetic.

Everything the planners need is plain CSV in a data directory, so the synthetic
dataset can later be swapped for ERP extracts without touching the solvers.
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

FORMATS = ("VIAL", "LYO", "PFS")
# Lyophilised vials are filled on vial lines, then go to a freeze dryer.
LINE_TYPE_OF_FORMAT = {"VIAL": "VIAL", "LYO": "VIAL", "PFS": "SYRINGE"}
INSPECTION_POOL_OF_LINE_TYPE = {"VIAL": "VI-VIAL", "SYRINGE": "VI-SYRINGE"}
PACKAGING_POOL_OF_LINE_TYPE = {"VIAL": "PACK-VIAL", "SYRINGE": "PACK-SYRINGE"}
POOLS = ("THAW", "DISP", "VESSEL", "RECV", "LYO", "VI-VIAL", "VI-SYRINGE", "VI-LYO", "ASSEMBLY", "PACK-VIAL", "PACK-SYRINGE")
# process steps that consume components (bill of materials)
BOM_STEPS = ("THAW", "DISPENSING", "FILLING", "ASSEMBLY", "PACKAGING")
SITE = "SITE"  # a downtime row on SITE blocks every resource
# downtime kinds; MEDIA_FILL is an aseptic process simulation (APS) on a filling line
DOWNTIME_KINDS = ("SHUTDOWN", "MAINTENANCE", "MEDIA_FILL", "REQUALIFICATION")

# process steps as SAP operations of the process order (operation number, text)
OPERATIONS = [
    ("thaw", "0010", "Thaw drug substance"),
    ("dispensing", "0020", "Dispensing"),
    ("compounding", "0030", "Compounding incl. microbial filtration"),
    ("filling", "0040", "Aseptic filling"),
    ("lyophilisation", "0050", "Lyophilisation"),
    ("inspection", "0060", "Visual inspection"),
    ("assembly", "0070", "Assembly"),
    ("packaging", "0080", "Packaging"),
]
STEP_OF_OPERATION = {op: step for step, op, _t in OPERATIONS}
# the operation that occupies a unit of each equipment pool (storage vessels have none: compounding ends with
# the filtration into one, and which one comes from the equipment matrix)
OPERATION_OF_POOL = {"THAW": "0010", "DISP": "0020", "VESSEL": "0030", "LYO": "0050", "VI-VIAL": "0060",
                     "VI-SYRINGE": "0060", "VI-LYO": "0060", "ASSEMBLY": "0070", "PACK-VIAL": "0080", "PACK-SYRINGE": "0080"}

DEFAULT_PARAMS: dict = {
    # SAP organisational data (also used without SAP, so a later connection maps 1:1)
    "plant": "1000",
    "order_type": "PI01",  # process order type
    "order_number_start": 1000001,  # internal number range for process orders
    "dispensing_h": 3,
    "vessel_clean_h": 4,  # CIP/SIP of a vessel once it is empty (compounding: after filtration; storage: after the fill)
    "thaw_clean_h": 0,  # cleaning of a thaw unit after each thaw (0: free again right away)
    "filtration_h": 3,  # microbial filtration incl. filter integrity tests, compounding vessel -> storage vessel
    "lyo_turnaround_h": 8,  # unload, defrost, CIP/SIP of the freeze dryer
    "max_thaw_to_dispense_h": 24,  # thawed drug substance hold
    "max_dispense_to_compound_h": 12,
    "max_compound_to_filter_h": 12,  # bioburden hold: compounding end -> filtration start
    "max_filter_to_fill_end_h": 24,  # sterile bulk hold: filtration end -> fill end
    "max_fill_to_lyo_h": 2,
    # optional holds after filling (0: none), e.g. from stability data or time out of refrigeration:
    # product ready (end of fill, or of freeze drying) -> inspection start; inspection end -> packaging start
    "max_fill_to_inspect_h": 0,
    "max_inspect_to_pack_h": 0,
    "hold_margin_pct": 15,  # plan this share of each hold time as a safety margin (whole hours, rounded up)
    "hold_margin_weight": 2000,  # cost per hour a plan runs into a safety margin (lateness costs 500)
    # changeover when the container (vial / syringe size) changes between consecutive batches
    "fill_changeover_h": 6,
    "inspection_changeover_h": 6,
    # media fills (APS): one after every maintenance of a filling line, production resumes after it
    "media_fill_h": 36,
    "media_fill_after_maintenance": True,
    "media_fill_max_interval_days": 190,  # EU GMP Annex 1: at least twice a year per line
    "campaign_size": 5,  # extended cleaning after every N batches on a line
    "pre_thaw_h": 72,  # thawing for the first batches may start before the month
    # "strict": a step may only start once its components are QC released;
    # "conditional": quarantined lots may be used, the batch release then waits for them
    "material_policy": "strict",
    "qa_release_days": 10,  # QC testing + QA review after packaging
    "tactical_efficiency": {
        "LINE": 0.85,
        "THAW": 0.90,
        "DISP": 0.90,
        "VESSEL": 0.85,
        "RECV": 0.85,
        "LYO": 0.90,
        "VI-VIAL": 0.85,
        "VI-SYRINGE": 0.85,
        "VI-LYO": 0.85,
        "ASSEMBLY": 0.85,
        "PACK-VIAL": 0.85,
        "PACK-SYRINGE": 0.85,
    },
    # capacity lost before a site shutdown in the tactical plan: work started this close to it
    # cannot finish (thaw -> fill, freeze-drying cycle, last fills)
    "shutdown_tail_h": {"THAW": 72, "LYO": 96, "LINE": 24},
    "material_cutoff_days": 7,  # lots released later than this before month end count for the next month
    "cost_backlog_per_batch": 1000,
    "cost_ss_shortfall_per_batch": 50,
    "cost_holding_per_batch_month": 2,
    # shop-floor scheduling window (process orders come from SAP, converted from planned orders)
    "horizon_days": 42,  # scheduling window from "now"; matches the SAP opening period
    "lookahead_days": 56,  # firmed planned orders this far beyond the window are shown as a look-ahead
    "tardiness_weight": 500,  # cost per hour an order finishes (packed) after its due date
    # shop floor feedback and dispatching
    "adherence_tolerance_h": 4,  # an operation that starts within this of the published plan is on schedule
    "history_days": 365,  # produced batches shown (Gantt look-back, production history)
    "shifts": [6, 14, 22],  # shift start hours (dispatch lists)
    # rolling planning
    "frozen_h": 336,  # published orders filling within this many hours of "now" stay fixed (14 days)
    "stability_weight": 30,  # cost per hour of moving a published order (beyond the frozen zone)
    "slushy_months": 2,  # months after the frozen one where plan changes cost extra
    "cost_plan_change_per_batch": 20,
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
    assembly_h: int = 0  # 0: no assembly step (only prefilled syringes are assembled)
    packaging_h: int = 0
    container: str = ""  # e.g. VIAL-2ML, SYR-1ML; a change of container needs a changeover
    fill_speed: float = 1.0  # fill-rate factor of the container (smaller vials fill faster)
    lyo_cycle_h: int = 0  # freeze-drying cycle of this material (depends on fill volume)
    inspection_pool_override: str = ""  # lyophilised vials: VI-LYO when such units (machine or manual booths) exist

    @property
    def line_type(self) -> str:
        return LINE_TYPE_OF_FORMAT[self.fmt]

    @property
    def is_lyo(self) -> bool:
        return self.fmt == "LYO"

    @property
    def inspection_pool(self) -> str:
        return self.inspection_pool_override or INSPECTION_POOL_OF_LINE_TYPE[self.line_type]

    @property
    def packaging_pool(self) -> str:
        return PACKAGING_POOL_OF_LINE_TYPE[self.line_type]


@dataclass(frozen=True)
class Container:
    container: str
    kind: str  # VIAL or SYRINGE
    volume_ml: float
    fill_speed_factor: float


@dataclass(frozen=True)
class Component:
    """A raw material or packaging material that goes into a batch (BOM item)."""
    component: str
    description: str
    kind: str  # DRUG_SUBSTANCE, EXCIPIENT, PRIMARY_PACKAGING, DEVICE, SECONDARY_PACKAGING
    uom: str


@dataclass(frozen=True)
class BomItem:
    material: str
    component: str
    qty: float  # per batch
    step: str  # process step that consumes it (BOM_STEPS)


@dataclass(frozen=True)
class Lot:
    """A component lot (SAP batch) with its QC release date (past = released, future = expected).

    status mirrors the SAP stock type / QM state: UNRESTRICTED (released), QUALITY (in quality
    inspection, release_date = expected usage decision), PLANNED (expected receipt + QC), BLOCKED
    (not usable). Empty: derived from the release date."""
    component: str
    lot: str
    qty: float
    release_date: datetime
    status: str = ""
    expiry: datetime | None = None  # SAP shelf life expiration date (MCHA-VFDAT)

    @property
    def usable(self) -> bool:
        return self.status != "BLOCKED"


@dataclass(frozen=True)
class ProcessOrder:
    """A process order from SAP (converted from a planned order). The scheduler decides only
    when and where it runs; quantity, material and due date belong to SAP."""
    order_no: str
    material: str
    qty: float
    due: datetime  # basic finish date: packed by then
    status: str = "CRTD"  # SAP system status: CRTD, REL, PCNF, CNF, TECO
    prod_version: str = ""
    planned_order: str = ""

    @property
    def open(self) -> bool:
        return self.status not in ("CNF", "TECO", "DLT")


@dataclass(frozen=True)
class Confirmation:
    """A confirmation of one operation of a process order (SAP AFRU): actual start, and actual
    end once the operation is finished (final confirmation)."""
    order_no: str
    operation: str  # 0010 ... 0080
    start: datetime
    end: datetime | None = None
    work_center: str = ""
    final: bool = False

    @property
    def step(self) -> str:
        return STEP_OF_OPERATION.get(self.operation, "")


@dataclass(frozen=True)
class PlannedOrder:
    """A firmed planned order (created by the supply planning system); look-ahead only."""
    planned_order: str
    material: str
    qty: float
    start: datetime
    due: datetime
    firmed: bool = True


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
    work_center: str = ""  # SAP work centre / resource

    def can_fill(self, m: Material) -> bool:
        return self.line_type == m.line_type and self.rates.get(m.fmt, 0) > 0

    def fill_h(self, m: Material) -> int:
        return math.ceil(self.setup_h + m.batch_units / (self.rates[m.fmt] * m.fill_speed))


@dataclass(frozen=True)
class Downtime:
    resource: str
    start: datetime
    end: datetime
    reason: str
    kind: str = "MAINTENANCE"
    derived: bool = False  # generated by a rule (media fill after maintenance), not in downtime.csv


def infer_kind(reason: str, resource: str) -> str:
    r = reason.lower()
    if "media" in r or "aps" in r.split():
        return "MEDIA_FILL"
    if "shutdown" in r or resource == SITE:
        return "SHUTDOWN"
    if "qualif" in r:
        return "REQUALIFICATION"
    return "MAINTENANCE"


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
    components: dict = field(default_factory=dict)  # component -> Component
    bom: dict = field(default_factory=dict)  # material -> [BomItem]
    lots: list = field(default_factory=list)  # [Lot]
    containers: dict = field(default_factory=dict)  # container -> Container
    prod_versions: dict = field(default_factory=dict)  # material -> {line_id: production version}
    unit_work_center: dict = field(default_factory=dict)  # unit_id -> SAP work centre
    process_orders: list = field(default_factory=list)  # [ProcessOrder]
    planned_orders: list = field(default_factory=list)  # [PlannedOrder]
    confirmations: list = field(default_factory=list)  # [Confirmation]
    order_operations: dict = field(default_factory=dict)  # order_no -> {operation: SAP work centre}
    equipment_matrix: dict = field(default_factory=dict)  # (material, pool) -> set of allowed units
    unit_name: dict = field(default_factory=dict)  # unit_id -> readable name (optional)

    def label(self, resource: str) -> str:
        """Readable name of a line or unit, falling back to its id."""
        if resource in self.lines:
            return self.lines[resource].name or resource
        return self.unit_name.get(resource) or resource

    def material_of(self, order_no: str | None) -> str | None:
        if not hasattr(self, "_order_material"):
            self._order_material = {po.order_no: po.material for po in self.process_orders}
        return self._order_material.get(order_no)

    def units_for(self, pool: str, order_no: str | None, material: str | None = None) -> list:
        """Units an order may use.
        1. The SAP process order (copied from the master recipe) names a specific unit's work centre for
           the operation: only that unit (the order is the executable instruction).
        2. Otherwise the equipment matrix (material x allowed units, from the manufacturing instructions).
        3. Neither: the whole pool, the scheduler chooses."""
        units = self.units_in(pool)
        wc = self.order_operations.get(order_no, {}).get(OPERATION_OF_POOL.get(pool, ""), "") if order_no else ""
        named = [u for u in units if wc and self.unit_work_center.get(u) == wc]
        if named:
            return named
        allowed = self.equipment_matrix.get((material or self.material_of(order_no), pool))
        if allowed:
            return [u for u in units if u in allowed] or units
        return units

    def matrix_conflict(self, pool: str, order_no: str | None) -> str | None:
        """The SAP order names a unit the equipment matrix does not allow for the material."""
        units = self.units_for(pool, order_no)
        allowed = self.equipment_matrix.get((self.material_of(order_no), pool))
        if allowed and len(units) == 1 and units[0] not in allowed and len(self.units_in(pool)) > 1:
            return units[0]
        return None

    def unit_fixed_by_sap(self, pool: str, order_no: str | None) -> str | None:
        units = self.units_for(pool, order_no)
        return units[0] if len(units) == 1 and len(self.units_in(pool)) > 1 else None

    def can_fill(self, line: "Line", m: "Material") -> bool:
        """Technically possible and, if production versions are maintained, released for the line."""
        if not line.can_fill(m):
            return False
        if not self.prod_versions or m.material not in self.prod_versions:
            return True  # no production versions maintained: every technically suitable line
        return line.line_id in self.prod_versions[m.material]

    def work_center(self, resource: str) -> str:
        if resource in self.lines:
            return self.lines[resource].work_center or resource
        return self.unit_work_center.get(resource) or resource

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

    def downtime_events(self, resource: str, start: datetime, end: datetime) -> list:
        """Unmerged downtime of a resource (incl. site-wide), clipped: [Downtime]."""
        return sorted((d for d in self.downtime
                       if d.resource in (resource, SITE) and d.end > start and d.start < end),
                      key=lambda d: d.start)

    def media_fills(self, line_id: str) -> list:
        return sorted((d for d in self.downtime if d.resource == line_id and d.kind == "MEDIA_FILL"),
                      key=lambda d: d.start)

    def media_fill_warnings(self) -> list:
        """Lines whose media fills (APS) are further apart than the allowed interval."""
        out = []
        limit = timedelta(days=self.params.get("media_fill_max_interval_days", 190))
        months = self.months()
        if not months:
            return out
        h0, h1 = month_start(months[0]), month_end(months[-1])
        for lid in self.lines:
            mfs = [d for d in self.media_fills(lid) if d.end > h0 and d.start < h1]
            if not mfs:
                out.append(f"{lid}: no media fill (APS) planned in the horizon")
                continue
            for a, b in zip(mfs, mfs[1:]):
                if b.start - a.end > limit:
                    out.append(f"{lid}: {(b.start - a.end).days} days between media fills "
                               f"({a.end:%Y-%m-%d} → {b.start:%Y-%m-%d}), limit {limit.days}")
            if h1 - mfs[-1].end > limit:
                out.append(f"{lid}: no media fill after {mfs[-1].end:%Y-%m-%d} until the end of the horizon")
        return out

    def available_hours(self, resource: str, start: datetime, end: datetime) -> float:
        lost = sum(hours(s, e) for s, e in self.downtime_windows(resource, start, end))
        return hours(start, end) - lost

    def pool_available_hours(self, pool: str, start: datetime, end: datetime) -> float:
        return sum(self.available_hours(u, start, end) for u in self.units_in(pool))


def parse_day(v: str) -> datetime:
    """A date (end of a due day = 24:00 is represented by the next midnight) or datetime."""
    v = (v or "").strip()
    d = datetime.fromisoformat(v)
    return d + timedelta(days=1) if len(v) == 10 else d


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
    containers = {}
    if (d / "containers.csv").exists():
        containers = {r["container"]: Container(r["container"], r["kind"], float(r["volume_ml"]),
                                                float(r["fill_speed_factor"]))
                      for r in _rows(d / "containers.csv")}
    materials = {}
    for r in _rows(d / "materials.csv"):
        cont = r.get("container") or ""
        lyo = int(r.get("lyo_cycle_h") or 0)
        if r["format"] == "LYO" and not lyo and r["product_id"] in products:
            lyo = products[r["product_id"]].lyo_cycle_h
        materials[r["material"]] = Material(
            r["material"], r["product_id"], r["format"], int(r["batch_units"]),
            int(r["inspection_h"]), r["description"],
            int(r.get("assembly_h") or 0), int(r.get("packaging_h") or 0),
            cont, containers[cont].fill_speed_factor if cont in containers else 1.0, lyo,
        )
    lines = {}
    for r in _rows(d / "lines.csv"):
        rates = {f: float(r[f"rate_{f}"]) for f in FORMATS if r.get(f"rate_{f}")}
        lines[r["line_id"]] = Line(
            r["line_id"], r["name"], r["line_type"], int(r["setup_h"]), int(r["clean_h"]),
            int(r["ext_clean_h"]), float(r["preference_cost"]), rates, r.get("work_center") or "",
        )
    unit_rows = _rows(d / "units.csv")
    units = {r["unit_id"]: r["pool"] for r in unit_rows}
    unit_wc = {r["unit_id"]: r.get("work_center") or "" for r in unit_rows}
    demand = {(r["material"], r["month"]): float(r["demand_units"]) for r in _rows(d / "demand.csv")}
    inventory = {
        r["material"]: (float(r["on_hand_units"]), float(r["safety_stock_units"]))
        for r in _rows(d / "inventory.csv")
    }
    downtime = [
        Downtime(r["resource"], datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"]), r["reason"],
                 (r.get("kind") or infer_kind(r["reason"], r["resource"])).upper())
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
    params.pop("max_compound_to_fill_end_h", None)  # replaced by the two holds around filtration
    components, bom, lots = {}, {}, []
    if (d / "components.csv").exists():
        components = {r["component"]: Component(r["component"], r["description"], r["kind"], r["uom"])
                      for r in _rows(d / "components.csv")}
    if (d / "bom.csv").exists():
        for r in _rows(d / "bom.csv"):
            bom.setdefault(r["material"], []).append(BomItem(r["material"], r["component"], float(r["qty"]), r["step"]))
    if (d / "lots.csv").exists():
        lots = [Lot(r["component"], r["lot"], float(r["qty"]), datetime.fromisoformat(r["release_date"]),
                    (r.get("status") or "").upper(),
                    datetime.fromisoformat(r["expiry_date"]) if (r.get("expiry_date") or "").strip() else None)
                for r in _rows(d / "lots.csv")]
    prod_versions = {}
    if (d / "production_versions.csv").exists():
        for r in _rows(d / "production_versions.csv"):
            prod_versions.setdefault(r["material"], {})[r["line_id"]] = r["prod_version"]
    pos, plos = [], []
    if (d / "process_orders.csv").exists():
        pos = [ProcessOrder(r["order_no"], r["material"], float(r.get("qty") or 0), parse_day(r["due_date"]),
                            (r.get("status") or "CRTD").upper(), r.get("prod_version") or "", r.get("planned_order") or "")
               for r in _rows(d / "process_orders.csv")]
    if (d / "planned_orders.csv").exists():
        plos = [PlannedOrder(r["planned_order"], r["material"], float(r.get("qty") or 0), datetime.fromisoformat(r["start_date"].strip()),
                             parse_day(r["due_date"]), (r.get("firmed") or "").strip().upper() in ("X", "1", "TRUE", "YES"))
                for r in _rows(d / "planned_orders.csv")]
    confs = []
    if (d / "confirmations.csv").exists():
        for r in _rows(d / "confirmations.csv"):
            if not (r.get("actual_start") or "").strip():
                continue
            end = (r.get("actual_end") or "").strip()
            confs.append(Confirmation(r["order_no"], r["operation"].zfill(4), datetime.fromisoformat(r["actual_start"].strip()),
                                      datetime.fromisoformat(end) if end else None, r.get("work_center") or "",
                                      (r.get("final") or "").strip().upper() in ("X", "1", "TRUE", "YES") or bool(end)))
    ops = {}
    if (d / "order_operations.csv").exists():
        for r in _rows(d / "order_operations.csv"):
            if (r.get("work_center") or "").strip():
                ops.setdefault(r["order_no"].strip(), {})[r["operation"].strip().zfill(4)] = r["work_center"].strip()
    if "VI-LYO" in units.values():  # a separate inspection (machine or manual booths) for lyophilised vials
        import dataclasses
        materials = {k: dataclasses.replace(m, inspection_pool_override="VI-LYO") if m.fmt == "LYO" else m
                     for k, m in materials.items()}
    matrix = {}
    if (d / "equipment_matrix.csv").exists():
        for r in _rows(d / "equipment_matrix.csv"):
            if r.get("unit", "").strip() in units:
                matrix.setdefault((r["material"].strip(), units[r["unit"].strip()]), set()).add(r["unit"].strip())
    ds = Dataset(products, materials, lines, units, demand, inventory, downtime, params, components, bom, lots,
                 containers, prod_versions, unit_wc, pos, plos, confs, ops, matrix)
    ds.unit_name = {r["unit_id"]: (r.get("name") or "").strip() for r in unit_rows if (r.get("name") or "").strip()}
    if params.get("media_fill_after_maintenance"):
        _add_media_fills(ds)
    return ds


def _add_media_fills(ds: Dataset) -> None:
    """A media fill (APS) right after every maintenance of a filling line; it moves past
    any downtime that follows (e.g. a site shutdown), and production resumes after it."""
    dur = timedelta(hours=ds.params.get("media_fill_h", 36))
    for d in list(ds.downtime):
        if d.resource not in ds.lines or d.kind != "MAINTENANCE":
            continue
        start = d.end
        moved = True
        while moved:
            moved = False
            for o in ds.downtime:
                if o.resource in (d.resource, SITE) and o.start < start + dur and o.end > start and o.end > start:
                    if o is not d and not (o.kind == "MEDIA_FILL" and o.derived):
                        start, moved = o.end, True
        ds.downtime.append(Downtime(d.resource, start, start + dur, f"Media fill (APS) after {d.reason.lower()}",
                                    "MEDIA_FILL", derived=True))

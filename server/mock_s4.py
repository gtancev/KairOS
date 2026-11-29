"""A small in-process stand-in for S/4HANA OData V2 services (demo and tests).

Seeded from the synthetic dataset (same generator and plant as the tool) with a few
deliberate differences, so a fetch shows real changes in the preview. Driven by the same
s4_config.json as the connector: entity sets, field names and code values.
Supports $filter (eq/ne joined by 'and'), $top/$skip, the CSRF token handshake, and
records the process orders it receives.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pharmasched.data import load_dataset, month_start
from pharmasched.synthetic import generate

from .s4 import load_config


def _odate(d: datetime) -> str:
    return f"/Date({int(d.replace(tzinfo=timezone.utc).timestamp() * 1000)})/"


def _match(row: dict, flt: str) -> bool:
    for cond in [c.strip() for c in re.split(r"\s+and\s+", flt or "") if c.strip()]:
        m = re.fullmatch(r"(\w+)\s+(eq|ne)\s+(?:'(.*)'|(true|false))", cond)
        if not m:
            continue
        f, op, v, b = m.groups()
        val = str(row.get(f, "")) if b is None else str(row.get(f, "")).lower()
        if (val == (v if b is None else b)) != (op == "eq"):
            return False
    return True


class MockS4:
    def __init__(self):
        self.token = secrets.token_hex(12)
        self.records: dict | None = None
        self.received: list = []
        self.lock = threading.Lock()

    def reset(self) -> None:
        with self.lock:
            self.records, self.received = None, []

    def _seed(self) -> None:
        cfg = load_config()
        root = Path(os.environ.get("APP_DATA", "var")) / "mock_s4"
        if not (root / "materials.csv").exists():
            generate(root)
        ds = load_dataset(root)
        plant = ds.params.get("plant", "1000")
        t = cfg["tables"]
        code = {v: k for k, v in t["lots"].get("values", {}).get("status", {}).items()}
        stock = []
        firsts = {}
        for lot in ds.lots:
            if lot.status in code:
                stock.append({"Material": lot.component, "Batch": lot.lot, "Plant": plant, "InventoryStockType": code[lot.status],
                              "MatlWrhsStkQtyInMatlBaseUnit": f"{lot.qty:.3f}"})
                firsts.setdefault(lot.status, len(stock) - 1)
        # differences against the tool's data: consumption, a usage decision, a new delivery, a used-up lot
        if "UNRESTRICTED" in firsts:
            r = stock[firsts["UNRESTRICTED"]]
            r["MatlWrhsStkQtyInMatlBaseUnit"] = f"{float(r['MatlWrhsStkQtyInMatlBaseUnit']) * 0.9:.3f}"
        if "QUALITY" in firsts:
            stock[firsts["QUALITY"]]["InventoryStockType"] = code["UNRESTRICTED"]
        stock.append({"Material": "VIAL-2R", "Batch": "S4B0000001", "Plant": plant, "InventoryStockType": code["UNRESTRICTED"],
                      "MatlWrhsStkQtyInMatlBaseUnit": "50000.000"})
        keep = {firsts.get("UNRESTRICTED"), firsts.get("QUALITY"), len(stock) - 1}  # the lots changed above stay
        unres = [i for i, r in enumerate(stock) if r["InventoryStockType"] == code["UNRESTRICTED"] and i not in keep]
        if unres:
            stock.pop(unres[-1])  # a lot that was used up completely
        # finished goods: two batches per material (aggregated by the connector)
        for m, (on_hand, _ss) in ds.inventory.items():
            for i, share in enumerate((0.6, 0.45)):
                stock.append({"Material": m, "Batch": f"FG{i + 1}{m[-4:]}", "Plant": plant, "InventoryStockType": "01",
                              "MatlWrhsStkQtyInMatlBaseUnit": f"{on_hand * share:.0f}"})
        pv = [{"Material": m, "ProductionVersion": v, "Plant": plant, "ProductionLine": ds.lines[l].work_center,
               "ValidityStartDate": _odate(month_start(ds.months()[0])), "ValidityEndDate": _odate(datetime(9999, 12, 31))}
              for m, lv in ds.prod_versions.items() for l, v in lv.items()]
        bom = [{"Material": b.material, "BillOfMaterialComponent": b.component, "Plant": plant,
                "BillOfMaterialItemQuantity": f"{b.qty * (1.01 if i == 0 else 1):.3f}"}
               for i, b in enumerate(it for items in ds.bom.values() for it in items)]
        months = ds.months()
        bump = (sorted(ds.materials)[0], months[1])  # sales raised next month's demand of one material by 5 %
        pir = [{"Product": m, "Plant": plant, "WorkingDayDate": _odate(month_start(mon)),
                "PlannedQuantity": f"{q * (1.05 if (m, mon) == bump else 1):.0f}"}
               for (m, mon), q in sorted(ds.demand.items())]
        # process orders (converted) and firmed planned orders; one order was released meanwhile
        flags = {"REL": "OrderIsReleased", "PCNF": "OrderIsPartiallyConfirmed", "CNF": "OrderIsConfirmed",
                 "TECO": "OrderIsTechnicallyCompleted"}
        porders = []
        for i, o in enumerate(ds.process_orders):
            status = "REL" if (i == len(ds.process_orders) - 1 or o.status == "REL") else o.status
            rec = {"ManufacturingOrder": o.order_no, "Material": o.material, "ProductionPlant": plant,
                   "TotalQuantity": f"{o.qty:.3f}", "ProductionUnit": "ST", "ProductionVersion": o.prod_version,
                   "MfgOrderPlannedEndDate": _odate(o.due - timedelta(days=1)), "PlannedOrder": o.planned_order,
                   "OrderIsCreated": True}
            for st, f in flags.items():
                rec[f] = st == status
            porders.append(rec)
        plorders = [{"PlannedOrder": o.planned_order, "Material": o.material, "ProductionPlant": plant,
                     "TotalQuantity": f"{o.qty:.3f}", "BaseUnit": "ST", "PlndOrderPlannedStartDate": _odate(o.start),
                     "PlndOrderPlannedEndDate": _odate(o.due - timedelta(days=1)), "PlannedOrderIsFirm": o.firmed}
                    for o in ds.planned_orders]
        po = cfg["process_orders"]
        self.records = {
            (t["lots"]["service"], t["lots"]["entity"]): stock,
            (t["production_versions"]["service"], t["production_versions"]["entity"]): pv,
            (t["bom"]["service"], t["bom"]["entity"]): bom,
            (t["demand"]["service"], t["demand"]["entity"]): pir,
            (po["service"], po["entity"]): porders,
            (t["planned_orders"]["service"], t["planned_orders"]["entity"]): plorders,
            (t["confirmations"]["service"], t["confirmations"]["entity"]): [],  # nothing produced yet
            (t["order_operations"]["service"], t["order_operations"]["entity"]):
                [{"ManufacturingOrder": no, "ManufacturingOrderOperation": op, "WorkCenter": wc, "Plant": plant}
                 for no, ops in ds.order_operations.items() for op, wc in sorted(ops.items())],
        }
        self.cfg = cfg

    def handle(self, method: str, url: str, headers: dict, body: bytes | None):
        with self.lock:
            if self.records is None:
                self._seed()
        u = urlparse(url)
        rest = u.path.split(self.cfg["odata_root"], 1)[-1].lstrip("/")
        service, _, entity = rest.partition("/")
        q = parse_qs(u.query)
        h = {k.lower(): v for k, v in headers.items()}
        if method == "GET":
            out = {"x-csrf-token": self.token} if h.get("x-csrf-token", "").lower() == "fetch" else {}
            if entity == "":
                return 200, out, b'{"d":{"EntitySets":[]}}'
            rows = self.records.get((service, entity))
            if rows is None:
                return 404, {}, b'{"error":{"message":{"value":"Resource not found"}}}'
            rows = [r for r in rows if _match(r, q.get("$filter", [""])[0])]
            rows = [{k: v for k, v in r.items()} for r in rows]
            skip, top = int(q.get("$skip", ["0"])[0]), int(q.get("$top", ["1000000"])[0])
            return 200, out, json.dumps({"d": {"results": rows[skip:skip + top]}}).encode()
        if h.get("x-csrf-token") != self.token:
            return 403, {"x-csrf-token": "Required"}, b"CSRF token validation failed"
        data = json.loads(body or b"{}")
        with self.lock:
            self.received.append({"_method": method, "_path": entity, **data})
        if method == "POST":
            return 201, {}, json.dumps({"d": data}).encode()
        return 204, {}, b""


MOCK = MockS4()

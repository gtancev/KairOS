"""Scenario storage on the filesystem plus a small SQLite job table.

    <root>/scenarios/<id>/scenario.json   metadata
    <root>/scenarios/<id>/data/*.csv       master data (same format as the CLI uses)
    <root>/scenarios/<id>/results/*.json   solver results
    <root>/jobs.db                         background solve jobs
"""
from __future__ import annotations

import csv
import io
import json
import shutil
import sqlite3
import tempfile
import time
import uuid
from pathlib import Path

from pharmasched.data import load_dataset
from pharmasched.synthetic import generate

TABLES = {
    "products": "products.csv",
    "materials": "materials.csv",
    "lines": "lines.csv",
    "units": "units.csv",
    "demand": "demand.csv",
    "inventory": "inventory.csv",
    "downtime": "downtime.csv",
    "containers": "containers.csv",
    "components": "components.csv",
    "bom": "bom.csv",
    "lots": "lots.csv",
    "production_versions": "production_versions.csv",
}
SOURCES = ("local", "sap", "override")  # maintained here / from SAP (read-only) / SAP data changed locally

FIRST_ORDER_NO = 1000001


class StoreError(ValueError):
    pass


class OwnershipError(StoreError):
    """The table is maintained in SAP: change it by import, not in the screens."""


def check_dataset(data_dir: Path) -> None:
    """Raise StoreError with a readable message if the master data is inconsistent."""
    try:
        ds = load_dataset(data_dir)
    except Exception as e:  # parse errors, missing columns
        raise StoreError(f"Cannot read data: {type(e).__name__}: {e}") from e
    probs = []
    for m in ds.materials.values():
        if m.product_id not in ds.products:
            probs.append(f"material {m.material}: unknown product {m.product_id}")
        if m.fmt not in ("VIAL", "LYO", "PFS"):
            probs.append(f"material {m.material}: format must be VIAL, LYO or PFS")
        elif not any(ds.can_fill(l, m) for l in ds.lines.values()):
            probs.append(f"material {m.material}: no line can fill it (format or production version)")
    for (mat, _month) in ds.demand:
        if mat not in ds.materials:
            probs.append(f"demand: unknown material {mat}")
            break
    for l in ds.lines.values():
        if l.line_type not in ("VIAL", "SYRINGE"):
            probs.append(f"line {l.line_id}: line_type must be VIAL or SYRINGE")
    for pool in ("THAW", "DISP", "VESSEL", "LYO", "VI-VIAL", "VI-SYRINGE"):
        if not ds.units_in(pool):
            probs.append(f"units: no unit in pool {pool}")
    for m in ds.materials.values():
        if ds.containers and m.container not in ds.containers:
            probs.append(f"material {m.material}: unknown container {m.container or '(empty)'}")
        elif m.container in ds.containers and ds.containers[m.container].kind != m.line_type:
            probs.append(f"material {m.material}: container {m.container} is not a {m.line_type.lower()}")
        if m.fmt == "LYO" and m.lyo_cycle_h <= 0:
            probs.append(f"material {m.material}: lyophilised material needs a lyo_cycle_h")
    for mat, items in ds.bom.items():
        if mat not in ds.materials:
            probs.append(f"bom: unknown material {mat}")
        for it in items:
            if it.component not in ds.components:
                probs.append(f"bom {mat}: unknown component {it.component}")
            if it.step not in ("THAW", "DISPENSING", "FILLING", "ASSEMBLY", "PACKAGING"):
                probs.append(f"bom {mat}: step must be THAW, DISPENSING, FILLING, ASSEMBLY or PACKAGING")
    for lot in ds.lots:
        if lot.component not in ds.components:
            probs.append(f"lots: unknown component {lot.component}")
            break
    bad = sorted({l.status for l in ds.lots if l.status not in ("", "UNRESTRICTED", "QUALITY", "PLANNED", "BLOCKED")})
    if bad:
        probs.append(f"lots: unknown status {', '.join(bad)} (UNRESTRICTED, QUALITY, PLANNED, BLOCKED)")
    for mat, pv in ds.prod_versions.items():
        if mat not in ds.materials:
            probs.append(f"production versions: unknown material {mat}")
            break
        for lid in pv:
            if lid not in ds.lines:
                probs.append(f"production versions: unknown line {lid} for {mat}")
            elif not ds.lines[lid].can_fill(ds.materials[mat]):
                probs.append(f"production versions: line {lid} cannot fill {mat} ({ds.materials[mat].fmt})")
    if ds.params.get("material_policy") not in ("strict", "conditional"):
        probs.append("params: material_policy must be strict or conditional")
    known = set(ds.units) | set(ds.lines) | {"SITE"}
    for d in ds.downtime:
        if d.resource not in known:
            probs.append(f"downtime: unknown resource {d.resource}")
        if d.end <= d.start:
            probs.append(f"downtime {d.resource}: end must be after start")
    if probs:
        raise StoreError("; ".join(probs[:8]))


class Store:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        (self.root / "scenarios").mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "jobs.db"
        with self._db() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS jobs(
                    id TEXT PRIMARY KEY, scenario TEXT, kind TEXT, params TEXT, status TEXT,
                    created REAL, started REAL, finished REAL, error TEXT)"""
            )

    # ------------------------------------------------------------------ db
    def _db(self):
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ------------------------------------------------------------------ scenarios
    def _dir(self, sid: str) -> Path:
        d = self.root / "scenarios" / sid
        if not sid.isalnum() or not d.is_dir():
            raise KeyError(sid)
        return d

    def data_dir(self, sid: str) -> Path:
        return self._dir(sid) / "data"

    def _meta_path(self, sid: str) -> Path:
        return self._dir(sid) / "scenario.json"

    def get(self, sid: str) -> dict:
        meta = json.loads(self._meta_path(sid).read_text())
        res = self._dir(sid) / "results"
        meta["results"] = {
            "tactical": (res / "tactical.json").exists(),
            "operational": sorted(p.stem.split("_", 1)[1] for p in res.glob("operational_*.json")),
            "published": sorted(p.stem.split("_", 1)[1] for p in res.glob("published_*.json")),
        }
        meta["first_month"] = self._first_month(sid)
        if not meta.get("now") and meta["first_month"]:
            meta["now"] = f"{meta['first_month']}-01T00:00"
        return meta

    def _first_month(self, sid: str) -> str | None:
        f = self.data_dir(sid) / "demand.csv"
        if not f.exists():
            return None
        with open(f, newline="") as fh:
            return min((r["month"] for r in csv.DictReader(fh)), default=None)

    def set_now(self, sid: str, now: str) -> dict:
        meta = self.get(sid)
        meta["now"] = now
        self._save_meta(sid, meta)
        return self.get(sid)

    # ------------------------------------------------------------------ incidents (disruptions)
    def incidents(self, sid: str) -> list:
        return self.read_result(sid, "incidents") or []

    def _save_incidents(self, sid: str, items: list) -> list:
        self.write_result(sid, "incidents", items)
        return items

    def add_incident(self, sid: str, inc: dict) -> list:
        items = self.incidents(sid)
        items.append({"id": uuid.uuid4().hex[:8], "created": time.time(), **inc})
        return self._save_incidents(sid, items)

    def update_incident(self, sid: str, iid: str, changes: dict) -> list:
        items = self.incidents(sid)
        for it in items:
            if it["id"] == iid:
                it.update({k: v for k, v in changes.items() if k in ("start", "end", "reason", "resource")})
                return self._save_incidents(sid, items)
        raise KeyError(iid)

    def delete_incident(self, sid: str, iid: str) -> list:
        items = [it for it in self.incidents(sid) if it["id"] != iid]
        return self._save_incidents(sid, items)

    # ------------------------------------------------------------------ interface: ownership, imports, outbox
    def sources(self, sid: str) -> dict:
        meta = self.get(sid)
        return {t: meta.get("sources", {}).get(t, "local") for t in list(TABLES) + ["params"]}

    def set_sources(self, sid: str, changes: dict) -> dict:
        meta = self.get(sid)
        src = meta.setdefault("sources", {})
        for t, v in changes.items():
            if t not in TABLES and t != "params":
                raise StoreError(f"unknown table {t}")
            if v not in SOURCES:
                raise StoreError(f"source must be one of {', '.join(SOURCES)}")
            src[t] = v
        self._save_meta(sid, meta)
        return self.sources(sid)

    def save_preview(self, sid: str, preview: dict) -> str:
        pid = uuid.uuid4().hex[:10]
        d = self._dir(sid) / "results" / "previews"
        d.mkdir(exist_ok=True)
        (d / f"{pid}.json").write_text(json.dumps(preview))
        return pid

    def load_preview(self, sid: str, pid: str) -> dict:
        if not pid.isalnum():
            raise KeyError(pid)
        f = self._dir(sid) / "results" / "previews" / f"{pid}.json"
        if not f.exists():
            raise KeyError(pid)
        return json.loads(f.read_text())

    def drop_preview(self, sid: str, pid: str) -> None:
        f = self._dir(sid) / "results" / "previews" / f"{pid}.json"
        if pid.isalnum() and f.exists():
            f.unlink()

    def profiles(self) -> list:
        f = self.root / "import_profiles.json"
        return json.loads(f.read_text()) if f.exists() else []

    def save_profile(self, profile: dict) -> list:
        items = [p for p in self.profiles() if not (p["name"] == profile["name"] and p["table"] == profile["table"])]
        items.append({**profile, "saved": time.time()})
        (self.root / "import_profiles.json").write_text(json.dumps(items, indent=2))
        return items

    def import_log(self, sid: str) -> list:
        return self.read_result(sid, "import_log") or []

    def log_import(self, sid: str, entry: dict) -> None:
        log = self.import_log(sid)
        log.insert(0, {"at": time.time(), **entry})
        self.write_result(sid, "import_log", log[:200])

    def outbox(self, sid: str) -> list:
        return self.read_result(sid, "outbox") or []

    def save_outbox(self, sid: str, entries: list) -> None:
        self.write_result(sid, "outbox", entries)

    def outbox_state(self, sid: str) -> dict:
        return self.read_result(sid, "outbox_state") or {}

    def save_outbox_state(self, sid: str, state: dict) -> None:
        self.write_result(sid, "outbox_state", state)

    def publish(self, sid: str, month: str) -> dict:
        res = self.read_result(sid, f"operational_{month}")
        if res is None:
            raise KeyError(month)
        res["published_at"] = time.time()
        self.write_result(sid, f"published_{month}", res)
        return {"month": month, "published_at": res["published_at"]}

    def _save_meta(self, sid: str, meta: dict) -> None:
        meta = {k: v for k, v in meta.items() if k != "results"}
        self._meta_path(sid).write_text(json.dumps(meta, indent=2))

    def list(self) -> list:
        out = []
        for d in (self.root / "scenarios").iterdir():
            if (d / "scenario.json").exists():
                out.append(self.get(d.name))
        return sorted(out, key=lambda m: m["created"])

    def create(self, name: str, copy_from: str | None = None, start: str = "2026-12", months: int = 24) -> dict:
        sid = uuid.uuid4().hex[:10]
        d = self.root / "scenarios" / sid
        (d / "results").mkdir(parents=True)
        if copy_from:
            shutil.copytree(self.data_dir(copy_from), d / "data")
        else:
            generate(d / "data", start, months)
        now = time.time()
        meta = {"id": sid, "name": name.strip() or "Scenario", "created": now,
                "parent": copy_from, "data_version": now}
        (d / "scenario.json").write_text(json.dumps(meta, indent=2))
        return self.get(sid)

    def rename(self, sid: str, name: str) -> dict:
        meta = self.get(sid)
        meta["name"] = name.strip() or meta["name"]
        self._save_meta(sid, meta)
        return self.get(sid)

    def delete(self, sid: str) -> None:
        shutil.rmtree(self._dir(sid))
        with self._db() as c:
            c.execute("DELETE FROM jobs WHERE scenario=?", (sid,))

    # ------------------------------------------------------------------ data tables
    def read_table(self, sid: str, table: str):
        dd = self.data_dir(sid)
        if table == "params":
            return load_dataset(dd).params  # defaults merged with params.json
        if table not in TABLES:
            raise KeyError(table)
        if not (dd / TABLES[table]).exists():
            return {"columns": [], "rows": []}
        with open(dd / TABLES[table], newline="") as f:
            r = csv.DictReader(f)
            return {"columns": r.fieldnames, "rows": list(r)}

    def write_table(self, sid: str, table: str, payload, via: str = "ui", dry_run: bool = False) -> dict | None:
        """Validate on a copy, then replace. Returns updated scenario metadata.
        via="ui" is refused for tables maintained in SAP (import them instead)."""
        if via == "ui" and self.sources(sid).get(table) == "sap":
            raise OwnershipError(f"{table} is maintained in SAP: import an extract on the Interfaces tab, "
                                 f"or switch the table to 'local override' for a what-if")
        dd = self.data_dir(sid)
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp) / "data"
            shutil.copytree(dd, trial)
            if table == "params":
                if not isinstance(payload, dict):
                    raise StoreError("params must be an object")
                (trial / "params.json").write_text(json.dumps(payload, indent=2) + "\n")
            elif table in TABLES:
                cols, rows = payload.get("columns"), payload.get("rows")
                if not cols or rows is None:
                    raise StoreError("payload needs columns and rows")
                buf = io.StringIO()
                w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
                w.writeheader()
                for row in rows:
                    w.writerow({c: ("" if row.get(c) is None else row.get(c)) for c in cols})
                (trial / TABLES[table]).write_text(buf.getvalue())
            else:
                raise KeyError(table)
            check_dataset(trial)
            if dry_run:
                return None
            name = "params.json" if table == "params" else TABLES[table]
            shutil.copy(trial / name, dd / name)
        meta = self.get(sid)
        meta["data_version"] = time.time()
        self._save_meta(sid, meta)
        return self.get(sid)

    # ------------------------------------------------------------------ results
    def result_path(self, sid: str, name: str) -> Path:
        return self._dir(sid) / "results" / f"{name}.json"

    def read_result(self, sid: str, name: str) -> dict | None:
        p = self.result_path(sid, name)
        return json.loads(p.read_text()) if p.exists() else None

    def write_result(self, sid: str, name: str, obj: dict) -> None:
        p = self.result_path(sid, name)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj))
        tmp.replace(p)

    # ------------------------------------------------------------------ process orders
    def read_orders(self, sid: str, month: str) -> dict | None:
        return self.read_result(sid, f"orders_{month}")

    def write_orders(self, sid: str, month: str, doc: dict) -> None:
        self.write_result(sid, f"orders_{month}", doc)

    def create_orders(self, sid: str, month: str, plan: list, descriptions: dict) -> dict:
        """One process order per planned batch of the month (ERP: convert planned orders)."""
        meta = self.get(sid)
        nxt = int(meta.get("next_order_no", FIRST_ORDER_NO))
        orders = []
        for r in sorted((r for r in plan if r["month"] == month), key=lambda r: (r["material"], r["line_id"])):
            for _ in range(int(r["batches"])):
                orders.append({"order_no": str(nxt), "material": r["material"],
                               "description": descriptions.get(r["material"], ""), "planned_line": r["line_id"],
                               "pin_line": None, "pin_fill_start": None, "not_before": None})
                nxt += 1
        meta["next_order_no"] = nxt
        self._save_meta(sid, meta)
        doc = {"month": month, "created": time.time(), "orders": orders, "changed": True}
        self.write_orders(sid, month, doc)
        return doc

    def update_order(self, sid: str, month: str, order_no: str, changes: dict) -> dict:
        doc = self.read_orders(sid, month)
        if doc is None:
            raise KeyError(month)
        for o in doc["orders"]:
            if o["order_no"] == order_no:
                for k in ("pin_line", "pin_fill_start", "not_before", "hold_until", "hold_reason", "unfrozen"):
                    if k in changes:
                        o[k] = changes[k]
                doc["changed"] = True
                doc["edited"] = time.time()
                self.write_orders(sid, month, doc)
                return doc
        raise KeyError(order_no)

    def reject_order(self, sid: str, month: str, order_no: str, reason: str) -> dict:
        """Batch rejected (or cannot be completed): cancel it and create a replacement order."""
        doc = self.read_orders(sid, month)
        if doc is None:
            raise KeyError(month)
        o = next((o for o in doc["orders"] if o["order_no"] == order_no), None)
        if o is None:
            raise KeyError(order_no)
        o["status"], o["reject_reason"] = "cancelled", reason
        meta = self.get(sid)
        nxt = int(meta.get("next_order_no", FIRST_ORDER_NO))
        doc["orders"].append({"order_no": str(nxt), "material": o["material"], "description": o.get("description", ""),
                              "planned_line": o.get("planned_line"), "pin_line": None, "pin_fill_start": None,
                              "not_before": None, "replaces": order_no})
        meta["next_order_no"] = nxt + 1
        self._save_meta(sid, meta)
        doc["changed"], doc["edited"] = True, time.time()
        self.write_orders(sid, month, doc)
        return doc

    # ------------------------------------------------------------------ jobs
    def add_job(self, sid: str, kind: str, params: dict) -> dict:
        jid = uuid.uuid4().hex[:12]
        with self._db() as c:
            c.execute("INSERT INTO jobs(id, scenario, kind, params, status, created) VALUES(?,?,?,?,?,?)",
                      (jid, sid, kind, json.dumps(params), "queued", time.time()))
        return self.job(jid)

    def set_job(self, jid: str, **fields) -> None:
        keys = ", ".join(f"{k}=?" for k in fields)
        with self._db() as c:
            c.execute(f"UPDATE jobs SET {keys} WHERE id=?", (*fields.values(), jid))

    def job(self, jid: str) -> dict:
        with self._db() as c:
            r = c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if r is None:
            raise KeyError(jid)
        d = dict(r)
        d["params"] = json.loads(d["params"])
        return d

    def jobs(self, sid: str | None = None, limit: int = 20) -> list:
        q, args = "SELECT id FROM jobs", ()
        if sid:
            q, args = q + " WHERE scenario=?", (sid,)
        with self._db() as c:
            ids = [r[0] for r in c.execute(q + " ORDER BY created DESC LIMIT ?", (*args, limit))]
        return [self.job(i) for i in ids]

    def fail_stale_jobs(self) -> None:
        with self._db() as c:
            c.execute("UPDATE jobs SET status='failed', error='server restarted', finished=? "
                      "WHERE status IN ('queued','running')", (time.time(),))

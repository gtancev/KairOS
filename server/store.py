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
}


class StoreError(ValueError):
    pass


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
        elif not any(l.can_fill(m) for l in ds.lines.values()):
            probs.append(f"material {m.material}: no line can fill {m.fmt}")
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
        }
        return meta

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
        with open(dd / TABLES[table], newline="") as f:
            r = csv.DictReader(f)
            return {"columns": r.fieldnames, "rows": list(r)}

    def write_table(self, sid: str, table: str, payload) -> dict:
        """Validate on a copy, then replace. Returns updated scenario metadata."""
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

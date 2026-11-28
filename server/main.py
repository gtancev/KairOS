"""FastAPI app: REST API for scenarios, data, solves and results, plus the built UI."""
from __future__ import annotations

import json
import multiprocessing as mp
import time
import os
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path as FsPath

from datetime import datetime

from fastapi import FastAPI, HTTPException, Path
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .jobs import run_job
from fastapi.responses import Response

from .connector import diff, outbox_csv, outbox_entries, read_upload, table_file, workbook
from .store import TABLES, OwnershipError, Store, StoreError

DATA_ROOT = os.environ.get("APP_DATA", "var")
STATIC_DIR = FsPath(os.environ.get("APP_STATIC", FsPath(__file__).resolve().parent.parent / "frontend" / "dist"))

store = Store(DATA_ROOT)
executor: ProcessPoolExecutor | None = None


def submit(sid: str, kind: str, params: dict) -> dict:
    job = store.add_job(sid, kind, params)
    executor.submit(run_job, DATA_ROOT, job["id"])
    return job


@asynccontextmanager
async def lifespan(app: FastAPI):
    global executor
    store.fail_stale_jobs()
    executor = ProcessPoolExecutor(max_workers=int(os.environ.get("SOLVER_WORKERS", "1")),
                                   mp_context=mp.get_context("spawn"))
    if not store.list():  # first start: a baseline scenario with a solved tactical plan
        s = store.create("Baseline (synthetic data)")
        submit(s["id"], "tactical", {"time_limit": 60})
    yield
    executor.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="Aseptic manufacturing scheduling", lifespan=lifespan)


def _scenario(sid: str) -> dict:
    try:
        return store.get(sid)
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "scenario not found")


# ---------------------------------------------------------------------- scenarios
class NewScenario(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    copy_from: str | None = None


class Rename(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@app.get("/api/scenarios")
def list_scenarios():
    return store.list()


@app.post("/api/scenarios")
def create_scenario(body: NewScenario):
    if body.copy_from:
        _scenario(body.copy_from)
    return store.create(body.name, body.copy_from)


@app.get("/api/scenarios/{sid}")
def get_scenario(sid: str):
    return _scenario(sid)


@app.patch("/api/scenarios/{sid}")
def rename_scenario(sid: str, body: Rename):
    _scenario(sid)
    return store.rename(sid, body.name)


@app.delete("/api/scenarios/{sid}")
def delete_scenario(sid: str):
    _scenario(sid)
    if any(j["status"] in ("queued", "running") for j in store.jobs(sid)):
        raise HTTPException(409, "a solve is still running for this scenario")
    store.delete(sid)
    return {"ok": True}


# ---------------------------------------------------------------------- data
@app.get("/api/scenarios/{sid}/data/{table}")
def read_table(sid: str, table: str):
    _scenario(sid)
    try:
        return store.read_table(sid, table)
    except KeyError:
        raise HTTPException(404, "unknown table")


@app.put("/api/scenarios/{sid}/data/{table}")
def write_table(sid: str, table: str, payload: dict):
    _scenario(sid)
    try:
        return store.write_table(sid, table, payload)
    except KeyError:
        raise HTTPException(404, "unknown table")
    except OwnershipError as e:
        raise HTTPException(409, str(e))
    except StoreError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------------- solves
class TacticalSolve(BaseModel):
    time_limit: int = Field(60, ge=5, le=1800)


class OperationalSolve(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    time_limit: int = Field(60, ge=5, le=1800)
    fix_lines: bool = False
    warm: bool = True  # start from the previous schedule of this month if there is one


@app.post("/api/scenarios/{sid}/solve/tactical")
def solve_tactical(sid: str, body: TacticalSolve):
    _scenario(sid)
    return submit(sid, "tactical", body.model_dump())


@app.post("/api/scenarios/{sid}/solve/operational")
def solve_operational(sid: str, body: OperationalSolve):
    _scenario(sid)
    return submit(sid, "operational", body.model_dump())


# ---------------------------------------------------------------------- process orders
MONTH = r"^\d{4}-\d{2}$"


class OrderChange(BaseModel):
    pin_line: str | None = None
    pin_fill_start: datetime | None = None
    not_before: datetime | None = None
    hold_until: datetime | None = None  # deviation / QA hold
    hold_reason: str | None = Field(None, max_length=200)
    unfrozen: bool | None = None  # release this order from the frozen zone


def _iso(v: datetime) -> str:
    return v.replace(tzinfo=None).isoformat(timespec="minutes")


@app.get("/api/scenarios/{sid}/orders/{month}")
def get_orders(sid: str, month: str = Path(pattern=MONTH)):
    _scenario(sid)
    doc = store.read_orders(sid, month)
    if doc is None:
        raise HTTPException(404, "no process orders for this month yet")
    return doc


@app.post("/api/scenarios/{sid}/orders/{month}/create")
def create_orders(sid: str, month: str = Path(pattern=MONTH), replace: bool = False):
    """Create process orders from the tactical plan (replace=true discards existing orders and pins)."""
    _scenario(sid)
    if store.read_orders(sid, month) is not None and not replace:
        raise HTTPException(409, "process orders exist; pass replace=true to recreate them")
    tac = store.read_result(sid, "tactical")
    if tac is None or not any(r["month"] == month for r in tac["plan"]):
        raise HTTPException(400, "the tactical plan has no batches in this month")
    from pharmasched.data import load_dataset
    ds = load_dataset(store.data_dir(sid))
    return store.create_orders(sid, month, tac["plan"], {m.material: m.description for m in ds.materials.values()})


@app.patch("/api/scenarios/{sid}/orders/{month}/{order_no}")
def change_order(sid: str, body: OrderChange, order_no: str, month: str = Path(pattern=MONTH)):
    """Planner decisions on one order. Send only the fields to change; null clears a field."""
    _scenario(sid)
    changes = {}
    for k in body.model_fields_set:
        v = getattr(body, k)
        changes[k] = _iso(v) if isinstance(v, datetime) else v
    try:
        return store.update_order(sid, month, order_no, changes)
    except KeyError:
        raise HTTPException(404, "order not found")


class Reject(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


@app.post("/api/scenarios/{sid}/orders/{month}/{order_no}/reject")
def reject_order(sid: str, body: Reject, order_no: str, month: str = Path(pattern=MONTH)):
    """Batch rejected or cannot be completed: cancel it and create a replacement order."""
    _scenario(sid)
    try:
        return store.reject_order(sid, month, order_no, body.reason)
    except KeyError:
        raise HTTPException(404, "order not found")


# ---------------------------------------------------------------------- rolling planning
class Settings(BaseModel):
    now: datetime


@app.patch("/api/scenarios/{sid}/settings")
def change_settings(sid: str, body: Settings):
    """Planning time: steps that started before it count as executed and stay fixed."""
    _scenario(sid)
    return store.set_now(sid, _iso(body.now))


class Incident(BaseModel):
    resource: str = Field(min_length=1, max_length=20)
    start: datetime
    end: datetime
    reason: str = Field(min_length=1, max_length=200)


class IncidentChange(BaseModel):
    start: datetime | None = None
    end: datetime | None = None
    reason: str | None = Field(None, max_length=200)


@app.get("/api/scenarios/{sid}/incidents")
def list_incidents(sid: str):
    _scenario(sid)
    return store.incidents(sid)


@app.post("/api/scenarios/{sid}/incidents")
def add_incident(sid: str, body: Incident):
    """Equipment down (breakdown, deviation on the equipment...) from start until the expected end."""
    _scenario(sid)
    if body.end <= body.start:
        raise HTTPException(400, "end must be after start")
    from pharmasched.data import load_dataset
    ds = load_dataset(store.data_dir(sid))
    if body.resource not in ds.lines and body.resource not in ds.units:
        raise HTTPException(400, f"unknown resource {body.resource}")
    return store.add_incident(sid, {"resource": body.resource, "start": _iso(body.start), "end": _iso(body.end),
                                    "reason": body.reason})


@app.patch("/api/scenarios/{sid}/incidents/{iid}")
def change_incident(sid: str, iid: str, body: IncidentChange):
    """E.g. a new estimate for the end, or resolved now (end = now)."""
    _scenario(sid)
    changes = {k: (_iso(getattr(body, k)) if isinstance(getattr(body, k), datetime) else getattr(body, k))
               for k in body.model_fields_set}
    try:
        return store.update_incident(sid, iid, changes)
    except KeyError:
        raise HTTPException(404, "incident not found")


@app.delete("/api/scenarios/{sid}/incidents/{iid}")
def delete_incident(sid: str, iid: str):
    _scenario(sid)
    return store.delete_incident(sid, iid)


@app.post("/api/scenarios/{sid}/publish/{month}")
def publish(sid: str, month: str = Path(pattern=MONTH)):
    """The current schedule becomes the version the shop floor works with (frozen zone, stability).
    New and changed process orders go to the outbox for SAP."""
    _scenario(sid)
    try:
        out = store.publish(sid, month)
    except KeyError:
        raise HTTPException(404, "no schedule for this month yet")
    from pharmasched.data import load_dataset
    ds = load_dataset(store.data_dir(sid))
    entries, state = store.outbox(sid), store.outbox_state(sid)
    added, updated = outbox_entries(ds, store.read_result(sid, f"published_{month}"), store.read_orders(sid, month),
                                    state, entries)
    store.save_outbox(sid, entries + added)
    store.save_outbox_state(sid, state)
    out["outbox"] = {"added": len(added), "updated": updated}
    return out


@app.get("/api/scenarios/{sid}/published/{month}")
def get_published(sid: str, month: str = Path(pattern=MONTH)):
    _scenario(sid)
    r = store.read_result(sid, f"published_{month}")
    if r is None:
        raise HTTPException(404, "nothing published for this month")
    return r


@app.post("/api/scenarios/{sid}/roll")
def roll(sid: str):
    """Close the first month (stock, lots, demand), add a new last month, and re-plan."""
    _scenario(sid)
    if any(j["status"] in ("queued", "running") for j in store.jobs(sid)):
        raise HTTPException(409, "a solve is still running for this scenario")
    from .rolling import roll_forward
    try:
        summary = roll_forward(store, sid)
    except (ValueError, StoreError) as e:
        raise HTTPException(400, str(e))
    summary["job"] = submit(sid, "tactical", {"time_limit": 60})
    return summary


@app.get("/api/jobs")
def list_jobs(scenario: str | None = None):
    return store.jobs(scenario)


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    try:
        return store.job(jid)
    except KeyError:
        raise HTTPException(404, "job not found")


# ---------------------------------------------------------------------- results
@app.get("/api/scenarios/{sid}/results/tactical")
def tactical_result(sid: str):
    _scenario(sid)
    r = store.read_result(sid, "tactical")
    if r is None:
        raise HTTPException(404, "no tactical plan yet")
    return r


@app.get("/api/scenarios/{sid}/results/operational/{month}")
def operational_result(sid: str, month: str):
    _scenario(sid)
    if not month.replace("-", "").isdigit():
        raise HTTPException(400, "bad month")
    r = store.read_result(sid, f"operational_{month}")
    if r is None or "unscheduled" not in r:  # missing, or written by an older version: reschedule
        raise HTTPException(404, "no schedule for this month yet")
    return r


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------------------------------------------------------------------- SAP interface (file connector)
def _file(content: bytes, name: str, media: str) -> Response:
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@app.get("/api/sap-mapping")
def sap_mapping():
    """Which S/4HANA object, table field and API each master-data column comes from."""
    from pharmasched.sapmap import TABLES as SAP
    return SAP


@app.get("/api/scenarios/{sid}/io/tables")
def io_tables(sid: str):
    _scenario(sid)
    from pharmasched.sapmap import TABLES as SAP
    src, log = store.sources(sid), store.import_log(sid)
    out = []
    for t in TABLES:
        data = store.read_table(sid, t)
        last = next((e for e in log if e["table"] == t), None)
        spec = SAP.get(t, {})
        out.append({"table": t, "title": spec.get("title", t), "source": src.get(t, "local"), "rows": len(data["rows"]),
                    "sap_object": spec.get("sap_object", ""), "api": spec.get("api", ""), "key": spec.get("key", []),
                    "last_import": last})
    return out


@app.put("/api/scenarios/{sid}/io/sources")
def io_sources(sid: str, body: dict):
    """{table: "local" | "sap" | "override"}"""
    _scenario(sid)
    try:
        return store.set_sources(sid, body)
    except StoreError as e:
        raise HTTPException(400, str(e))


@app.get("/api/scenarios/{sid}/io/file/{table}")
def io_file(sid: str, table: str, fmt: str = "xlsx"):
    """Current table as template (CSV or Excel with the SAP mapping)."""
    _scenario(sid)
    if table not in TABLES or fmt not in ("csv", "xlsx"):
        raise HTTPException(404, "unknown table or format")
    t = store.read_table(sid, table)
    data = table_file(t["columns"], t["rows"], fmt, table)
    return _file(data, f"{table}.{fmt}", XLSX if fmt == "xlsx" else "text/csv")


@app.get("/api/scenarios/{sid}/io/workbook")
def io_workbook(sid: str):
    """All master data in one Excel workbook, plus the SAP mapping sheet."""
    _scenario(sid)
    return _file(workbook({t: store.read_table(sid, t) for t in TABLES}), "master-data.xlsx", XLSX)


class Upload(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content_base64: str
    mode: str = Field("replace", pattern="^(replace|merge)$")


@app.post("/api/scenarios/{sid}/io/{table}/preview")
def io_preview(sid: str, table: str, body: Upload):
    """Read an upload (tool or SAP column names), compare with the current data, validate. Nothing is saved yet."""
    _scenario(sid)
    if table not in TABLES:
        raise HTTPException(404, "unknown table")
    from pharmasched.sapmap import TABLES as SAP, normalize
    try:
        raw = read_upload(body.filename, body.content_base64)
    except Exception as e:
        raise HTTPException(400, f"cannot read the file: {e}")
    cur = store.read_table(sid, table)
    columns = cur["columns"] or list(SAP.get(table, {}).get("columns", {}))
    rows, warnings = normalize(table, raw, columns)
    d = diff(table, cur["rows"], rows, body.mode)
    errors = []
    try:
        store.write_table(sid, table, {"columns": columns, "rows": d["rows"]}, via="import", dry_run=True)
    except StoreError as e:
        errors.append(str(e))
    if d["duplicates"]:
        warnings.append(f"{d['duplicates']} duplicate key(s) in the file: the last row wins")
    preview = {"table": table, "filename": body.filename, "mode": body.mode, "columns": columns, "rows": d["rows"],
               "summary": {"read": len(raw), "added": len(d["added"]), "changed": len(d["changed"]),
                           "removed": len(d["removed"]), "result_rows": len(d["rows"])},
               "warnings": warnings, "errors": errors}
    pid = store.save_preview(sid, preview)
    return {"id": pid, **{k: preview[k] for k in ("table", "filename", "mode", "summary", "warnings", "errors")},
            "key": d["key"], "added": d["added"][:20], "changed": d["changed"][:20], "removed": d["removed"][:20]}


@app.post("/api/scenarios/{sid}/io/previews/{pid}/apply")
def io_apply(sid: str, pid: str):
    _scenario(sid)
    try:
        p = store.load_preview(sid, pid)
    except KeyError:
        raise HTTPException(404, "preview not found (expired or already applied)")
    if p["errors"]:
        raise HTTPException(400, "the preview has errors: " + "; ".join(p["errors"]))
    try:
        meta = store.write_table(sid, p["table"], {"columns": p["columns"], "rows": p["rows"]}, via="import")
    except StoreError as e:
        raise HTTPException(400, str(e))
    store.log_import(sid, {"table": p["table"], "file": p["filename"], "mode": p["mode"], **p["summary"],
                           "source": store.sources(sid).get(p["table"], "local")})
    store.drop_preview(sid, pid)
    return meta


@app.get("/api/scenarios/{sid}/io/log")
def io_log(sid: str):
    _scenario(sid)
    return store.import_log(sid)


@app.get("/api/scenarios/{sid}/outbox")
def get_outbox(sid: str):
    _scenario(sid)
    return store.outbox(sid)


@app.get("/api/scenarios/{sid}/outbox/export")
def export_outbox(sid: str, fmt: str = "json", status: str = "open"):
    """Process orders for SAP (S/4HANA process order API shape) as JSON, or flat CSV (one row per operation)."""
    _scenario(sid)
    entries = [e for e in store.outbox(sid) if status == "all" or e["status"] == status]
    stamp = time.strftime("%Y%m%d-%H%M")
    if fmt == "csv":
        return _file(outbox_csv(entries), f"process-orders-{stamp}.csv", "text/csv")
    body = {"exported_at": stamp, "entries": [{"kind": e["kind"], **e["payload"]} for e in entries]}
    return _file(json.dumps(body, indent=2).encode(), f"process-orders-{stamp}.json", "application/json")


class MarkExported(BaseModel):
    ids: list[str]


@app.post("/api/scenarios/{sid}/outbox/mark-exported")
def mark_exported(sid: str, body: MarkExported):
    """After the file was entered in / uploaded to SAP."""
    _scenario(sid)
    entries = store.outbox(sid)
    now = time.time()
    for e in entries:
        if e["id"] in body.ids and e["status"] == "open":
            e["status"], e["exported_at"] = "exported", now
    store.save_outbox(sid, entries)
    return entries


# ---------------------------------------------------------------------- UI
if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "not found")
        f = (STATIC_DIR / path).resolve()
        if path and f.is_file() and STATIC_DIR.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(STATIC_DIR / "index.html")

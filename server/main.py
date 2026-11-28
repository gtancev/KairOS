"""FastAPI app: REST API for scenarios, data, solves and results, plus the built UI."""
from __future__ import annotations

import multiprocessing as mp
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
from .store import Store, StoreError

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
        changes[k] = v.replace(tzinfo=None).isoformat(timespec="minutes") if isinstance(v, datetime) else v
    try:
        return store.update_order(sid, month, order_no, changes)
    except KeyError:
        raise HTTPException(404, "order not found")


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


# ---------------------------------------------------------------------- UI
if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (STATIC_DIR / path).resolve()
        if path and f.is_file() and STATIC_DIR.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(STATIC_DIR / "index.html")

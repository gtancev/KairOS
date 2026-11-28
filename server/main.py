"""FastAPI app: REST API for scenarios, data, solves and results, plus the built UI."""
from __future__ import annotations

import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .jobs import run_job
from .store import Store, StoreError

DATA_ROOT = os.environ.get("APP_DATA", "var")
STATIC_DIR = Path(os.environ.get("APP_STATIC", Path(__file__).resolve().parent.parent / "frontend" / "dist"))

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


@app.post("/api/scenarios/{sid}/solve/tactical")
def solve_tactical(sid: str, body: TacticalSolve):
    _scenario(sid)
    return submit(sid, "tactical", body.model_dump())


@app.post("/api/scenarios/{sid}/solve/operational")
def solve_operational(sid: str, body: OperationalSolve):
    _scenario(sid)
    return submit(sid, "operational", body.model_dump())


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
    if r is None:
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

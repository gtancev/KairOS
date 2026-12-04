"""FastAPI app: REST API for scenarios, data, solves and results, plus the built UI."""
from __future__ import annotations

import asyncio
import json
import time
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path as FsPath

from datetime import datetime

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .jobs import run_job_isolated
from fastapi.responses import Response

from .auth import PERMISSIONS, Auth, action_name, required_permission, scenario_of, summarize_body
from .connector import diff, outbox_csv, outbox_entries, read_upload, table_file, workbook
from .store import TABLES, OwnershipError, Store, StoreError

DATA_ROOT = os.environ.get("APP_DATA", "var")
STATIC_DIR = FsPath(os.environ.get("APP_STATIC", FsPath(__file__).resolve().parent.parent / "frontend" / "dist"))

store = Store(DATA_ROOT)
auth = Auth(DATA_ROOT)
executor: ThreadPoolExecutor | None = None
AUTH_ENABLED = os.environ.get("AUTH_ENABLED", "1").lower() not in ("0", "false", "no")
COOKIE = "pms_session"
LOCAL_USER = {"username": "local", "name": "Local (sign-in disabled)", "role": "admin", "must_change": 0, "active": 1}


def submit(sid: str, kind: str, params: dict, by: str | None = None) -> dict:
    job = store.add_job(sid, kind, {**params, **({"by": by} if by else {})})
    executor.submit(run_job_isolated, DATA_ROOT, job["id"])
    return job


@asynccontextmanager
async def lifespan(app: FastAPI):
    global executor
    store.fail_stale_jobs()
    # a thread per concurrent solve; each solve runs in its own child process (see jobs.run_job_isolated)
    executor = ThreadPoolExecutor(max_workers=int(os.environ.get("SOLVER_WORKERS", "1")))
    if AUTH_ENABLED and not auth.has_users():  # first start: an admin who must change the password
        import secrets
        pw = os.environ.get("ADMIN_PASSWORD") or ("Init-" + secrets.token_urlsafe(9) + "7a")
        auth.create_user("admin", "Administrator", "admin", pw, must_change=True)
        if not os.environ.get("ADMIN_PASSWORD"):
            f = FsPath(DATA_ROOT) / "initial-admin-password.txt"
            f.write_text(pw + "\n")
            os.chmod(f, 0o600)
            print(f"*** Initial login: admin / {pw}  (change it at first sign-in; also in {f}) ***", flush=True)
    if not store.list():  # first start: a baseline scenario, scheduled
        s = store.create("Baseline (synthetic data)")
        submit(s["id"], "operational", {"time_limit": 60})
    clock = asyncio.create_task(_clock_loop())
    yield
    clock.cancel()
    executor.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="KairOS: aseptic fill-finish scheduling", lifespan=lifespan)


@app.middleware("http")
async def security(request: Request, call_next):
    """Sign-in, role check and audit trail for every API call."""
    path, method = request.url.path, request.method
    if not path.startswith("/api/"):
        return await call_next(request)
    user = auth.session_user(request.cookies.get(COOKIE)) if AUTH_ENABLED else LOCAL_USER
    request.state.user = user
    body = await request.body() if method != "GET" else b""

    def audit(status: int, extra: dict | None = None):
        if method == "GET":
            return
        detail = summarize_body(body)
        detail.update(extra or {})
        who = user or {"username": (getattr(request.state, "audit", {}) or {}).get("username", "-"), "role": "-"}
        auth.audit(who["username"], who["role"], method, path, action_name(method, path), scenario_of(path), status, detail)

    perm = required_permission(method, path)
    if perm:
        if user is None:
            audit(401, {"denied": "not signed in"})
            return JSONResponse({"detail": "not signed in"}, status_code=401)
        if user.get("must_change") and not path.startswith("/api/auth/"):
            audit(403, {"denied": "password change required"})
            return JSONResponse({"detail": "password change required"}, status_code=403)
        if perm not in PERMISSIONS[user["role"]]:
            audit(403, {"denied": f"needs {perm} permission"})
            return JSONResponse({"detail": f"your role ({user['role']}) may not do this: {perm} permission needed"},
                                status_code=403)
    response = await call_next(request)
    audit(response.status_code, getattr(request.state, "audit", None))
    return response


def _user(request: Request) -> dict:
    return request.state.user or LOCAL_USER


# ---------------------------------------------------------------------- sign-in, users, audit trail
class Login(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


@app.post("/api/auth/login")
def login(body: Login, request: Request):
    request.state.audit = {"username": body.username}
    token = auth.login(body.username, body.password)
    if not token:
        request.state.audit["result"] = "failed"
        raise HTTPException(401, "user name or password is wrong")
    u = auth.user(body.username)
    request.state.audit["result"] = "signed in"
    resp = JSONResponse({"auth_enabled": True, "user": u, "permissions": sorted(PERMISSIONS[u["role"]])})
    resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=12 * 3600,
                    secure=os.environ.get("COOKIE_SECURE", "0") == "1")
    return resp


@app.post("/api/auth/logout")
def logout(request: Request):
    auth.logout(request.cookies.get(COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp


@app.get("/api/auth/me")
def me(request: Request):
    u = request.state.user
    return {"auth_enabled": AUTH_ENABLED, "user": u, "permissions": sorted(PERMISSIONS[u["role"]]) if u else []}


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(min_length=1, max_length=200)


@app.post("/api/auth/password")
def change_password(body: PasswordChange, request: Request):
    u = request.state.user
    if not u or not AUTH_ENABLED:
        raise HTTPException(401, "not signed in")
    try:
        auth.change_password(u["username"], body.old_password, body.new_password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return auth.user(u["username"])


class NewUser(BaseModel):
    username: str
    name: str = Field(min_length=1, max_length=100)
    role: str
    password: str


class UserChange(BaseModel):
    name: str | None = None
    role: str | None = None
    active: bool | None = None
    password: str | None = None  # reset; the user must change it at next sign-in


@app.get("/api/users")
def list_users():
    return auth.users()


@app.post("/api/users")
def create_user(body: NewUser):
    try:
        return auth.create_user(body.username, body.name, body.role, body.password, must_change=True)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/users/{username}")
def change_user(username: str, body: UserChange, request: Request):
    if username == _user(request)["username"] and (body.active is False or (body.role and body.role != "admin")):
        raise HTTPException(400, "you cannot deactivate yourself or remove your own admin role")
    try:
        return auth.update_user(username, **body.model_dump(exclude_none=True))
    except KeyError:
        raise HTTPException(404, "user not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/audit")
def audit_trail(limit: int = 200, before: int | None = None, user: str | None = None,
                scenario: str | None = None, text: str | None = None):
    """Append-only: who changed what, when, with which outcome."""
    return auth.audit_list(limit, before, user, scenario, text)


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
def write_table(sid: str, table: str, payload: dict, request: Request):
    _scenario(sid)
    try:
        if table == "params":
            old = store.read_table(sid, "params")
            request.state.audit = {"changes": {k: [old.get(k), v] for k, v in payload.items() if old.get(k) != v}}
        elif table in TABLES:
            d = diff(table, store.read_table(sid, table)["rows"], payload.get("rows", []), "replace")
            request.state.audit = {"added": len(d["added"]), "removed": len(d["removed"]),
                                   "changed": d["changed"][:100], "removed_keys": [[r.get(k) for k in d["key"]] for r in d["removed"][:100]]}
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
    time_limit: int = Field(60, ge=5, le=1800)
    fix_lines: bool = False
    warm: bool = True  # start from the previous schedule if there is one


@app.post("/api/scenarios/{sid}/solve/tactical")
def solve_tactical(sid: str, body: TacticalSolve, request: Request):
    """Optional capacity check of the supply plan (monthly demand); creates no orders."""
    _scenario(sid)
    return submit(sid, "tactical", body.model_dump(), _user(request)["username"])


@app.post("/api/scenarios/{sid}/solve/operational")
def solve_operational(sid: str, body: OperationalSolve, request: Request):
    """Schedule the open SAP process orders in the window from now (horizon_days)."""
    _scenario(sid)
    return submit(sid, "operational", body.model_dump(), _user(request)["username"])


# ---------------------------------------------------------------------- process orders (from SAP)
class OrderChange(BaseModel):
    pin_line: str | None = None
    pin_fill_start: datetime | None = None
    not_before: datetime | None = None
    hold_until: datetime | None = None  # deviation / QA hold
    hold_reason: str | None = Field(None, max_length=200)
    unfrozen: bool | None = None  # release this order from the frozen zone
    rejected: bool | None = None  # undo a reject with false


def _iso(v: datetime) -> str:
    return v.replace(tzinfo=None).isoformat(timespec="minutes")


@app.get("/api/scenarios/{sid}/orders")
def get_orders(sid: str):
    """Open process orders from SAP with the planner's decisions."""
    _scenario(sid)
    try:
        return store.sync_orders(sid)
    except Exception as e:  # unreadable data
        raise HTTPException(400, str(e))


@app.patch("/api/scenarios/{sid}/orders/{order_no}")
def change_order(sid: str, body: OrderChange, order_no: str):
    """Planner decisions on one order. Send only the fields to change; null clears a field."""
    _scenario(sid)
    changes = {}
    for k in body.model_fields_set:
        v = getattr(body, k)
        changes[k] = _iso(v) if isinstance(v, datetime) else v
    if changes.get("rejected") is False:
        changes["reject_reason"] = None
    try:
        return store.update_order(sid, order_no, changes)
    except KeyError:
        raise HTTPException(404, "order not found")


class Reject(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


@app.post("/api/scenarios/{sid}/orders/{order_no}/reject")
def reject_order(sid: str, body: Reject, order_no: str):
    """The batch cannot be made: it leaves the schedule and is flagged for the planner in SAP
    (cancel or replace it there). The scheduler creates and cancels no orders."""
    _scenario(sid)
    try:
        return store.reject_order(sid, order_no, body.reason)
    except KeyError:
        raise HTTPException(404, "order not found")


# ---------------------------------------------------------------------- rolling planning
class Settings(BaseModel):
    now: datetime | None = None
    follow_real_time: bool | None = None


@app.patch("/api/scenarios/{sid}/settings")
def change_settings(sid: str, body: Settings):
    """Planning time: steps that started before it count as executed and stay fixed.
    follow_real_time: the planning time is the real clock, and the schedule is rebuilt every hour."""
    _scenario(sid)
    if body.follow_real_time is not None:
        meta = store.set_follow_real_time(sid, body.follow_real_time)
        if body.follow_real_time:
            clock_tick([sid])  # reschedule right away from the real time
        return meta
    if body.now is None:
        raise HTTPException(400, "give now or follow_real_time")
    return store.set_now(sid, _iso(body.now))


def clock_tick(sids: list | None = None) -> list:
    """Scenarios following the real clock: start a solve once the planning time differs from the
    last schedule's (every full hour), unless one is already queued or running. Returns the scenarios started."""
    started = []
    for sid in sids if sids is not None else [x["id"] for x in store.list()]:
        try:
            meta = store.get(sid)
        except Exception:
            continue
        if not meta.get("follow_real_time"):
            continue
        jobs = store.jobs(sid)
        if any(j["status"] in ("queued", "running") for j in jobs):
            continue
        if any(j["status"] == "failed" and (j.get("params") or {}).get("trigger") == "clock"
               and j.get("created", 0) > time.time() - 3600 for j in jobs):
            continue  # a clock solve failed within the hour: wait for the planner instead of retrying every minute
        last = store.read_result(sid, "operational")
        if last and (last.get("now") or "")[:16] == meta["now"][:16]:
            continue  # the schedule is from this hour
        submit(sid, "operational", {"time_limit": 60, "trigger": "clock"}, "clock")
        started.append(sid)
    return started


async def _clock_loop():
    while True:
        await asyncio.sleep(60)
        try:
            clock_tick()
        except Exception as e:  # keep the loop alive
            print(f"clock tick failed: {e}", flush=True)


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
    from kairos.data import load_dataset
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


class Signature(BaseModel):
    password: str | None = None
    comment: str = Field("", max_length=500)


SIGN_MEANING = "Approved: schedule released to the shop floor; changed order dates to SAP"


@app.post("/api/scenarios/{sid}/publish")
def publish(sid: str, request: Request, body: Signature | None = None):
    """The current schedule becomes the version the shop floor works with (frozen zone, stability).
    With sign-in enabled this is an electronic signature: password re-entry and a comment.
    Changed dates and lines of process orders go to the outbox for SAP (CHANGE only)."""
    _scenario(sid)
    u = _user(request)
    body = body or Signature()
    if AUTH_ENABLED:
        if not body.password or not auth.verify(u["username"], body.password):
            raise HTTPException(401, "signature failed: password is wrong")
        if not body.comment.strip():
            raise HTTPException(400, "signature needs a comment")
    try:
        out = store.publish(sid)
    except KeyError:
        raise HTTPException(404, "no schedule yet")
    pub = store.read_result(sid, "published")
    # bind the signature to exactly this plan: hash of the published plan as signed (without the signature)
    import hashlib
    digest = hashlib.sha256(json.dumps({k: v for k, v in pub.items() if k != "signature"}, sort_keys=True,
                                       separators=(",", ":"), default=str).encode()).hexdigest()
    sig = {"by": u["username"], "name": u.get("name"), "at": time.time(), "meaning": SIGN_MEANING, "comment": body.comment,
           "plan_sha256": digest}
    pub["signature"] = sig
    store.write_result(sid, "published", pub)
    request.state.audit = {"signature": {k: v for k, v in sig.items() if k != "at"}}
    from kairos.data import load_dataset
    ds = load_dataset(store.data_dir(sid))
    entries, state = store.outbox(sid), store.outbox_state(sid)
    added, updated = outbox_entries(ds, pub, state, entries)
    store.save_outbox(sid, entries + added)
    store.save_outbox_state(sid, state)
    out["outbox"] = {"added": len(added), "updated": updated}
    # baseline for schedule adherence: the published start of every operation that has not started yet
    meta_now = store.get(sid).get("now")
    base = store.read_result(sid, "baseline") or {}
    from kairos.data import OPERATIONS
    ops = {step for step, _o, _t in OPERATIONS}
    for b in pub.get("batches", []):
        for st in b["steps"]:
            if st["step"] in ops and (not meta_now or st["start"] >= meta_now):
                base.setdefault(b["order_no"], {})[st["step"]] = st["start"]
    store.write_result(sid, "baseline", base)
    from .kpis import snapshot
    snapshot(store, sid, "publish")
    return out


@app.get("/api/scenarios/{sid}/published")
def get_published(sid: str):
    _scenario(sid)
    r = store.read_result(sid, "published")
    if r is None:
        raise HTTPException(404, "nothing published yet")
    return r


class Simulate(BaseModel):
    days: float = Field(1, gt=0, le=14)


@app.post("/api/scenarios/{sid}/simulate")
def simulate(sid: str, body: Simulate, request: Request):
    """Demo without SAP: time passes, SAP confirms finished orders, releases the next ones and the
    planner converts planned orders entering the opening period. Then the schedule is re-optimised."""
    _scenario(sid)
    if any(j["status"] in ("queued", "running") for j in store.jobs(sid)):
        raise HTTPException(409, "a solve is still running for this scenario")
    if store.read_result(sid, "operational") is None:
        raise HTTPException(400, "schedule first: the simulation confirms orders along the schedule")
    if store.get(sid).get("follow_real_time"):
        raise HTTPException(409, "the planning time follows the real clock; switch that off to run demo days")
    from .rolling import simulate_sap
    try:
        summary = simulate_sap(store, sid, body.days)
    except (ValueError, StoreError) as e:
        raise HTTPException(400, str(e))
    summary["job"] = submit(sid, "operational", {"time_limit": 60, "trigger": "day"}, _user(request)["username"])
    return summary


@app.get("/api/scenarios/{sid}/kpis")
def kpis(sid: str):
    """Current key figures, their history (one snapshot per scheduling run and publish) and definitions."""
    _scenario(sid)
    from .kpis import report
    from kairos.data import load_dataset
    return report(load_dataset(store.data_dir(sid)), store.read_result(sid, "operational"),
                  store.read_result(sid, "published"), store.read_orders(sid) or {"orders": []},
                  store.incidents(sid), store.get(sid), store.read_result(sid, "kpi_history") or [],
                  store.read_result(sid, "baseline"))


@app.get("/api/scenarios/{sid}/stock")
def stock(sid: str):
    """Component stock against the scheduled window and the look-ahead: projected balance, QC
    pipeline, expiry, drug substance coverage, blocked lots."""
    _scenario(sid)
    from .stock import build_stock
    from kairos.data import load_dataset
    return build_stock(load_dataset(store.data_dir(sid)), store.read_result(sid, "operational"), store.get(sid))


@app.get("/api/scenarios/{sid}/board")
def board(sid: str):
    """Lines and equipment at the planning time, campaign and media-fill status, hold-time clocks, WIP."""
    _scenario(sid)
    from .board import build_board
    from kairos.data import load_dataset
    return build_board(load_dataset(store.data_dir(sid)), store.read_result(sid, "operational"), store.get(sid))


@app.get("/api/scenarios/{sid}/dispatch")
def dispatch(sid: str, date: str | None = None):
    """Dispatch lists per shift and area for one day (default: the day of the planning time)."""
    _scenario(sid)
    from .dispatch import build_dispatch
    from kairos.data import load_dataset
    try:
        return build_dispatch(load_dataset(store.data_dir(sid)), store.read_result(sid, "operational"), store.get(sid), date)
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD")


def _alerts(sid: str) -> dict:
    from .alerts import build_alerts
    from kairos.data import load_dataset
    return build_alerts(load_dataset(store.data_dir(sid)), store.read_result(sid, "operational"),
                        store.read_result(sid, "published"), store.read_orders(sid) or {"orders": []},
                        store.incidents(sid), store.get(sid), store.read_result(sid, "baseline"),
                        store.read_result(sid, "alerts_ack") or {})


@app.get("/api/scenarios/{sid}/alerts")
def alerts(sid: str):
    """Open and acknowledged alerts: hold times, frozen zone, delivery, material, execution, incidents."""
    _scenario(sid)
    return _alerts(sid)


class Ack(BaseModel):
    ids: list[str] = Field(max_length=500)
    undo: bool = False


@app.post("/api/scenarios/{sid}/alerts/ack")
def ack_alerts(sid: str, body: Ack, request: Request):
    """Acknowledge alerts (they stay visible as acknowledged until the situation disappears)."""
    _scenario(sid)
    u = _user(request)
    acks = store.read_result(sid, "alerts_ack") or {}
    for i in body.ids:
        if body.undo:
            acks.pop(i, None)
        else:
            acks[i] = {"by": u["username"], "name": u.get("name"), "at": time.time()}
    store.write_result(sid, "alerts_ack", acks)
    return _alerts(sid)


@app.get("/api/scenarios/{sid}/history")
def history(sid: str, days: int | None = None):
    """Produced batches (completed orders with their SAP confirmations) within the look-back."""
    _scenario(sid)
    from .history import build_history
    from kairos.data import load_dataset
    return build_history(load_dataset(store.data_dir(sid)), store.get(sid), store.read_result(sid, "baseline"), days)


@app.get("/api/scenarios/{sid}/dashboard")
def dashboard(sid: str):
    """Where the shop floor cannot deliver what was planned: late orders, capacity, materials,
    disruptions, key figures. Read-only, for planners and the supply planning team."""
    _scenario(sid)
    from .dashboard import build_dashboard
    from kairos.data import load_dataset
    return build_dashboard(load_dataset(store.data_dir(sid)), store.read_result(sid, "operational"),
                           store.read_result(sid, "published"), store.read_orders(sid) or {"orders": []},
                           store.incidents(sid), store.get(sid), store.read_result(sid, "baseline"))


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


@app.get("/api/scenarios/{sid}/results/operational")
def operational_result(sid: str):
    _scenario(sid)
    r = store.read_result(sid, "operational")
    if r is None or "lookahead" not in r:  # missing, or written by an older version: reschedule
        raise HTTPException(404, "no schedule yet")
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
    from kairos.sapmap import TABLES as SAP
    return SAP


@app.get("/api/scenarios/{sid}/io/tables")
def io_tables(sid: str):
    _scenario(sid)
    from kairos.sapmap import TABLES as SAP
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
    column_map: dict[str, str] | None = None  # heading -> tool column ("" = ignore), overrides the automatic match
    profile: str | None = None  # saved column assignment to use


@app.post("/api/scenarios/{sid}/io/{table}/preview")
def io_preview(sid: str, table: str, body: Upload):
    """Read an upload (tool or SAP column names), compare with the current data, validate. Nothing is saved yet."""
    _scenario(sid)
    if table not in TABLES:
        raise HTTPException(404, "unknown table")
    from kairos.sapmap import TABLES as SAP, normalize
    cur = store.read_table(sid, table)
    columns = cur["columns"] or list(SAP.get(table, {}).get("columns", {}))
    try:
        raw, delimiter = read_upload(body.filename, body.content_base64, table, columns)
    except Exception as e:
        raise HTTPException(400, f"cannot read the file: {e}")
    # saved column assignment: the named one, or one of this table whose headings all occur in the file
    column_map, used_profile = body.column_map, None
    if column_map is None and raw:
        heads = set(raw[0])
        cands = [p for p in store.profiles() if p["table"] == table and (p["name"] == body.profile or
                 (body.profile is None and set(p["column_map"]) <= heads))]
        if cands:
            used_profile = max(cands, key=lambda p: len(p["column_map"]))
            column_map = used_profile["column_map"]
    rows, warnings, info = normalize(table, raw, columns, column_map, delimiter)
    if table in ("production_versions", "downtime", "equipment_matrix"):  # SAP work centres -> the tool's lines / units
        from kairos.data import load_dataset
        ds = load_dataset(store.data_dir(sid))
        wc = {l.work_center: lid for lid, l in ds.lines.items() if l.work_center}
        wc.update({w: u for u, w in ds.unit_work_center.items() if w})
        col = {"production_versions": "line_id", "downtime": "resource", "equipment_matrix": "unit"}[table]
        for r in rows:
            r[col] = wc.get(r.get(col, ""), r.get(col, ""))
    if info["recognized"]:
        warnings.insert(0, f"recognised as an SAP {info['recognized']} export")
    if used_profile:
        warnings.insert(0, f"column assignment from profile “{used_profile['name']}”")
    out = _make_preview(sid, table, body.filename, body.mode, columns, cur["rows"], rows, warnings, len(raw))
    out["headers"], out["columns"] = info["headers"], columns
    return out


def _make_preview(sid: str, table: str, filename: str, mode: str, columns: list, current: list, rows: list,
                  warnings: list, read: int) -> dict:
    d = diff(table, current, rows, mode)
    errors = []
    try:
        store.write_table(sid, table, {"columns": columns, "rows": d["rows"]}, via="import", dry_run=True)
    except StoreError as e:
        errors.append(str(e))
    if d["duplicates"]:
        warnings.append(f"{d['duplicates']} duplicate key(s) in the file: the last row wins")
    preview = {"table": table, "filename": filename, "mode": mode, "columns": columns, "rows": d["rows"],
               "summary": {"read": read, "added": len(d["added"]), "changed": len(d["changed"]),
                           "removed": len(d["removed"]), "result_rows": len(d["rows"])},
               "warnings": warnings, "errors": errors}
    pid = store.save_preview(sid, preview)
    return {"id": pid, **{k: preview[k] for k in ("table", "filename", "mode", "summary", "warnings", "errors")},
            "key": d["key"], "added": d["added"][:20], "changed": d["changed"][:20], "removed": d["removed"][:20]}


class Profile(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    table: str
    column_map: dict[str, str]


@app.get("/api/import-profiles")
def list_profiles():
    return store.profiles()


@app.post("/api/import-profiles")
def save_profile(body: Profile):
    """A column assignment (heading -> column) for a layout of an SAP list export, reused automatically."""
    if body.table not in TABLES:
        raise HTTPException(400, "unknown table")
    return store.save_profile(body.model_dump())


@app.post("/api/scenarios/{sid}/io/previews/{pid}/apply")
def io_apply(sid: str, pid: str, request: Request):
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
    request.state.audit = {"import": {"table": p["table"], "file": p["filename"], "mode": p["mode"], **p["summary"]}}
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


# ---------------------------------------------------------------------- S/4HANA connector
@app.get("/api/s4/status")
def s4_status():
    from .s4 import load_config, mode
    cfg = load_config()
    return {"mode": mode(), "base_url": os.environ.get("S4_BASE_URL", "") if mode() == "live" else "",
            "client": os.environ.get("S4_CLIENT", ""), "tables": sorted(cfg["tables"]), "note": cfg.get("_note", "")}


@app.post("/api/s4/test")
def s4_test():
    from .s4 import S4Error, connector
    c = connector()
    if c is None:
        raise HTTPException(400, "no S/4HANA connection configured (S4_BASE_URL or S4_MOCK=1)")
    try:
        return c.test()
    except S4Error as e:
        raise HTTPException(502, str(e))


@app.post("/api/scenarios/{sid}/s4/fetch/{table}")
def s4_fetch(sid: str, table: str):
    """Read the table from S/4HANA into an import preview (apply it like a file upload)."""
    _scenario(sid)
    from kairos.data import load_dataset
    from .s4 import S4Error, connector, load_config, overlay
    c = connector()
    if c is None:
        raise HTTPException(400, "no S/4HANA connection configured (S4_BASE_URL or S4_MOCK=1)")
    cfg = load_config()["tables"].get(table)
    if cfg is None:
        raise HTTPException(400, f"{table} is not configured for S/4HANA (s4_config.json)")
    ds = load_dataset(store.data_dir(sid))
    known = {"components": set(ds.components), "materials": set(ds.materials)}.get(cfg.get("only_known"))
    wc_to_line = {l.work_center: lid for lid, l in ds.lines.items() if l.work_center}
    try:
        fetched = c.fetch_rows(table, ds.params.get("plant", "1000"), known, wc_to_line)
    except S4Error as e:
        raise HTTPException(502, str(e))
    cur = store.read_table(sid, table)
    rows = overlay(table, cur["columns"], cur["rows"], fetched, cfg)
    warn = [f"{len(fetched)} record(s) read from S/4HANA ({cfg['service']}/{cfg['entity']})"]
    return _make_preview(sid, table, f"S/4HANA {cfg['entity']}", "replace", cur["columns"], cur["rows"], rows, warn,
                         len(fetched))


@app.post("/api/scenarios/{sid}/s4/send")
def s4_send(sid: str, request: Request):
    """Send the open outbox entries to S/4HANA; failed entries stay open with the error."""
    _scenario(sid)
    from .s4 import S4Error, connector
    c = connector()
    if c is None:
        raise HTTPException(400, "no S/4HANA connection configured (S4_BASE_URL or S4_MOCK=1)")
    entries = store.outbox(sid)
    sent, failed = 0, 0
    for e in entries:
        if e["status"] != "open":
            continue
        try:
            e["sap_response"] = c.send(e)
            e["status"], e["exported_at"], e["exported_via"] = "exported", time.time(), "S/4HANA"
            e.pop("last_error", None)
            sent += 1
        except S4Error as err:
            e["last_error"] = str(err)
            failed += 1
    store.save_outbox(sid, entries)
    request.state.audit = {"sent": sent, "failed": failed}
    return {"sent": sent, "failed": failed, "entries": entries}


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

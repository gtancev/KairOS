"""Background solves. Each job runs in a separate process so a long solve never
blocks the web server; the worker records its own progress in the job table.

run_job_isolated starts every attempt in a fresh child process: a crash inside the solver library (OR-Tools
can abort the whole process on an internal check) then costs one attempt, not the server's worker pool."""
from __future__ import annotations

import multiprocessing as mp
import os
import time
import traceback

from datetime import datetime, timedelta

from kairos.data import load_dataset
from kairos.materials import reserve
from kairos.operational import solve_operational
from kairos.tactical import solve_tactical
from kairos.validate import validate

from .rolling import apply_actuals, apply_incidents, build_orders, carry_over, rebase_hint, relax_units, release_running, when
from .serialize import operational_json, tactical_json
from .store import Store


RETRIES = 2  # after a crash: once more as before, then without solution hint (the crash comes with hints)


def run_job_isolated(root: str, job_id: str) -> None:
    """run_job in a child process, retried if the process dies without recording an outcome."""
    ctx = mp.get_context("spawn")
    for attempt in range(RETRIES + 1):
        proc = ctx.Process(target=run_job, args=(root, job_id), kwargs={"try_no": attempt})
        proc.start()
        proc.join()
        if Store(root).job(job_id)["status"] in ("done", "failed"):
            return
        print(f"job {job_id}: solver process ended with exit code {proc.exitcode}; "
              f"{'retrying' if attempt < RETRIES else 'giving up'}", flush=True)
    Store(root).set_job(job_id, status="failed", finished=time.time(),
                        error="The solver stopped unexpectedly (internal error in OR-Tools), three times in a row. "
                              "Please try again; if it persists, report it with the scenario.")


def run_job(root: str, job_id: str, try_no: int = 0) -> None:
    store = Store(root)
    job = store.job(job_id)
    sid, kind, params = job["scenario"], job["kind"], job["params"]
    store.set_job(job_id, status="running", started=time.time())
    if int(params.get("simulate_crash", 0)) > try_no:  # test hook: die like an OR-Tools abort would
        os.abort()
    try:
        meta = store.get(sid)
        ds = load_dataset(store.data_dir(sid))
        threads = int(os.environ.get("SOLVER_THREADS", os.cpu_count() or 4))
        if kind == "tactical":
            # optional capacity check of the supply plan (demand per month); creates no orders
            prev_tac = store.read_result(sid, "tactical")
            tr = solve_tactical(ds, time_limit_s=int(params.get("time_limit", 60)),
                                previous_plan=prev_tac["plan"] if prev_tac else None)
            store.write_result(sid, "tactical", tactical_json(ds, tr, meta["data_version"]))
        elif kind == "operational":
            doc = store.sync_orders(sid, ds)  # open SAP process orders + planner decisions
            if not doc["orders"]:
                raise RuntimeError("No open process orders: import or fetch them from SAP first.")
            now = when(meta.get("now")) or datetime.now()
            prev = store.read_result(sid, "operational")
            published = store.read_result(sid, "published")
            incidents = store.incidents(sid)
            frozen_h = int(ds.params.get("frozen_h", 336))
            warm = bool(params.get("warm", True))
            warm_start = str(params.get("warm_start", "aware"))  # "naive"/"none" only to evaluate the warm start
            if try_no >= RETRIES:  # the solver crashed twice with a hint: last attempt without one
                warm_start = "none"
            orders, frozen, affected, cancelled = build_orders(doc, published, now, frozen_h, incidents)
            origin = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=int(ds.params["pre_thaw_h"]))
            # disruptions, and completed orders still occupying equipment, become blocked time
            apply_incidents(ds, incidents, now, prev)
            line_start = carry_over(ds, origin, prev, {o.order_no for o in orders}, now)
            reservations = reserve(ds, "", [(o.order_no, o.material) for o in orders])
            # the previous schedule both warm-starts the search and fixes steps that already ran
            hint = rebase_hint(prev, origin)
            # SAP confirmations: actual times instead of "everything before now ran as planned"
            hint, actual = apply_actuals(ds, hint, orders, origin, now)
            kw = dict(time_limit_s=float(params.get("time_limit", 60)), fix_lines=bool(params.get("fix_lines", False)),
                      workers=threads, reservations=reservations, now=now, line_start=line_start, warm=warm,
                      warm_start=warm_start, det_time=(float(params["det_time"]) if params.get("det_time") else None))
            def attempt(**more):
                try:
                    return solve_operational(ds, now, orders, hint=hint, **kw, **more)
                except RuntimeError:
                    if not actual:
                        raise
                try:
                    res = solve_operational(ds, now, orders, hint=relax_units(hint, actual), **kw, **more)
                    res.notes.append("⚠ the confirmed operations could not keep their reported equipment; "
                                     "the scheduler reassigned it (check the confirmations in SAP)")
                except RuntimeError:
                    res = solve_operational(ds, now, orders, hint=release_running(relax_units(hint, actual), actual,
                                                                                  origin, now), **kw, **more)
                    res.notes.append("⚠ operations reported as running break a rule of the plan (e.g. no cleaning "
                                     "before a fill); they are planned from now on: check the confirmations in SAP")
                return res

            try:
                res = attempt()
            except RuntimeError as e:
                if "(capacity)" not in str(e):
                    raise
                # too little capacity: the orders do not fit within the window plus 28 days; plan with a longer
                # tail instead of failing, and say so
                res = attempt(slack_days=120)
                cause = str(e).split("kept together: ", 1)[1].removesuffix(" Change one of them.") \
                    if "kept together: " in str(e) else "check equipment, downtime and order volume"
                res.notes.insert(0, "⚠ capacity: the open orders do not fit within the window plus 28 days; planned up "
                                    f"to {int(ds.params.get('horizon_days', 42)) + 120} days ahead ({cause})")
            if try_no:
                res.notes.append("⚠ the solver stopped unexpectedly and was restarted"
                                 + (" without the previous plan as a starting point" if try_no >= RETRIES else "")
                                 + "; the plan is valid but may be less good than usual")
            extra = {"now": now, "frozen_h": frozen_h, "frozen": frozen, "affected": affected,
                     "cancelled": cancelled, "incidents": incidents,
                     "published_at": (published or {}).get("published_at"),
                     "orders": {o["order_no"]: o for o in doc["orders"]}, "actual": actual}
            store.write_result(sid, "operational",
                               operational_json(ds, res, validate(ds, res), meta["data_version"], extra))
            from .kpis import snapshot
            snapshot(store, sid, params.get("trigger", "solve"))
            doc = store.read_orders(sid)  # re-read: the planner may have edited meanwhile
            if doc is not None and doc.get("edited", 0) <= store.job(job_id)["started"]:
                doc["changed"] = False
                store.write_orders(sid, doc)
        else:
            raise RuntimeError(f"unknown job kind {kind}")
        store.set_job(job_id, status="done", finished=time.time())
    except Exception as e:
        traceback.print_exc()
        store.set_job(job_id, status="failed", finished=time.time(), error=str(e) or type(e).__name__)

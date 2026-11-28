"""Background solves. Each job runs in a separate process so a long solve never
blocks the web server; the worker records its own progress in the job table."""
from __future__ import annotations

import os
import time
import traceback

from datetime import datetime

from pharmasched.data import load_dataset
from pharmasched.materials import reserve
from pharmasched.operational import Order, solve_operational
from pharmasched.tactical import solve_tactical
from pharmasched.validate import validate

from .serialize import operational_json, tactical_json
from .store import Store


def run_job(root: str, job_id: str) -> None:
    store = Store(root)
    job = store.job(job_id)
    sid, kind, params = job["scenario"], job["kind"], job["params"]
    store.set_job(job_id, status="running", started=time.time())
    try:
        meta = store.get(sid)
        ds = load_dataset(store.data_dir(sid))
        threads = int(os.environ.get("SOLVER_THREADS", os.cpu_count() or 4))
        if kind == "tactical":
            tr = solve_tactical(ds, time_limit_s=int(params.get("time_limit", 60)))
            store.write_result(sid, "tactical", tactical_json(ds, tr, meta["data_version"]))
        elif kind == "operational":
            tac = store.read_result(sid, "tactical")
            if tac is None:
                raise RuntimeError("Run the tactical plan first: the schedule takes its batches from it.")
            month = params["month"]
            doc = store.read_orders(sid, month)
            if doc is None:
                if not any(r["month"] == month for r in tac["plan"]):
                    raise RuntimeError(f"The tactical plan has no batches in {month}.")
                desc = {m.material: m.description for m in ds.materials.values()}
                doc = store.create_orders(sid, month, tac["plan"], desc)
            when = lambda x: datetime.fromisoformat(x) if x else None
            orders = [Order(o["order_no"], o["material"], o.get("planned_line"), o.get("pin_line"),
                            when(o.get("pin_fill_start")), when(o.get("not_before"))) for o in doc["orders"]]
            prior = [(r["month"], r["material"], int(r["batches"])) for r in tac["plan"]]
            reservations = reserve(ds, month, [(o.order_no, o.material) for o in orders], prior)
            prev = store.read_result(sid, f"operational_{month}")
            hint = None
            if params.get("warm", True) and prev and prev.get("data_version") == meta["data_version"]:
                hint = {b["order_no"]: b["h"] for b in prev.get("batches", []) if "h" in b}
            res = solve_operational(ds, month, orders, time_limit_s=float(params.get("time_limit", 60)),
                                    fix_lines=bool(params.get("fix_lines", False)), workers=threads,
                                    reservations=reservations, hint=hint)
            store.write_result(sid, f"operational_{month}",
                               operational_json(ds, res, validate(ds, res), meta["data_version"]))
            doc = store.read_orders(sid, month)  # re-read: the planner may have edited meanwhile
            if doc is not None and doc.get("edited", 0) <= store.job(job_id)["started"]:
                doc["changed"] = False
                store.write_orders(sid, month, doc)
        else:
            raise RuntimeError(f"unknown job kind {kind}")
        store.set_job(job_id, status="done", finished=time.time())
    except Exception as e:
        traceback.print_exc()
        store.set_job(job_id, status="failed", finished=time.time(), error=str(e) or type(e).__name__)

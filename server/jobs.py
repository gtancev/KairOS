"""Background solves. Each job runs in a separate process so a long solve never
blocks the web server; the worker records its own progress in the job table."""
from __future__ import annotations

import os
import time
import traceback

from pharmasched.data import load_dataset
from pharmasched.operational import solve_operational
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
            batches = [(r["material"], r["line_id"]) for r in tac["plan"] if r["month"] == month
                       for _ in range(int(r["batches"]))]
            if not batches:
                raise RuntimeError(f"The tactical plan has no batches in {month}.")
            res = solve_operational(ds, month, batches, time_limit_s=float(params.get("time_limit", 60)),
                                    fix_lines=bool(params.get("fix_lines", False)), workers=threads)
            store.write_result(sid, f"operational_{month}",
                               operational_json(ds, res, validate(ds, res), meta["data_version"]))
        else:
            raise RuntimeError(f"unknown job kind {kind}")
        store.set_job(job_id, status="done", finished=time.time())
    except Exception as e:
        traceback.print_exc()
        store.set_job(job_id, status="failed", finished=time.time(), error=str(e) or type(e).__name__)

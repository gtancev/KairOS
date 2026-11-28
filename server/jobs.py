"""Background solves. Each job runs in a separate process so a long solve never
blocks the web server; the worker records its own progress in the job table."""
from __future__ import annotations

import os
import time
import traceback

from pharmasched.data import add_months, load_dataset
from pharmasched.materials import reserve
from pharmasched.operational import solve_operational
from pharmasched.tactical import solve_tactical
from pharmasched.validate import validate

from .rolling import apply_incidents, build_orders, carry_over, when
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
            # time fences: the first month follows its process orders; next months change reluctantly
            first = ds.months()[0]
            fixed = {}
            doc0 = store.read_orders(sid, first)
            if doc0:
                for o in doc0["orders"]:
                    if o.get("status") != "cancelled":
                        fixed[first, o["material"]] = fixed.get((first, o["material"]), 0) + 1
            prev_tac = store.read_result(sid, "tactical")
            tr = solve_tactical(ds, time_limit_s=int(params.get("time_limit", 60)), fixed_counts=fixed,
                                previous_plan=prev_tac["plan"] if prev_tac else None)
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
            now = when(meta.get("now"))
            prev = store.read_result(sid, f"operational_{month}")
            published = store.read_result(sid, f"published_{month}")
            incidents = store.incidents(sid)
            # disruptions and the previous month's tail become blocked time
            apply_incidents(ds, incidents, now, prev)
            line_start = carry_over(ds, month, store.read_result(sid, f"operational_{add_months(month, -1)}"))
            frozen_h = int(ds.params.get("frozen_h", 72))
            warm = bool(params.get("warm", True))
            orders, frozen, affected, cancelled = build_orders(doc, published, now, frozen_h, incidents)
            prior = [(r["month"], r["material"], int(r["batches"])) for r in tac["plan"]]
            reservations = reserve(ds, month, [(o.order_no, o.material) for o in orders], prior)
            # the previous schedule both warm-starts the search and fixes steps that already ran
            hint = {b["order_no"]: b["h"] for b in (prev or {}).get("batches", []) if "h" in b} or None
            res = solve_operational(ds, month, orders, time_limit_s=float(params.get("time_limit", 60)),
                                    fix_lines=bool(params.get("fix_lines", False)), workers=threads,
                                    reservations=reservations, hint=hint, now=now, line_start=line_start, warm=warm)
            extra = {"now": now, "frozen_h": frozen_h, "frozen": frozen, "affected": affected,
                     "cancelled": cancelled, "incidents": incidents,
                     "published_at": (published or {}).get("published_at")}
            store.write_result(sid, f"operational_{month}",
                               operational_json(ds, res, validate(ds, res), meta["data_version"], extra))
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

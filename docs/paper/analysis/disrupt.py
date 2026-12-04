"""Disruption experiment: one seed, five disruptions, three responses. Prints one JSON line.

Usage: python disrupt.py SEED

Per seed, a plant and order book are generated, planned and published. Then, from that same published state,
each disruption is applied in turn and three responses are compared:
  static      the published plan is kept: how many batches can no longer run as published
  rule-based  the plan is rebuilt by rule (earliest due date, as early as possible; ignores published dates)
  KairOS      the plan is re-optimised with pins, frozen zone and stability term
"""
import hashlib, importlib, json, os, shutil, sys, tempfile, time, traceback, uuid
from datetime import datetime, timedelta

DISRUPTIONS = ["line_breakdown", "dryer_down", "vessel_cleaning", "qa_hold", "material_delay"]


def main():
    seed = int(sys.argv[1])
    _n = [0]

    def _uuid4():
        _n[0] += 1
        return uuid.UUID(hashlib.md5(f"disrupt-{seed}-{_n[0]}".encode()).hexdigest())
    uuid.uuid4 = _uuid4
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    sys.path.insert(0, root)
    tmp = tempfile.mkdtemp(prefix=f"dis{seed}", dir=os.environ.get("SWEEP_DIR"))
    os.environ.update(APP_DATA=tmp, AUTH_ENABLED="0", S4_MOCK="0")
    import server.main as m
    from fastapi.testclient import TestClient
    from kairos.synthetic import generate
    from server.jobs import run_job_isolated
    TL = int(os.environ.get("SWEEP_TL", "60"))
    out = {"seed": seed, "tl": TL, "problems": [], "cases": []}
    when = lambda s: datetime.fromisoformat(s) if s else None
    iso = lambda d: d.isoformat(timespec="minutes")
    try:
        m = importlib.reload(m)
        c = TestClient(m.app)
        sid = m.store.create("dis")["id"]
        import pathlib
        generate(pathlib.Path(m.store.data_dir(sid)), "2026-12", 24, seed=seed)

        def solve(s):
            j = m.store.add_job(s, "operational", {"time_limit": TL})
            t0 = time.time(); run_job_isolated(tmp, j["id"]); wall = time.time() - t0
            j = m.store.job(j["id"])
            if j["status"] != "done":
                return None, wall, str(j.get("error"))[:200]
            return m.store.read_result(s, "operational"), wall, None

        r0, _, err = solve(sid)
        if r0 is None:
            out["problems"].append(f"initial: {err}"); print(json.dumps(out)); return
        c.post(f"/api/scenarios/{sid}/publish", json={"comment": "baseline"})
        src = pathlib.Path(tmp) / "scenarios" / sid

        for dname in DISRUPTIONS:
            nsid = uuid.uuid4().hex[:10]
            dst = pathlib.Path(tmp) / "scenarios" / nsid
            shutil.copytree(src, dst)
            meta = json.loads((dst / "scenario.json").read_text()); meta["id"] = nsid
            (dst / "scenario.json").write_text(json.dumps(meta))
            pub = m.store.read_result(nsid, "published")
            now = when(m.store.get(nsid).get("now")) or when(pub.get("now"))
            week = now + timedelta(days=7)
            unstarted = sorted((b for b in pub["batches"] if b.get("fill_start") and when(b["fill_start"]) > now),
                               key=lambda b: b["fill_start"])

            def busiest(step_names):
                cnt = {}
                for b in pub["batches"]:
                    for st in b["steps"]:
                        if st["step"] in step_names and now + timedelta(hours=2) < when(st["start"]) < week:
                            cnt[st["resource"]] = cnt.get(st["resource"], 0) + 1
                return max(cnt, key=cnt.get) if cnt else None

            window, affected_orders, resource = None, [], None
            if dname in ("line_breakdown", "dryer_down", "vessel_cleaning"):
                steps = {"line_breakdown": ("filling",), "dryer_down": ("lyophilisation",),
                         "vessel_cleaning": ("compounding",)}[dname]
                hours = {"line_breakdown": 48, "dryer_down": 72, "vessel_cleaning": 24}[dname]
                resource = busiest(steps)
                if resource is None:
                    out["problems"].append(f"{dname}: no resource in use"); continue
                # from just before the resource's next use after now + 2 h (a published step is hit)
                nxt = min(when(st["start"]) for b in pub["batches"] for st in b["steps"]
                          if st["resource"] == resource and when(st["start"]) > now + timedelta(hours=2))
                w0 = max(now + timedelta(hours=1), nxt - timedelta(hours=1))
                window = (w0, w0 + timedelta(hours=hours))
                c.post(f"/api/scenarios/{nsid}/incidents", json={"resource": resource, "start": iso(window[0]),
                                                                  "end": iso(window[1]), "reason": dname})
            else:
                k = {"qa_hold": 2, "material_delay": 3}[dname]
                affected_orders = [b["order_no"] for b in unstarted[:k]]
                field = "hold_until" if dname == "qa_hold" else "not_before"
                for no in affected_orders:
                    body = {field: iso(now + timedelta(hours=72))}
                    if field == "hold_until":
                        body["hold_reason"] = "QA hold"
                    c.patch(f"/api/scenarios/{nsid}/orders/{no}", json=body)

            # static: batches whose published plan can no longer run as published
            static = 0
            for b in pub["batches"]:
                if window:
                    hit = any(st["resource"] == resource and when(st["start"]) < window[1] and when(st["end"]) > window[0]
                              and when(st["end"]) > now for st in b["steps"])
                else:
                    hit = b["order_no"] in affected_orders and any(
                        when(st["start"]) < now + timedelta(hours=72) and when(st["start"]) > now for st in b["steps"])
                static += bool(hit)

            r, wall, err = solve(nsid)
            rec = {"disruption": dname, "resource": resource, "orders": affected_orders, "static_conflicts": static}
            if r is None:
                rec.update(ok=False, error=err)
                out["cases"].append(rec); continue
            old = {b["order_no"]: b for b in pub["batches"]}

            def stability(fills):  # fills: {order: (datetime fill start, line)}
                moved, shift, lines = 0, 0.0, 0
                for no, (fs, line) in fills.items():
                    o = old.get(no)
                    if not o or not o.get("fill_start") or when(o["fill_start"]) <= now or fs is None:
                        continue
                    dh = abs((fs - when(o["fill_start"])).total_seconds()) / 3600
                    if dh > 0:
                        moved += 1; shift += dh
                    lines += (line is not None and line != o.get("line_id"))
                return {"moved": moved, "mean_shift_h": round(shift / moved, 1) if moved else 0, "line_changes": lines}

            k_fills = {b["order_no"]: (when(b.get("fill_start")), b.get("line_id")) for b in r["batches"]}
            origin = when(r["origin"])
            rb = r.get("rule_based") or {}
            rb_fills = {no: (origin + timedelta(hours=v[0]) if v[0] is not None else None, v[1])
                        for no, v in (rb.get("fills") or {}).items()}
            warned = {n[2:].split(":")[0] for n in r["notes"] if n.startswith("⚠")}
            bad = [v for v in r.get("violations", []) if not ("hold" in v and v.split(":")[0] in warned)
                   and not ("overlap" in v and any(o in v for o in warned))]
            rec.update(ok=True, wall_s=round(wall, 1),
                       kairos={"tard_h": sum(b.get("tardiness_h") or 0 for b in r["batches"]),
                               "late": sum(1 for b in r["batches"] if b["late"]),
                               "warnings": sum(1 for n in r["notes"] if n.startswith("⚠")),
                               "pins_missed": len(r.get("pins_missed", [])),
                               "violations": len(bad), **stability(k_fills)},
                       rule_based=({"tard_h": rb.get("tard_h"), "late": rb.get("late"), **stability(rb_fills)}
                                   if rb else None))
            out["cases"].append(rec)
    except Exception:
        out["problems"].append("setup: " + traceback.format_exc()[-600:])
    if not out["problems"]:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        out["kept"] = tmp
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()

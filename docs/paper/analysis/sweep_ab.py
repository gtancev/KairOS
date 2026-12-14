"""Evaluation run for the paper: one case = seed + stress variant + mode (aware, naive, none, nostab).
Prints one JSON line. Usage: python sweep_ab.py SEED VARIANT MODE  (run_all.sh runs every case).

The scenario id (and with it the simulator's random delays) is fixed per seed and variant, so the three
modes see the same disturbances as long as their plans agree (common random numbers)."""
import hashlib, importlib, json, os, sys, tempfile, time, traceback, uuid


def main():
    global m
    seed, variant, mode = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    _n = [0]
    def _uuid4():
        _n[0] += 1
        return uuid.UUID(hashlib.md5(f"{seed}-{variant}-{_n[0]}".encode()).hexdigest())
    uuid.uuid4 = _uuid4
    ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    sys.path.insert(0, ROOT)
    tmp = tempfile.mkdtemp(prefix=f"ab{seed}{variant}{mode}", dir=os.environ.get("SWEEP_DIR"))
    os.environ.update(APP_DATA=tmp, AUTH_ENABLED="0", S4_MOCK="0")
    import server.main as m
    from fastapi.testclient import TestClient
    from kairos.synthetic import generate
    from server.jobs import run_job_isolated
    from server.rolling import simulate_sap
    from tests.test_robustness import mutate
    from datetime import datetime

    TL = int(os.environ.get("SWEEP_TL", "60"))
    out = {"seed": seed, "variant": variant, "mode": mode, "tl": TL, "problems": [], "solves": []}
    try:
        m = importlib.reload(m); c = TestClient(m.app)
        sid = m.store.create("ab")["id"]
        import pathlib; d = pathlib.Path(m.store.data_dir(sid))
        generate(d, "2026-12", 24, seed=seed); mutate(d, variant)
        # weight sensitivity: wstab<w> (stability_weight), wmar<w> (hold_margin_weight), wtard<w> (tardiness_weight)
        WEIGHT = {"wstab": "stability_weight", "wmar": "hold_margin_weight", "wtard": "tardiness_weight"}
        wkey = next((k for k in WEIGHT if mode.startswith(k) and mode[len(k):].isdigit()), None)
        if wkey:
            P = json.loads((d / "params.json").read_text()) if (d / "params.json").exists() else {}
            P[WEIGHT[wkey]] = int(mode[len(wkey):])
            (d / "params.json").write_text(json.dumps(P, indent=2))
        if mode == "nostab":  # re-plan as if nothing had been published: no stability cost, no frozen zone
            P = json.loads((d / "params.json").read_text()); P.update(stability_weight=0, frozen_h=0)
            (d / "params.json").write_text(json.dumps(P, indent=2))
        RECHECK = int(os.environ.get("SWEEP_RECHECK", "0"))  # R2: re-solve relaxed re-plans with this limit
        def clone():
            import shutil
            nsid = uuid.uuid4().hex[:10]
            shutil.copytree(d.parent if (d.parent / "scenario.json").exists() else d, pathlib.Path(tmp) / "scenarios" / nsid)
            meta_p = pathlib.Path(tmp) / "scenarios" / nsid / "scenario.json"
            meta = json.loads(meta_p.read_text()); meta["id"] = nsid; meta_p.write_text(json.dumps(meta))
            return nsid
        def relaxed(r):
            return {"stage2": any("pins treated as targets" in n for n in r["notes"]),
                    "stage3": any("maximum hold time" in n for n in r["notes"]),
                    "capacity": any(n.startswith("⚠ capacity") for n in r["notes"])}
        def solve(stage):
            prev = m.store.read_result(sid, "published")
            snap = clone() if RECHECK and stage != "initial" else None
            j = m.store.add_job(sid, "operational", {"time_limit": TL, "warm_start": mode if mode in ("aware", "naive", "none") else "aware"})
            t0 = time.time(); run_job_isolated(tmp, j["id"]); wall = time.time() - t0
            j = m.store.job(j["id"])
            if j["status"] != "done":
                out["problems"].append(f"{stage}: no plan: {str(j.get('error'))[:200]}")
                out["solves"].append({"stage": stage, "ok": False, "wall_s": round(wall, 1)}); return None
            r = m.store.read_result(sid, "operational")
            warned = {n[2:].split(":")[0] for n in r["notes"] if n.startswith("⚠")}
            bad = [v for v in r.get("violations", []) if not ("hold" in v and v.split(":")[0] in warned)
                   and not ("overlap" in v and any(o in v for o in warned))]  # reported vessel conflict
            if bad:
                out["problems"].append(f"{stage}: rule check {bad[:3]}")
                import shutil; shutil.copytree(f"{tmp}/scenarios/{sid}", f"{tmp}/violation_{stage}")
            rec = {"stage": stage, "ok": True, "wall_s": round(wall, 1), "objective": r.get("objective"),
                   "bound": r.get("bound"), "status": r["status"], "rule_based": r.get("rule_based"),
                   "late": sum(1 for b in r["batches"] if b["late"]),
                   "tard_h": sum(b.get("tardiness_h") or 0 for b in r["batches"]),
                   "max_late_h": max([b.get("tardiness_h") or 0 for b in r["batches"]] or [0]),
                   "stage2": any("pins treated as targets" in n for n in r["notes"]),
                   "stage3": any("maximum hold time" in n for n in r["notes"]),
                   "capacity": any(n.startswith("⚠ capacity") for n in r["notes"]),
                   "restarted": any("stopped unexpectedly" in n for n in r["notes"]),
                   "stages": r.get("stages")}
            rx = relaxed(r)
            # a relaxation is proven necessary when every stage it skipped was proven infeasible
            skipped = (r.get("stages") or [])[:-1]
            proven = not rx["capacity"] and all(st == "INFEASIBLE" for _, st in skipped)
            if snap and any(rx.values()):
                rec["proven"] = proven
                if not proven:
                    j2 = m.store.add_job(snap, "operational", {"time_limit": RECHECK, "warm_start": "aware"})
                    t1 = time.time(); run_job_isolated(tmp, j2["id"]); w2 = time.time() - t1
                    j2 = m.store.job(j2["id"])
                    if j2["status"] == "done":
                        r2 = m.store.read_result(snap, "operational")
                        rec["recheck"] = {"tl": RECHECK, "wall_s": round(w2, 1), "stages": r2.get("stages"), **relaxed(r2),
                                          "tard_h": sum(b.get("tardiness_h") or 0 for b in r2["batches"])}
                    else:
                        rec["recheck"] = {"tl": RECHECK, "ok": False}
            if prev:  # stability against the published plan: fills not yet started that moved
                now = r.get("now") or ""
                old = {b["order_no"]: b for b in prev["batches"]}
                moved, shift, lines = 0, 0.0, 0
                for b in r["batches"]:
                    o = old.get(b["order_no"])
                    if not o or not o.get("fill_start") or not b.get("fill_start") or o["fill_start"] <= now:
                        continue
                    dh = abs((datetime.fromisoformat(b["fill_start"]) - datetime.fromisoformat(o["fill_start"])).total_seconds()) / 3600
                    if dh > 0: moved += 1; shift += dh
                    if o.get("line_id") != b.get("line_id"): lines += 1
                rec.update(moved=moved, mean_shift_h=round(shift / moved, 1) if moved else 0, line_changes=lines,
                           compared=sum(1 for b in r["batches"] if b["order_no"] in old))
            out["solves"].append(rec); return r
        if solve("initial"):
            c.post(f"/api/scenarios/{sid}/publish", json={"comment": "ab"})
            for day in range(1, 5):
                simulate_sap(m.store, sid, 1)
                if not solve(f"day{day}"): break
                c.post(f"/api/scenarios/{sid}/publish", json={"comment": "ab"})
    except Exception:
        out["problems"].append("setup: " + traceback.format_exc()[-500:])
    if out["problems"]:
        out["kept"] = tmp  # case data kept for replay
    else:
        import shutil; shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(out), flush=True)


if __name__ == "__main__":  # worker processes (spawn) import this module; only the parent runs a case
    main()

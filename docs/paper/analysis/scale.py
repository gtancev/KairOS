"""Size and time-limit experiment (requirements R5, R6): first plans of the base plant for windows of
different length, i.e. different numbers of batches planned at once, and different solver time limits.
Prints one JSON line per seed.

Usage: python scale.py SEED

Each window length gets its own generated order book (process orders are opened for the whole window);
each time limit solves a fresh copy of the same scenario, so no solve starts from another's plan.
"""
import hashlib, importlib, json, os, pathlib, shutil, sys, tempfile, time, traceback, uuid

GRID = [(21, 60), (42, 10), (42, 30), (42, 60), (42, 300), (84, 60), (126, 60), (126, 300)]


def main():
    seed = int(sys.argv[1])
    _n = [0]

    def _uuid4():
        _n[0] += 1
        return uuid.UUID(hashlib.md5(f"scale-{seed}-{_n[0]}".encode()).hexdigest())
    uuid.uuid4 = _uuid4
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    sys.path.insert(0, root)
    tmp = tempfile.mkdtemp(prefix=f"scale{seed}", dir=os.environ.get("SWEEP_DIR"))
    os.environ.update(APP_DATA=tmp, AUTH_ENABLED="0", S4_MOCK="0")
    import server.main as m
    import kairos.data as kd
    from kairos.synthetic import generate
    from server.jobs import run_job_isolated
    out = {"seed": seed, "problems": [], "runs": []}
    try:
        m = importlib.reload(m)
        base = {}
        for days in sorted({h for h, _ in GRID}):
            kd.DEFAULT_PARAMS["horizon_days"] = days  # the generator opens process orders for this window
            sid = m.store.create(f"scale{days}")["id"]
            d = pathlib.Path(m.store.data_dir(sid))
            generate(d, "2026-12", 24, seed=seed)
            P = json.loads((d / "params.json").read_text()) if (d / "params.json").exists() else {}
            P["horizon_days"] = days
            (d / "params.json").write_text(json.dumps(P, indent=2))
            base[days] = sid
        kd.DEFAULT_PARAMS["horizon_days"] = 42
        for days, tl in GRID:
            nsid = uuid.uuid4().hex[:10]
            src = pathlib.Path(tmp) / "scenarios" / base[days]
            shutil.copytree(src, pathlib.Path(tmp) / "scenarios" / nsid)
            mp = pathlib.Path(tmp) / "scenarios" / nsid / "scenario.json"
            meta = json.loads(mp.read_text()); meta["id"] = nsid; mp.write_text(json.dumps(meta))
            j = m.store.add_job(nsid, "operational", {"time_limit": tl})
            t0 = time.time(); run_job_isolated(tmp, j["id"]); wall = time.time() - t0
            j = m.store.job(j["id"])
            rec = {"days": days, "tl": tl, "wall_s": round(wall, 1)}
            if j["status"] != "done":
                rec.update(ok=False, error=str(j.get("error"))[:200])
            else:
                r = m.store.read_result(nsid, "operational")
                rec.update(ok=True, batches=len(r["batches"]), status=r["status"], objective=r.get("objective"),
                           bound=r.get("bound"), rule_based=r.get("rule_based"),
                           violations=len(r.get("violations", [])),
                           warnings=sum(1 for n in r["notes"] if n.startswith("⚠")),
                           late=sum(1 for b in r["batches"] if b["late"]),
                           tard_h=sum(b.get("tardiness_h") or 0 for b in r["batches"]))
            out["runs"].append(rec)
    except Exception:
        out["problems"].append("setup: " + traceback.format_exc()[-600:])
    if not out["problems"]:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        out["kept"] = tmp
    print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()

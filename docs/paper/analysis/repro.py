"""Reproducibility experiment (requirement R10): the first plan of the base plant (42-day window) is solved
twice under CP-SAT's deterministic time limit and twice under the wall-clock limit of the evaluation, each
time from a fresh copy of the same scenario. Prints one JSON line per seed with a fingerprint of every plan
(line, units and step times of each batch), so identical plans can be told apart from equally good ones.

Usage: python repro.py SEED [DET_TIME]
"""
import hashlib, importlib, json, os, pathlib, shutil, sys, tempfile, time, traceback, uuid

RUNS = [r for r in [("det", 1), ("det", 2), ("wall", 1), ("wall", 2)]
        if r[0] in os.environ.get("REPRO_KINDS", "det wall").split()]


def fingerprint(r):
    rows = sorted(json.dumps({k: v for k, v in b.items() if k not in ("late",)}, sort_keys=True, default=str)
                  for b in r["batches"])
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()[:16]


def main():
    seed = int(sys.argv[1])
    det = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
    _n = [0]

    def _uuid4():
        _n[0] += 1
        return uuid.UUID(hashlib.md5(f"repro-{seed}-{_n[0]}".encode()).hexdigest())
    uuid.uuid4 = _uuid4
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    sys.path.insert(0, root)
    tmp = tempfile.mkdtemp(prefix=f"repro{seed}", dir=os.environ.get("SWEEP_DIR"))
    os.environ.update(APP_DATA=tmp, AUTH_ENABLED="0", S4_MOCK="0")
    import server.main as m
    from kairos.synthetic import generate
    from server.jobs import run_job_isolated
    out = {"seed": seed, "det_time": det, "problems": [], "runs": []}
    try:
        m = importlib.reload(m)
        base = m.store.create("repro")["id"]
        generate(pathlib.Path(m.store.data_dir(base)), "2026-12", 24, seed=seed)
        for kind, rep in RUNS:
            nsid = uuid.uuid4().hex[:10]
            shutil.copytree(pathlib.Path(tmp) / "scenarios" / base, pathlib.Path(tmp) / "scenarios" / nsid)
            mp = pathlib.Path(tmp) / "scenarios" / nsid / "scenario.json"
            meta = json.loads(mp.read_text()); meta["id"] = nsid; mp.write_text(json.dumps(meta))
            params = {"time_limit": 60} if kind == "wall" else {"time_limit": 60, "det_time": det}
            j = m.store.add_job(nsid, "operational", params)
            t0 = time.time(); run_job_isolated(tmp, j["id"]); wall = time.time() - t0
            j = m.store.job(j["id"])
            rec = {"kind": kind, "rep": rep, "wall_s": round(wall, 1)}
            if j["status"] != "done":
                rec.update(ok=False, error=str(j.get("error"))[:200])
            else:
                r = m.store.read_result(nsid, "operational")
                if os.environ.get("REPRO_DUMP"):
                    pathlib.Path(os.environ["REPRO_DUMP"], f"{seed}-{kind}{rep}.json").write_text(json.dumps(r, default=str))
                rec.update(ok=True, batches=len(r["batches"]), status=r["status"], objective=r.get("objective"),
                           violations=len(r.get("violations", [])),
                           tard_h=sum(b.get("tardiness_h") or 0 for b in r["batches"]), plan=fingerprint(r))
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

"""Robustness: not only the demo dataset (seed 42), but datasets from other seeds and stress variants
(less equipment, tighter hold times, longer cleanings, stale master data), each scheduled, published and
rolled forward over simulated SAP days with random shop-floor delays.

Every run must give a plan; the independent rule check may only report hold times that a reported delay
already broke (and the plan warns about); every screen's API must answer.

One quick case runs with the normal suite; the full sweep with `pytest --robust` (about 30 minutes)."""
import csv
import importlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kairos.synthetic import generate

ENDPOINTS = ("", "/orders", "/kpis", "/stock", "/board", "/dispatch", "/alerts", "/history", "/dashboard",
             "/results/operational", "/outbox")


def _rows(p):
    with open(p) as f:
        return list(csv.DictReader(f))


def _write(p, rows, header):
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, header)
        w.writeheader()
        w.writerows(rows)


def mutate(d: Path, variant: str) -> None:
    """Stress variants of a generated dataset."""
    units, mx = _rows(d / "units.csv"), _rows(d / "equipment_matrix.csv")
    pfile = d / "params.json"
    P = json.loads(pfile.read_text()) if pfile.exists() else {}

    def keep(pred, prune=True):
        nonlocal units, mx
        units = [u for u in units if pred(u)]
        if prune:
            ids = {u["unit_id"] for u in units}
            mx = [r for r in mx if r["unit"] in ids]

    if variant == "one_vessel":
        keep(lambda u: u["pool"] != "VESSEL" or u["unit_id"] == "V1")
    elif variant == "no_recv":  # no storage vessels: the bulk stays in the compounding vessel
        keep(lambda u: u["pool"] != "RECV")
    elif variant == "one_recv":
        keep(lambda u: u["pool"] != "RECV" or u["unit_id"] == "R1")
    elif variant == "stale_matrix":  # units removed outside the tool, the matrix still names them
        keep(lambda u: u["unit_id"] not in ("V2", "R2"), prune=False)
    elif variant == "no_matrix":
        mx = []
    elif variant == "tight_holds":
        P.update(max_thaw_to_dispense_h=8, max_dispense_to_compound_h=4, max_compound_to_filter_h=2,
                 max_filter_to_fill_end_h=12, max_fill_to_lyo_h=1)
    elif variant == "long_cleaning":
        P.update(vessel_clean_h=16, thaw_clean_h=8)
    elif variant == "one_thaw":  # far too little capacity for the order book
        keep(lambda u: u["pool"] != "THAW" or u["unit_id"] == "TH1")
    _write(d / "units.csv", units, ["unit_id", "pool", "work_center", "name"])
    _write(d / "equipment_matrix.csv", mx, ["material", "unit"])
    pfile.write_text(json.dumps(P, indent=2))


def run_case(tmp_path, monkeypatch, seed: int, variant: str, days: int, time_limit: int = 15) -> list:
    """Schedule, publish, then `days` simulated SAP days with a new plan each; returns the problems."""
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "0")
    monkeypatch.setenv("S4_MOCK", "0")
    import server.main as m
    from server.jobs import run_job
    from server.rolling import simulate_sap

    m = importlib.reload(m)
    c = TestClient(m.app)
    sid = m.store.create("robust")["id"]
    d = Path(m.store.data_dir(sid))
    generate(d, "2026-12", 24, seed=seed)
    mutate(d, variant)
    problems = []

    def solve(stage):
        j = m.store.add_job(sid, "operational", {"time_limit": time_limit})
        run_job(str(tmp_path), j["id"])
        j = m.store.job(j["id"])
        if j["status"] != "done":
            problems.append(f"{stage}: no plan: {j.get('error')}")
            return False
        r = m.store.read_result(sid, "operational")
        warned = {n[2:].split(":")[0] for n in r["notes"] if n.startswith("⚠")}
        bad = [v for v in r.get("violations", []) if not ("hold" in v and v.split(":")[0] in warned)]
        if bad:
            problems.append(f"{stage}: rule check: {bad[:5]}")
        return True

    def screens(stage):
        for ep in ENDPOINTS + (("/published",) if stage != "initial" else ()):
            resp = c.get(f"/api/scenarios/{sid}{ep}")
            if resp.status_code != 200:
                problems.append(f"{stage}: GET {ep or '/'} -> {resp.status_code} {resp.text[:200]}")

    if solve("initial"):
        screens("initial")
        c.post(f"/api/scenarios/{sid}/publish", json={"comment": "robustness"})
        for day in range(1, days + 1):
            simulate_sap(m.store, sid, 1)
            if not solve(f"day {day}"):
                break
            screens(f"day {day}")
            c.post(f"/api/scenarios/{sid}/publish", json={"comment": "robustness"})
    return problems


def test_quick_other_seed(tmp_path, monkeypatch):
    """A dataset other than the demo one, rolled forward two days."""
    assert run_case(tmp_path, monkeypatch, seed=5, variant="base", days=2) == []


SWEEP = [(s, "base") for s in (1, 2, 3, 4, 6, 7, 8, 9, 10, 11)] + [
    (s, v) for v in ("one_vessel", "no_recv", "one_recv", "stale_matrix", "no_matrix", "tight_holds",
                     "long_cleaning", "one_thaw") for s in (3, 8)]


@pytest.mark.robust
@pytest.mark.parametrize("seed,variant", SWEEP)
def test_sweep(tmp_path, monkeypatch, seed, variant):
    assert run_case(tmp_path, monkeypatch, seed=seed, variant=variant, days=4) == []

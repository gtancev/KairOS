"""The shop-floor simulator never confirms two operations on one work centre at the same time.

Fixture: a state from the robustness evaluation (seed 3, one compounding vessel, before simulated day 3)
in which the simulator used to confirm two compoundings running on vessel V1 at once. Batches are
visited in planned order; a batch that had compounded earlier freed the vessel again after a later
batch had occupied it, and the plan then had to treat both occupancies as facts (no feasible plan)."""
import csv
import tarfile
from collections import defaultdict
from pathlib import Path

from server.rolling import simulate_sap
from server.store import Store

FIXTURE = Path(__file__).parent / "fixtures" / "sim_vessel_overlap.tar.gz"


def _store(tmp_path):
    with tarfile.open(FIXTURE) as t:
        t.extractall(tmp_path / "scenarios", filter="data")
    (tmp_path / "scenarios" / "sim_overlap").rename(tmp_path / "scenarios" / "simoverlap")
    return Store(tmp_path), "simoverlap"


def _overlaps(path, since="2026-11-25"):
    """Pairs of confirmed operations that overlap on the same work centre (running ones end never)."""
    by_wc = defaultdict(list)
    for r in csv.DictReader(open(path)):
        if r["actual_start"] and r["actual_start"] >= since:
            end = r["actual_end"] or "9999-12-31T00:00"
            by_wc[r["work_center"]].append((r["actual_start"], end, r["order_no"], r["operation"]))
    bad = []
    for wc, ops in by_wc.items():
        ops.sort()
        for a, b in zip(ops, ops[1:]):
            if b[0] < a[1]:
                bad.append((wc, a, b))
    return bad


def test_no_two_operations_on_one_work_centre(tmp_path):
    store, sid = _store(tmp_path)
    assert not _overlaps(store.data_dir(sid) / "confirmations.csv")  # the state before is consistent
    simulate_sap(store, sid, 1)
    assert _overlaps(store.data_dir(sid) / "confirmations.csv") == []


def test_contradictory_vessel_confirmations_still_give_a_plan(tmp_path):
    """Two batches confirmed on one compounding vessel at once (as the faulty simulator produced them, and
    as late postings or corrections in SAP can): the last stage plans anyway and reports the conflict."""
    with tarfile.open(Path(__file__).parent / "fixtures" / "vessel_conflict.tar.gz") as t:
        t.extractall(tmp_path / "scenarios", filter="data")
    (tmp_path / "scenarios" / "vessel_conflict").rename(tmp_path / "scenarios" / "vesselconflict")
    from server.jobs import run_job
    store = Store(tmp_path)
    j = store.add_job("vesselconflict", "operational", {"time_limit": 20})
    run_job(str(tmp_path), j["id"])
    assert store.job(j["id"])["status"] == "done", store.job(j["id"]).get("error")
    r = store.read_result("vesselconflict", "operational")
    assert any("compounding vessel V1 is confirmed for this batch while another batch occupies it" in n
               for n in r["notes"])


def test_minute_confirmations_are_rounded_to_the_safe_side(tmp_path):
    """SAP times have minutes, plans whole hours. A compounding confirmed as started at hh:29 is placed from the
    next full hour on (rounding to the nearest hour would place it 29 minutes before it began, and free its
    vessel too early), and the bioburden hold that its mixing starts ends at the exact time plus the limit,
    rounded down."""
    from datetime import datetime, timedelta
    from server.jobs import run_job
    store, sid = _store(tmp_path)
    simulate_sap(store, sid, 1)
    data = store.data_dir(sid)
    conf = data / "confirmations.csv"
    rows = list(csv.DictReader(open(conf)))
    target = next(r for r in rows if r["operation"] == "0030" and r["actual_start"] and not r["actual_end"])
    start = datetime.fromisoformat(target["actual_start"]).replace(minute=29)
    target["actual_start"] = start.isoformat(timespec="minutes")
    with open(conf, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    j = store.add_job(sid, "operational", {"time_limit": 15})
    run_job(str(tmp_path), j["id"])
    assert store.job(j["id"])["status"] == "done", store.job(j["id"]).get("error")
    r = store.read_result(sid, "operational")
    b = next(x for x in r["batches"] if x["order_no"] == target["order_no"])
    steps = {s["step"]: s for s in b["steps"]}
    assert datetime.fromisoformat(steps["compounding"]["start"]) >= start
    mat = next(m for m in csv.DictReader(open(data / "materials.csv")) if m["material"] == b["material"])
    prod = next(p for p in csv.DictReader(open(data / "products.csv")) if p["product_id"] == mat["product_id"])
    P = store.get(sid)  # params live in the dataset; the defaults apply here
    from kairos.data import load_dataset
    ds = load_dataset(data)
    mix_end = start + timedelta(hours=int(prod["compounding_h"]))
    deadline = (mix_end + timedelta(hours=int(ds.params["max_compound_to_filter_h"]))).replace(minute=0)
    filt_end = datetime.fromisoformat(steps["compounding"]["end"])  # compounding = mixing + filtration
    assert filt_end - timedelta(hours=int(ds.params["filtration_h"])) <= deadline

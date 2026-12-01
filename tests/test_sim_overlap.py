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

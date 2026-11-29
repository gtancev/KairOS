"""Overdue orders box: open orders past their SAP due date, with progress and missing confirmations."""
from datetime import datetime

from pharmasched.data import load_dataset
from server.dashboard import _overdue


def test_overdue_summary():
    ds = load_dataset("data")
    mat = next(iter(ds.materials))
    st = lambda step, a, z: {"step": step, "resource": "X", "start": a, "end": z}
    orders = {
        "1": {"order_no": "1", "material": mat, "due": "2026-12-10", "status": "REL"},   # in process
        "2": {"order_no": "2", "material": mat, "due": "2026-12-11", "status": "PCNF"},  # packed per plan
        "3": {"order_no": "3", "material": mat, "due": "2026-12-12", "status": "CRTD"},  # not schedulable
        "4": {"order_no": "4", "material": mat, "due": "2026-12-20", "status": "REL"},   # not overdue
        "5": {"order_no": "5", "material": mat, "due": "2026-12-09", "status": "REL", "rejected": True},
    }
    batches = {
        "1": {"steps": [st("thaw", "2026-12-14T00:00", "2026-12-15T12:00"), st("packaging", "2026-12-18T00:00", "2026-12-18T05:00")],
              "packed": "2026-12-18T05:00", "tardiness_h": 173},
        "2": {"steps": [st("thaw", "2026-12-01T00:00", "2026-12-02T12:00"), st("packaging", "2026-12-09T00:00", "2026-12-09T05:00")],
              "packed": "2026-12-09T05:00", "tardiness_h": 0},
    }
    r = _overdue(ds, orders, batches, [{"order_no": "3", "reason": "no line"}], datetime(2026, 12, 16, 8))
    by = {o["order_no"]: o for o in r["orders"]}
    assert set(by) == {"1", "2", "3", "5"} and r["count"] == 4
    assert [o["order_no"] for o in r["orders"]][0] == "5"  # oldest first
    assert by["1"]["progress"] == "after thaw" and by["1"]["steps_done"] == 1 and by["1"]["late_days"] == 7.2
    assert by["2"]["progress"] == "packed per plan" and "CNF" in by["2"]["note"] and r["unconfirmed"] == 1
    assert by["3"]["note"] == "not schedulable: no line" and by["5"]["note"].startswith("rejected")
    assert by["1"]["overdue_days"] == 5.3  # end of 10.12. -> 16.12. 08:00

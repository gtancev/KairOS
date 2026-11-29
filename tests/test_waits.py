"""Equipment waits: a step that starts later because its unit was occupied the whole time by another batch."""
from datetime import datetime, timedelta

from kairos.data import load_dataset
from server.serialize import mark_equipment_waits


def _b(no, steps):
    return {"order_no": no, "steps": [{"step": s, "resource": r, "start": a, "end": z} for s, r, a, z in steps]}


def test_mark_equipment_waits():
    ds = load_dataset("data")
    iso = lambda h: (datetime(2026, 12, 1) + timedelta(hours=h)).isoformat(timespec="minutes")
    other = _b("X", [("compounding", "V1", "2026-12-01T00:00", "2026-12-01T03:00"),
                     ("vessel hold", "V1", "2026-12-01T03:00", "2026-12-01T06:00"),
                     ("vessel cleaning", "V1", "2026-12-01T06:00", "2026-12-01T10:00")])
    # compounding on V1 waits from 02:00 (dispensing done) until 10:00: V1 busy all the time (use, hold, cleaning)
    waits_for_vessel = _b("A", [("dispensing", "DB1", "2026-12-01T00:00", "2026-12-01T02:00"),
                                ("compounding", "V1", "2026-12-01T10:00", "2026-12-01T13:00")])
    # a gap with the unit free most of the time is not a wait for equipment (hold time, plan's choice)
    free_gap = _b("B", [("dispensing", "DB1", "2026-12-03T00:00", "2026-12-03T02:00"),
                        ("compounding", "V2", "2026-12-03T09:00", "2026-12-03T12:00")])
    batches = [other, waits_for_vessel, free_gap]
    mark_equipment_waits(ds, batches, [], iso)
    assert waits_for_vessel["waits"] == [{"index": 1, "step": "compounding", "h": 8, "unit": ds.label("V1"),
                                          "by": "X", "what": "vessel cleaning"}]
    assert free_gap["waits"] == [] and other["waits"] == []
    assert ds.label("V1") == "Compounding vessel 1" and ds.label("L1") == "Vial line 1 (legacy)"

"""Follow real time: the planning time is the clock (full hour, plant time) and the schedule is rebuilt hourly."""
import importlib
from datetime import datetime

from fastapi.testclient import TestClient


def test_follow_real_time(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "0")
    monkeypatch.setenv("PLANT_TZ", "Europe/Zurich")
    import server.main as m
    m = importlib.reload(m)
    c = TestClient(m.app)
    sid = m.store.create("clock")["id"]
    submitted = []

    def fake_submit(s, kind, params, by=None):
        job = m.store.add_job(s, kind, {**params, "by": by})
        submitted.append(job)
        return job
    monkeypatch.setattr(m, "submit", fake_submit)

    fixed = m.store.get(sid)["now"]
    meta = c.patch(f"/api/scenarios/{sid}/settings", json={"follow_real_time": True}).json()
    from server.store import clock_now
    assert meta["follow_real_time"] and meta["now"] == clock_now().isoformat(timespec="minutes")
    assert meta["now"].endswith(":00") and meta["now"] != fixed
    # switching on reschedules at once, from the real time; no second solve while one is queued
    assert len(submitted) == 1 and submitted[0]["params"]["trigger"] == "clock"
    assert m.clock_tick() == []
    # a failed clock solve is not retried every minute
    m.store.set_job(submitted[0]["id"], status="failed", error="no feasible schedule")
    assert m.clock_tick() == []
    # once the schedule is from this hour there is nothing to do, even after the failure is old
    m.store.set_job(submitted[0]["id"], status="done", error=None)
    m.store.write_result(sid, "operational", {"now": meta["now"], "batches": []})
    assert m.clock_tick() == []
    # demo days need a fixed planning time
    assert c.post(f"/api/scenarios/{sid}/simulate", json={"days": 1}).status_code == 409
    # a planning time set by hand stops following the clock
    meta = c.patch(f"/api/scenarios/{sid}/settings", json={"now": "2026-12-03T06:00"}).json()
    assert not meta["follow_real_time"] and meta["now"] == "2026-12-03T06:00"
    assert m.clock_tick() == []

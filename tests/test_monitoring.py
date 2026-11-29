"""KPI history, component stock monitor and line board."""
import importlib

from fastapi.testclient import TestClient


def test_kpis_stock_and_board(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "0")
    import server.main as m
    from server.jobs import run_job

    m = importlib.reload(m)
    c = TestClient(m.app)
    sid = m.store.create("monitor")["id"]

    def solve(**p):
        j = m.store.add_job(sid, "operational", {"time_limit": 10, **p})
        run_job(str(tmp_path), j["id"])
        assert m.store.job(j["id"])["status"] == "done"

    assert c.get(f"/api/scenarios/{sid}/kpis").json()["current"] == {}
    solve()
    c.post(f"/api/scenarios/{sid}/publish", json={"comment": "ok"})
    m.store.set_now(sid, "2026-12-04T10:00")
    solve(trigger="day")

    # KPI history: one snapshot per scheduling run and publish
    k = c.get(f"/api/scenarios/{sid}/kpis").json()
    assert [h["trigger"] for h in k["history"]] == ["solve", "publish", "day"]
    cur = k["current"]
    assert 0 <= cur["on_time_share"] <= 1 and cur["late_orders"] >= 0 and cur["nervousness"] is not None
    assert cur["hold_margin_h"] >= 0  # no plan breaks a hold time
    assert {d["id"] for d in k["definitions"]} >= set(cur) and k["not_yet"]

    # stock: projected balance, QC pipeline, expiry, drug substance, blocked lots
    s = c.get(f"/api/scenarios/{sid}/stock").json()
    rows = {r["component"]: r for r in s["components"]}
    assert s["summary"]["short"] == 0  # the schedule waits for releases; nothing short for scheduled orders
    assert rows["ROD-1ML"]["status"] == "qc" and rows["ROD-1ML"]["needs_qc_from"]
    assert all(len(r["series"]) == len(s["components"][0]["series"]) for r in s["components"])
    assert any(p["component"] == "ROD-1ML" and p["first_order"] for p in s["pipeline"])
    exp = next(e for e in s["expiry"] if e["component"].startswith("LFT-"))
    assert exp["used_after_expiry"]  # the demo leaflet lot expires before orders use it
    assert len(s["drug_substance"]) == 10 and s["blocked"]

    # line board at the planning time
    b = c.get(f"/api/scenarios/{sid}/board").json()
    assert {l["line_id"] for l in b["lines"]} == {"L1", "L2", "L3", "L4"}
    assert all(0 <= l["campaign"]["count"] < l["campaign"]["size"] for l in b["lines"])
    assert b["wip"] and all(w["packed"] > b["now"] for w in b["wip"])
    for h in b["holds"]:
        assert h["planned_h"] <= h["limit_h"] + 1e-6 and (not h["active"] or h["start"] <= b["now"] < h["end"])
    busy = [u for g in b["equipment"] for u in g["units"] if u["state"] == "busy"]
    assert busy and all(u["order_no"] for u in busy)

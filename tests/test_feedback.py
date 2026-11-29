"""SAP confirmations in the schedule, dispatch lists and alerts."""
import importlib

from fastapi.testclient import TestClient


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "0")
    import server.main as m

    m = importlib.reload(m)
    return m, TestClient(m.app)


def test_confirmations_dispatch_alerts(tmp_path, monkeypatch):
    from server.jobs import run_job
    from server.rolling import simulate_sap

    m, c = _setup(tmp_path, monkeypatch)
    sid = m.store.create("feedback")["id"]

    def solve(**p):
        j = m.store.add_job(sid, "operational", {"time_limit": 15, **p})
        run_job(str(tmp_path), j["id"])
        job = m.store.job(j["id"])
        assert job["status"] == "done", job["error"]

    solve()
    # one year of produced batches from SAP confirmations
    h = c.get(f"/api/scenarios/{sid}/history").json()
    assert h["summary"]["produced"] > 150 and h["months"] and 0 < h["summary"]["on_time_share"] < 1
    o = h["orders"][0]
    assert o["packed"] and o["steps"] and all(st["end"] for st in o["steps"])
    assert all(x["packed"] >= h["since"] for x in h["orders"])
    c.post(f"/api/scenarios/{sid}/publish", json={"comment": "ok"})
    base = m.store.read_result(sid, "baseline")
    assert base and all(step not in ("vessel hold", "dryer turnaround") for b in base.values() for step in b)
    for _ in range(2):
        simulate_sap(m.store, sid, 1)
        solve(trigger="day")
        c.post(f"/api/scenarios/{sid}/publish", json={"comment": "ok"})

    # confirmations: no resource runs two operations at once, and the schedule keeps the actual times
    rows = m.store.read_table(sid, "confirmations")["rows"]
    assert rows
    k0 = c.get(f"/api/scenarios/{sid}/kpis").json()["current"]
    assert k0["actual_on_time"] is not None
    by_wc = {}
    for r in rows:
        by_wc.setdefault(r["work_center"], []).append(r)
    for rs in by_wc.values():
        rs.sort(key=lambda r: r["actual_start"])
        for a, b in zip(rs, rs[1:]):
            assert a["actual_end"] and a["actual_end"] <= b["actual_start"]
    r = m.store.read_result(sid, "operational")
    assert r["violations"] == [] or all("hold" in v for v in r["violations"])
    checked = 0
    for b in r["batches"]:
        for st in b["steps"]:
            a = b["actual"].get(st["step"])
            if a:
                checked += 1
                assert (a["end"] or a["start"]) == (st["end"] if a["end"] else st["start"])
    assert checked > 0

    # execution KPIs and plan vs actual
    k = c.get(f"/api/scenarios/{sid}/kpis").json()["current"]
    assert k["schedule_adherence"] is not None and k["not_started"] is not None
    adh = c.get(f"/api/scenarios/{sid}/dashboard").json()["adherence"]
    assert adh["available"] and adh["confirmed"] > 0

    # dispatch list: shifts with areas, materials to stage and hold-time deadlines
    d = c.get(f"/api/scenarios/{sid}/dispatch").json()
    assert [s["name"] for s in d["shifts"]] == ["Early", "Late", "Night"]
    tasks = [t for s in d["shifts"] for a in s["areas"] for t in a["tasks"]]
    assert tasks and any(t["deadline"] for t in tasks)
    thaw = next(t for t in tasks if t["step"] == "thaw")
    assert thaw["materials"] and thaw["materials"][0]["component"].startswith("DS-")
    assert c.get(f"/api/scenarios/{sid}/dispatch?date=2026-12-07").json()["date"] == "2026-12-07"
    assert c.get(f"/api/scenarios/{sid}/dispatch?date=bad").status_code == 400

    # alerts: the demo's expiring leaflet lot is critical; acknowledging moves it out of the counts
    al = c.get(f"/api/scenarios/{sid}/alerts").json()
    exp = next(a for a in al["alerts"] if a["id"].startswith("expiry|"))
    assert exp["severity"] == "critical"
    before = al["counts"]["critical"]
    al2 = c.post(f"/api/scenarios/{sid}/alerts/ack", json={"ids": [exp["id"]]}).json()
    assert al2["counts"]["critical"] == before - 1
    assert next(a for a in al2["alerts"] if a["id"] == exp["id"])["ack"]["by"] == "local"
    al3 = c.post(f"/api/scenarios/{sid}/alerts/ack", json={"ids": [exp["id"]], "undo": True}).json()
    assert al3["counts"]["critical"] == before


def test_confirmation_import_from_list_export(tmp_path, monkeypatch):
    """A COOIS confirmation list (German headings, date and time in one column) maps to the table."""
    import base64

    m, c = _setup(tmp_path, monkeypatch)
    sid = m.store.create("conf")["id"]
    csv_text = ("Auftrag;Vorgang;Arbeitsplatz;Ist-Start;Ist-Ende;Endrückmeldung\n"
                "1000001;10;THAW03;01.12.2026 02:00;03.12.2026 02:00;X\n"
                "1000001;20;DISP01;03.12.2026 03:00;;\n")
    p = c.post(f"/api/scenarios/{sid}/io/confirmations/preview",
               json={"filename": "coois.csv", "content_base64": base64.b64encode(csv_text.encode("cp1252")).decode(),
                     "mode": "replace"}).json()
    assert p["errors"] == [] and p["summary"]["added"] == 2, p
    added = {(r["order_no"], r["operation"]): r for r in p["added"]}
    assert added["1000001", "0010"]["actual_start"] == "2026-12-01T02:00"
    assert added["1000001", "0020"]["actual_end"] == ""

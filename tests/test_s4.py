"""S/4HANA connector against the built-in mock OData service."""
import importlib

from fastapi.testclient import TestClient


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "0")
    monkeypatch.setenv("S4_MOCK", "1")
    import server.main as m
    import server.mock_s4 as mock

    m = importlib.reload(m)
    mock.MOCK.reset()
    return m, mock.MOCK, TestClient(m.app)


def test_fetch_from_s4_into_preview(tmp_path, monkeypatch):
    m, mock, c = _app(tmp_path, monkeypatch)
    sid = m.store.create("s4")["id"]
    assert c.get("/api/s4/status").json()["mode"] == "mock"
    assert c.post("/api/s4/test").json()["ok"]

    # component lots: consumption, a usage decision, a new delivery and a used-up lot show up in the preview
    p = c.post(f"/api/scenarios/{sid}/s4/fetch/lots").json()
    assert p["errors"] == []
    s = p["summary"]
    assert s["added"] == 1 and s["changed"] >= 2 and s["removed"] == 1, s
    assert any(a["lot"] == "S4B0000001" and a["status"] == "UNRESTRICTED" for a in p["added"])
    assert any("status" in ch["fields"] and ch["fields"]["status"] == ["QUALITY", "UNRESTRICTED"] for ch in p["changed"])
    rows_before = len(c.get(f"/api/scenarios/{sid}/data/lots").json()["rows"])
    assert c.post(f"/api/scenarios/{sid}/io/previews/{p['id']}/apply").status_code == 200
    assert len(c.get(f"/api/scenarios/{sid}/data/lots").json()["rows"]) == rows_before  # +1 new, -1 used up
    # planned receipts (not in SAP stock yet) are kept
    assert any(r["status"] == "PLANNED" for r in c.get(f"/api/scenarios/{sid}/data/lots").json()["rows"])

    # finished-goods stock: two batches per material are summed
    p = c.post(f"/api/scenarios/{sid}/s4/fetch/inventory").json()
    assert p["errors"] == [] and p["summary"]["changed"] > 0 and p["summary"]["added"] == 0
    # production versions (work centre -> line) and BOM / demand with one deliberate change each
    assert c.post(f"/api/scenarios/{sid}/s4/fetch/production_versions").json()["summary"]["changed"] == 0
    bom = c.post(f"/api/scenarios/{sid}/s4/fetch/bom").json()
    assert bom["summary"]["changed"] == 1 and bom["summary"]["removed"] == 0
    dem = c.post(f"/api/scenarios/{sid}/s4/fetch/demand").json()
    assert dem["summary"]["changed"] == 1 and dem["summary"]["added"] == 0
    # process orders (status from the SAP flags; one order was released meanwhile) and firmed planned orders
    po = c.post(f"/api/scenarios/{sid}/s4/fetch/process_orders").json()
    assert po["errors"] == [] and po["summary"]["added"] == 0 and po["summary"]["removed"] == 0
    assert [ch["fields"]["status"] for ch in po["changed"]] == [["CRTD", "REL"]]
    pl = c.post(f"/api/scenarios/{sid}/s4/fetch/planned_orders").json()
    assert pl["errors"] == [] and pl["summary"]["changed"] == 0 and pl["summary"]["added"] == 0


def test_send_outbox_to_s4(tmp_path, monkeypatch):
    m, mock, c = _app(tmp_path, monkeypatch)
    sid = m.store.create("s4")["id"]
    head = {"ManufacturingOrder": "1000001", "Material": "51000111", "ProductionPlant": "1000",
            "to_ProcessOrderOperation": [{"ManufacturingOrderOperation": "0040", "WorkCenter": "FILV02"}]}
    m.store.save_outbox(sid, [
        {"id": "a", "kind": "CREATE", "order_no": "1000001", "status": "open", "payload": head},
        {"id": "b", "kind": "CHANGE", "order_no": "1000002", "status": "open", "payload": {**head, "ManufacturingOrder": "1000002"}},
        {"id": "c", "kind": "CANCEL", "order_no": "1000003", "status": "open", "payload": {"ManufacturingOrder": "1000003"}},
    ])  # the scheduler itself only queues CHANGE; the connector still supports all three
    c.post("/api/s4/test")
    mock.token = "rotated"  # the connector's token is now stale: it must fetch a new one and retry
    r = c.post(f"/api/scenarios/{sid}/s4/send").json()
    assert r["sent"] == 3 and r["failed"] == 0
    methods = [(x["_method"], x["_path"]) for x in mock.received]
    assert ("POST", "A_ProcessOrder_2") in methods
    assert ("PATCH", "A_ProcessOrder_2('1000002')") in methods
    cancel = next(x for x in mock.received if x["_path"] == "A_ProcessOrder_2('1000003')")
    assert cancel["MfgOrderIsToBeDeleted"] is True
    assert all(e["status"] == "exported" and e["exported_via"] == "S/4HANA" for e in m.store.outbox(sid))

    # a failure keeps the entry open with the error
    m.store.save_outbox(sid, [{"id": "d", "kind": "CHANGE", "order_no": "9", "status": "open", "payload": {"x": 1}}])
    r = c.post(f"/api/scenarios/{sid}/s4/send").json()
    assert r["failed"] == 1 and "no ManufacturingOrder" in r["entries"][0]["last_error"]
    assert r["entries"][0]["status"] == "open"

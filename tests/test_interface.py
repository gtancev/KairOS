"""SAP-ready interface: data ownership, file import with preview, outbox for process orders."""
import base64
import importlib
import json
from datetime import datetime, timedelta

from fastapi.testclient import TestClient


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "0")
    import server.main as m

    m = importlib.reload(m)
    return m, TestClient(m.app)  # no lifespan: no automatic baseline solve


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def test_ownership_and_sap_style_import(tmp_path, monkeypatch):
    m, c = _app(tmp_path, monkeypatch)
    sid = m.store.create("io")["id"]
    lots = c.get(f"/api/scenarios/{sid}/data/lots").json()
    comp = lots["rows"][0]["component"]

    # a table maintained in SAP cannot be edited in the screens
    assert c.put(f"/api/scenarios/{sid}/io/sources", json={"lots": "sap"}).json()["lots"] == "sap"
    r = c.put(f"/api/scenarios/{sid}/data/lots", json=lots)
    assert r.status_code == 409

    # ... but an SAP batch-stock extract (MCHB field names, German numbers, DD.MM.YYYY) can be imported
    extract = "MATNR;CHARG;CLABS;CINSM;CSPEM;VDATU\n" \
              f"{comp};C26X000001;1.200,5;0;0;15.11.2026\n" \
              f"{comp};C26X000002;0;800;0;20.01.2027\n" \
              f"{comp};C26X000003;0;0;50;01.12.2026\n"
    p = c.post(f"/api/scenarios/{sid}/io/lots/preview",
               json={"filename": "MCHB.csv", "content_base64": _b64(extract), "mode": "merge"}).json()
    assert p["errors"] == [] and p["summary"]["added"] == 3 and p["summary"]["removed"] == 0
    added = {a["lot"]: a for a in p["added"]}
    assert added["C26X000001"]["qty"] == "1200.5" and added["C26X000001"]["status"] == "UNRESTRICTED"
    assert added["C26X000002"]["status"] == "QUALITY" and added["C26X000002"]["release_date"] == "2027-01-20"
    assert added["C26X000003"]["status"] == "BLOCKED"
    assert c.post(f"/api/scenarios/{sid}/io/previews/{p['id']}/apply").status_code == 200
    rows = c.get(f"/api/scenarios/{sid}/data/lots").json()["rows"]
    assert len(rows) == len(lots["rows"]) + 3
    log = c.get(f"/api/scenarios/{sid}/io/log").json()
    assert log[0]["table"] == "lots" and log[0]["added"] == 3 and log[0]["source"] == "sap"

    # Excel round trip: download the template, upload it unchanged -> no changes
    x = c.get(f"/api/scenarios/{sid}/io/file/materials?fmt=xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    p = c.post(f"/api/scenarios/{sid}/io/materials/preview",
               json={"filename": "materials.xlsx", "content_base64": base64.b64encode(x.content).decode()}).json()
    assert p["errors"] == [] and p["summary"]["added"] == p["summary"]["changed"] == p["summary"]["removed"] == 0
    # a broken import is rejected in the preview (production version on a line that cannot fill it)
    bad = "material,prod_version,line_id,valid_from,valid_to\n51000111,0001,L4,2026-12-01,9999-12-31\n"
    p = c.post(f"/api/scenarios/{sid}/io/production_versions/preview",
               json={"filename": "pv.csv", "content_base64": _b64(bad), "mode": "merge"}).json()
    assert p["errors"] and c.post(f"/api/scenarios/{sid}/io/previews/{p['id']}/apply").status_code == 400
    assert c.get(f"/api/scenarios/{sid}/io/workbook").content[:2] == b"PK"


def test_outbox_after_publish(tmp_path, monkeypatch):
    from server.jobs import run_job

    m, c = _app(tmp_path, monkeypatch)
    sid = m.store.create("outbox")["id"]

    def job(kind, **params):
        j = m.store.add_job(sid, kind, params)
        run_job(str(tmp_path), j["id"])
        assert m.store.job(j["id"])["status"] == "done"

    job("operational", time_limit=10)
    out = c.post(f"/api/scenarios/{sid}/publish").json()
    n = len(m.store.read_result(sid, "operational")["batches"])
    assert out["outbox"]["added"] == n
    entries = c.get(f"/api/scenarios/{sid}/outbox").json()
    assert {e["kind"] for e in entries} == {"CHANGE"}  # schedule changes only: SAP owns the orders
    e = entries[0]
    assert e["status"] == "open" and e["material"]
    p = e["payload"]
    assert p["ManufacturingOrder"] == e["order_no"] and p["ProductionVersion"] and p["MfgOrderPlannedStartDate"]
    assert not {"Material", "MfgOrderPlannedTotalQty", "ManufacturingOrderType"} & set(p)
    ops = p["to_ProcessOrderOperation"]
    assert ops[0]["ManufacturingOrderOperation"] == "0010" and ops[0]["WorkCenter"].startswith("THAW")
    js = json.loads(c.get(f"/api/scenarios/{sid}/outbox/export?fmt=json").content)
    assert len(js["entries"]) == n
    csv_text = c.get(f"/api/scenarios/{sid}/outbox/export?fmt=csv").text
    assert csv_text.splitlines()[0].startswith("entry,kind,ManufacturingOrder,Material")
    c.post(f"/api/scenarios/{sid}/outbox/mark-exported", json={"ids": [x["id"] for x in entries]})
    # publishing again without changes adds nothing
    assert c.post(f"/api/scenarios/{sid}/publish").json()["outbox"]["added"] == 0
    # pin one order two days later: one CHANGE for it (others may move too); a rejected order sends nothing
    b = sorted(m.store.read_result(sid, "operational")["batches"], key=lambda b: b["fill_start"])[-1]
    later = (datetime.fromisoformat(b["fill_start"]) + timedelta(days=2)).isoformat(timespec="minutes")
    c.patch(f"/api/scenarios/{sid}/orders/{b['order_no']}", json={"pin_fill_start": later, "pin_line": b["line_id"]})
    victim = entries[0]["order_no"]
    assert c.post(f"/api/scenarios/{sid}/orders/{victim}/reject", json={"reason": "test"}).status_code == 200
    job("operational", time_limit=10)
    c.post(f"/api/scenarios/{sid}/publish")
    new = [x for x in c.get(f"/api/scenarios/{sid}/outbox").json() if x["status"] == "open"]
    assert b["order_no"] in {x["order_no"] for x in new} and victim not in {x["order_no"] for x in new}
    assert {x["kind"] for x in new} == {"CHANGE"}
    # the dashboard shows the rejected order for the planner
    d = c.get(f"/api/scenarios/{sid}/dashboard").json()
    assert victim in {r["order_no"] for r in d["disruptions"]["rejected"]}
    assert d["kpis"]["scheduled"] == n - 1 and d["capacity"]["rows"] and "at_risk" in d

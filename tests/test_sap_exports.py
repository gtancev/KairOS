"""Import of SAP transaction list exports (ALV headings in English / German)."""
import base64
import importlib
import io

import pandas as pd
from fastapi.testclient import TestClient


def _app(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "0")
    import server.main as m

    m = importlib.reload(m)
    return m, TestClient(m.app)


def _xlsx(rows: list) -> str:
    buf = io.BytesIO()
    pd.DataFrame(rows).to_excel(buf, index=False, header=False)
    return base64.b64encode(buf.getvalue()).decode()


def _prev(c, sid, table, name, b64, **kw):
    r = c.post(f"/api/scenarios/{sid}/io/{table}/preview", json={"filename": name, "content_base64": b64, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_mb52_english_excel_with_title_lines(tmp_path, monkeypatch):
    m, c = _app(tmp_path, monkeypatch)
    sid = m.store.create("x")["id"]
    rows = [
        ["Warehouse Stocks of Material", "", "", "", "", "", "", ""],
        ["", "", "", "", "", "", "", ""],
        ["Material", "Plnt", "SLoc", "Batch", "Unrestricted", "Value Unrestricted", "In Quality Insp.", "Blocked"],
        ["DS-P01", "1000", "0001", "C26A000001", "1.5", "45000", "0", "0"],
        ["DS-P01", "1000", "0002", "C26A000001", "0.5", "15000", "0", "0"],  # same batch, 2nd storage location
        ["DS-P01", "1000", "0001", "C26A000002", "0", "0", "3", "0.2"],     # quality + blocked part
        ["*", "", "", "", "5.2", "60000", "3", "0.2"],                       # total line
    ]
    p = _prev(c, sid, "lots", "MB52.xlsx", _xlsx(rows), mode="merge")
    assert p["errors"] == []
    assert any("MB52" in w for w in p["warnings"])
    added = {(a["lot"], a["status"]): a for a in p["added"]}
    assert added[("C26A000001", "UNRESTRICTED")]["qty"] == "2"  # 1.5 + 0.5 summed over storage locations
    assert added[("C26A000002", "QUALITY")]["qty"] == "3"
    assert added[("C26A000002-B", "BLOCKED")]["qty"] == "0.2"  # same batch in a second stock type
    assert "Value Unrestricted" in " ".join(p["warnings"])  # not mistaken for the stock column
    assert p["summary"]["added"] == 3


def test_mb52_german_csv_cp1252_finished_goods(tmp_path, monkeypatch):
    m, c = _app(tmp_path, monkeypatch)
    sid = m.store.create("x")["id"]
    mats = [r["material"] for r in c.get(f"/api/scenarios/{sid}/data/inventory").json()["rows"]][:2]
    text = ("Lagerbestände zum Material\n\n"
            "Material;Werk;Lagerort;Charge;Frei verwendbar;Qualitätsprüfung;Gesperrt\n"
            f"{mats[0]};1000;FG01;FG1;12.000;0;0\n{mats[0]};1000;FG02;FG2;3.500,5;0;0\n"
            f"{mats[1]};1000;FG01;FG3;7.000;0;0\nSumme;;;;22.500,5;0;0\n")
    b64 = base64.b64encode(text.encode("cp1252")).decode()
    p = _prev(c, sid, "inventory", "MB52.txt", b64, mode="merge")
    assert p["errors"] == [] and any("MB52" in w for w in p["warnings"])
    ch = {x["key"][0]: x["fields"] for x in p["changed"]}
    assert ch[mats[0]]["on_hand_units"][1] == "15500.5" and ch[mats[1]]["on_hand_units"][1] == "7000"


def test_c223_md63_and_saved_profile(tmp_path, monkeypatch):
    m, c = _app(tmp_path, monkeypatch)
    sid = m.store.create("x")["id"]
    # C223: production line as SAP work centre -> mapped to the tool's line
    c223 = "Material\tPlant\tProduction Version\tValid from\tValid to\tProduction line\n" \
           "51000111\t1000\t0001\t01.12.2026\t31.12.9999\tFILV01\n51000111\t1000\t0002\t01.12.2026\t31.12.9999\tFILV02\n"
    p = _prev(c, sid, "production_versions", "C223.txt", base64.b64encode(c223.encode()).decode(), mode="merge")
    assert p["errors"] == [] and any("C223" in w for w in p["warnings"])
    assert p["summary"]["added"] == 0  # same versions as the tool, lines recognised through their work centres
    # MD63: daily requirements summed into the month
    md63 = "Material;Plant;Req. date;Planned quantity\n51000111;1000;03.12.2026;10.000\n51000111;1000;17.12.2026;5.000\n"
    p = _prev(c, sid, "demand", "MD63.csv", base64.b64encode(md63.encode()).decode(), mode="merge")
    row = next(x for x in p["changed"] if x["key"] == ["51000111", "2026-12"])
    assert row["fields"]["demand_units"][1] == "15000"
    # an unknown heading: assigned by hand, saved as a profile, used automatically next time
    # German headings in Windows-1252 with only a few umlauts must still be read correctly
    de = "Lagerbestände\nMaterial;Charge;Frei verwendbar;Qualitätsprüfung\nDS-P01;Q1;0;2,5\n"
    p = _prev(c, sid, "lots", "de.txt", base64.b64encode(de.encode("cp1252")).decode(), mode="merge")
    assert p["added"][0]["status"] == "QUALITY" and p["added"][0]["qty"] == "2.5"
    odd = "Mat.;Lot;Frei verwendbar\nDS-P01;Z1;4\n"
    b64 = base64.b64encode(odd.encode()).decode()
    p = _prev(c, sid, "lots", "odd.csv", b64, mode="merge")
    assert any("key column(s) missing" in w for w in p["warnings"]) and p["summary"]["added"] == 0
    assert {"header": "Mat.", "column": None} in p["headers"]
    cmap = {"Mat.": "component", "Lot": "lot"}  # as the UI sends it: stock-type columns are not part of it
    p = _prev(c, sid, "lots", "odd.csv", b64, mode="merge", column_map=cmap)
    assert p["summary"]["added"] == 1
    assert c.post("/api/import-profiles", json={"name": "our MB52 layout", "table": "lots", "column_map": cmap}).status_code == 200
    p = _prev(c, sid, "lots", "odd.csv", b64, mode="merge")
    assert p["summary"]["added"] == 1 and any("our MB52 layout" in w for w in p["warnings"])


def test_checked_short_labels_are_recognised():
    """Short/heading texts confirmed in the data-dictionary check map to the right column."""
    from pharmasched.sapmap import normalize

    rows, _w, info = normalize("downtime", [{"Main WorkCtr": "FILV01", "Bas. start date": "01.03.2027",
                                             "Basic fin.": "29.03.2027", "Description": "Maintenance"}],
                               ["resource", "start", "end", "reason"])
    assert rows and rows[0]["end"].startswith("2027-03-29"), (rows, info)
    rows, _w, _i = normalize("demand", [{"Material": "51000001", "Reqmts dt.": "01.01.2027", "Planned quantity": "1.000"}],
                             ["material", "month", "demand_units"])
    assert rows and rows[0]["month"] == "2027-01", rows

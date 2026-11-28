import pytest

from server.store import Store, StoreError


def test_scenarios_and_validation(tmp_path):
    store = Store(tmp_path)
    base = store.create("Baseline")
    copy = store.create("What-if", copy_from=base["id"])
    assert [s["name"] for s in store.list()] == ["Baseline", "What-if"]

    units = store.read_table(copy["id"], "units")
    assert {"columns", "rows"} <= set(units)

    # adding a third freeze dryer is valid and bumps the data version
    rows = units["rows"] + [{"unit_id": "LY3", "pool": "LYO"}]
    meta = store.write_table(copy["id"], "units", {"columns": units["columns"], "rows": rows})
    assert meta["data_version"] > copy["data_version"]
    assert any(r["unit_id"] == "LY3" for r in store.read_table(copy["id"], "units")["rows"])
    # ... and does not touch the baseline
    assert not any(r["unit_id"] == "LY3" for r in store.read_table(base["id"], "units")["rows"])

    # removing every freeze dryer is rejected and leaves the data unchanged
    no_lyo = [r for r in rows if r["pool"] != "LYO"]
    with pytest.raises(StoreError, match="LYO"):
        store.write_table(copy["id"], "units", {"columns": units["columns"], "rows": no_lyo})
    assert any(r["pool"] == "LYO" for r in store.read_table(copy["id"], "units")["rows"])

    params = store.read_table(copy["id"], "params")
    params["campaign_size"] = 4
    store.write_table(copy["id"], "params", params)
    assert store.read_table(copy["id"], "params")["campaign_size"] == 4

    store.delete(copy["id"])
    assert [s["name"] for s in store.list()] == ["Baseline"]

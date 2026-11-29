"""Equipment eligibility: unit named in the SAP process order, else the equipment matrix, else the pool;
filtration moves the bulk from the compounding vessel into a storage vessel."""
from kairos.data import load_dataset
from server.jobs import run_job
from server.store import Store


def test_units_for_rules():
    ds = load_dataset("data")
    no = next(iter(ds.order_operations))
    mat = ds.material_of(no)
    # demo recipes name area work centres: the equipment matrix decides (two of three / two of four vessels)
    assert ds.units_for("VESSEL", no) == sorted(ds.equipment_matrix[mat, "VESSEL"]) and len(ds.units_for("VESSEL", no)) == 2
    assert ds.units_for("RECV", no) == sorted(ds.equipment_matrix[mat, "RECV"]) and len(ds.units_for("RECV", no)) == 2
    assert ds.units_for("THAW", no) == ds.units_in("THAW")                         # no matrix rows: the whole pool
    assert ds.units_for("VESSEL", "no-such-order") == ds.units_in("VESSEL")         # unknown order: the whole pool
    # a specific unit's work centre in the SAP order takes precedence, and a conflict with the matrix is visible
    outside = next(u for u in ds.units_in("VESSEL") if u not in ds.equipment_matrix[mat, "VESSEL"])
    ds.order_operations[no]["0030"] = ds.unit_work_center[outside]
    assert ds.units_for("VESSEL", no) == [outside] and ds.matrix_conflict("VESSEL", no) == outside
    ds.order_operations[no]["0030"] = "UNKNOWN"
    assert ds.units_for("VESSEL", no) == sorted(ds.equipment_matrix[mat, "VESSEL"])  # unknown work centre: matrix


def test_schedule_respects_matrix_and_filtration(tmp_path):
    st = Store(str(tmp_path))
    sid = st.create("vessels")["id"]
    j = st.add_job(sid, "operational", {"time_limit": 20})
    run_job(str(tmp_path), j["id"])
    assert st.job(j["id"])["status"] == "done"
    r = st.read_result(sid, "operational")
    ds = load_dataset(st.data_dir(sid))
    P = ds.params
    clean = P["vessel_clean_h"]
    from datetime import datetime, timedelta
    t = datetime.fromisoformat
    for b in r["batches"]:
        st_ = {s["step"]: s for s in b["steps"]}
        comp, filt, fill = st_["compounding"], st_["filtration"], st_["filling"]
        assert comp["resource"] in ds.units_for("VESSEL", b["order_no"]), b["order_no"]
        assert filt["resource"] in ds.units_for("RECV", b["order_no"]), b["order_no"]
        assert t(filt["start"]) >= t(comp["end"]) and t(fill["start"]) >= t(filt["end"])
        assert t(filt["end"]) - t(filt["start"]) == timedelta(hours=P["filtration_h"])
        assert t(filt["start"]) - t(comp["end"]) <= timedelta(hours=P["max_compound_to_filter_h"])
        assert t(fill["end"]) - t(filt["end"]) <= timedelta(hours=P["max_filter_to_fill_end_h"])
        # compounding vessel: waits until filtration has ended, then cleaning; storage vessel: until the fill has ended
        assert t(st_["vessel hold"]["end"]) == t(filt["end"]) and t(st_["storage hold"]["end"]) == t(fill["end"])
        cleanings = {s["resource"]: s for s in b["steps"] if s["step"] == "vessel cleaning"}
        assert t(cleanings[comp["resource"]]["start"]) == t(filt["end"])
        assert t(cleanings[comp["resource"]]["end"]) == t(filt["end"]) + timedelta(hours=clean)
        assert t(cleanings[filt["resource"]]["end"]) == t(fill["end"]) + timedelta(hours=clean)
    assert not r.get("violations")

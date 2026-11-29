"""Equipment named in the SAP process order (from the master recipe) is respected by the scheduler."""
from pharmasched.data import load_dataset
from server.jobs import run_job
from server.store import Store


def test_units_for_rules():
    ds = load_dataset("data")
    no = next(iter(ds.order_operations))
    ops = ds.order_operations[no]
    assert ops["0030"].startswith("COMP0") and len(ds.units_for("VESSEL", no)) == 1   # a vessel's work centre fixes it
    assert ds.units_for("THAW", no) == ds.units_in("THAW")                          # an area work centre leaves the choice
    assert ds.units_for("VESSEL", "no-such-order") == ds.units_in("VESSEL")          # no operation data: free choice
    ds.order_operations[no]["0030"] = "UNKNOWN"
    assert ds.units_for("VESSEL", no) == ds.units_in("VESSEL")                       # unknown work centre: free choice


def test_schedule_uses_the_sap_vessel(tmp_path):
    st = Store(str(tmp_path))
    sid = st.create("vessels")["id"]
    j = st.add_job(sid, "operational", {"time_limit": 20})
    run_job(str(tmp_path), j["id"])
    assert st.job(j["id"])["status"] == "done"
    r = st.read_result(sid, "operational")
    ds = load_dataset(st.data_dir(sid))
    fixed = 0
    for b in r["batches"]:
        comp = next(s for s in b["steps"] if s["step"] == "compounding")
        assert comp["resource"] in ds.units_for("VESSEL", b["order_no"]), b["order_no"]
        fixed += bool(comp.get("sap_unit"))
    assert fixed == len(r["batches"]) and not r.get("violations")

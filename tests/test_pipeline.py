from datetime import datetime

from kairos.data import load_dataset, month_start
from kairos.operational import Order, solve_operational
from kairos.synthetic import generate
from kairos.tactical import solve_tactical
from kairos.validate import validate


def test_end_to_end(tmp_path):
    generate(tmp_path, "2027-02", 6)
    ds = load_dataset(tmp_path)
    assert len(ds.materials) == 35
    assert {m.container for m in ds.materials.values()} == {"VIAL-2ML", "VIAL-5ML", "VIAL-10ML", "SYR-1ML", "SYR-2ML"}
    tr = solve_tactical(ds, time_limit_s=30)
    util = tr.utilization
    for r in util.itertuples():
        pool = "LINE" if r.resource in ds.lines else r.resource
        assert r.utilization <= ds.params["tactical_efficiency"][pool] + 1e-6
    # the schedule works on SAP process orders in the window from now (opening period)
    open_orders = [p for p in ds.process_orders if p.open]
    assert 25 <= len(open_orders) <= 60 and ds.planned_orders
    assert len(ds.process_orders) - len(open_orders) > 150  # one year of produced batches (history)
    line_of = {(m, v): l for m, lv in ds.prod_versions.items() for l, v in lv.items()}
    orders = [Order(p.order_no, p.material, line_of.get((p.material, p.prod_version)), due=p.due, status=p.status)
              for p in sorted(open_orders, key=lambda p: p.due)]
    res = solve_operational(ds, month_start("2027-02"), orders, time_limit_s=30, workers=4)
    # every order is either scheduled or reported as not schedulable (material shortage)
    assert len(res.batches) + len(res.unscheduled) == len(orders)
    assert len(res.batches) >= len(orders) - 3
    assert validate(ds, res) == []
    assert res.month_end_h - res.month_start_h == 24 * ds.params["horizon_days"]
    assert all(b["tardiness_h"] == max(0, b["end"] - b["due_h"]) for b in res.batches)


def test_validator_catches_violation(tmp_path):
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    mats = [m for m in ds.materials if ds.materials[m].fmt == "LYO"][:3]
    res = solve_operational(ds, datetime(2027, 2, 1), [(m, "L2") for m in mats], time_limit_s=10, workers=4)
    assert validate(ds, res) == []
    res.batches[0]["fill_e"] += 100  # break the bulk hold and the fill duration
    assert validate(ds, res)


def test_materials_pins_and_new_steps(tmp_path):
    from kairos.materials import reserve

    generate(tmp_path, "2026-12", 3)
    ds = load_dataset(tmp_path)
    syringe = next(m for m in ds.materials.values() if m.fmt == "PFS")
    vial = next(m for m in ds.materials.values() if m.fmt == "VIAL")
    orders = [Order("1000001", syringe.material, "L4"), Order("1000002", vial.material, "L2")]
    res_ = reserve(ds, "", [(o.order_no, o.material) for o in orders])
    # the plunger-rod lot of the synthetic data is released on 10 Dec: assembly must wait for it
    rod = next(it for it in res_["1000001"] if it["component"] == "ROD-1ML")
    assert rod["ready"] is not None
    r = solve_operational(ds, datetime(2026, 12, 1), orders, time_limit_s=10, workers=4, reservations=res_)
    assert validate(ds, r) == []
    b = {x["order_no"]: x for x in r.batches}
    assert "asm_s" in b["1000001"] and "pack_s" in b["1000001"] and "asm_s" not in b["1000002"]
    assert r.to_datetime(b["1000001"]["asm_s"]) >= rod["ready"]
    # pin the vial order on the legacy line, two days later, and a not-before on the syringe order
    want = r.to_datetime(b["1000002"]["fill_s"] + 48)
    orders[1].pin_line, orders[1].pin_fill_start = "L1", want
    orders[0].not_before = r.to_datetime(b["1000001"]["fill_s"] + 72)
    r2 = solve_operational(ds, datetime(2026, 12, 1), orders, time_limit_s=10, workers=4, reservations=res_,
                           hint={x["order_no"]: x for x in r.batches})
    b2 = {x["order_no"]: x for x in r2.batches}
    assert validate(ds, r2) == []
    assert b2["1000002"]["line_id"] == "L1" and r2.to_datetime(b2["1000002"]["fill_s"]) == want
    assert r2.to_datetime(b2["1000001"]["fill_s"]) >= orders[0].not_before


def test_container_changeovers(tmp_path):
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    by_c = {}
    for m in ds.materials.values():
        if m.fmt == "VIAL":
            by_c.setdefault(m.container, m)
    small, large = by_c["VIAL-2ML"], by_c["VIAL-10ML"]
    # larger lyophilised fills dry longer
    lyo = sorted((m for m in ds.materials.values() if m.fmt == "LYO" and m.product_id == "P07"), key=lambda m: m.container)
    assert lyo[0].lyo_cycle_h > lyo[1].lyo_cycle_h  # VIAL-10ML sorts before VIAL-5ML
    # three batches pinned to one line, alternating sizes: at least one changeover on the line and on inspection
    orders = [Order("1", small.material, "L2", pin_line="L2"), Order("2", large.material, "L2", pin_line="L2"),
              Order("3", small.material, "L2", pin_line="L2")]
    r = solve_operational(ds, datetime(2027, 2, 1), orders, time_limit_s=10, workers=4)
    assert validate(ds, r) == []
    cos = [e for e in r.line_events if e["kind"] == "changeover"]
    assert any(e["line_id"] == "L2" for e in cos) and any(e["line_id"] == "VIV1" for e in cos)
    seq = sorted(r.batches, key=lambda b: b["fill_s"])
    for a, b in zip(seq, seq[1:]):
        if a["container"] != b["container"]:
            assert b["fill_s"] >= a["fill_e"] + ds.lines["L2"].clean_h + ds.params["fill_changeover_h"]


def test_maintenance_and_media_fills(tmp_path):
    from datetime import timedelta

    generate(tmp_path, "2026-12", 24)
    ds = load_dataset(tmp_path)
    for lid in ds.lines:
        maint = [d for d in ds.downtime if d.resource == lid and d.kind == "MAINTENANCE"]
        mfs = ds.media_fills(lid)
        assert len(maint) == 4 and all(d.end - d.start == timedelta(days=28) for d in maint)  # twice a year
        assert len(mfs) == len(maint)
        for m in maint:  # each maintenance is followed by a media fill before production resumes
            mf = next(f for f in mfs if f.start >= m.end)
            assert mf.start - m.end < timedelta(days=15)
            assert mf.end - mf.start == timedelta(hours=ds.params["media_fill_h"])
    # the two vial lines (and the two syringe lines) are never in maintenance at the same time
    for a, b in (("L1", "L2"), ("L3", "L4")):
        ma = [d for d in ds.downtime if d.resource == a and d.kind == "MAINTENANCE"]
        mb = [d for d in ds.downtime if d.resource == b and d.kind == "MAINTENANCE"]
        assert not any(x.start < y.end and y.start < x.end for x in ma for y in mb)
    # L4's July maintenance runs into the summer shutdown: its media fill slips past the 190-day limit
    assert any(w.startswith("L4") for w in ds.media_fill_warnings())


def test_due_dates_set_the_sequence(tmp_path):
    """Two batches on one line: the one due earlier is filled first, whatever the order numbers say."""
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    vial = next(m for m in ds.materials.values() if m.fmt == "VIAL" and m.container == "VIAL-5ML")
    start = datetime(2027, 2, 1)
    late, early = datetime(2027, 2, 25), datetime(2027, 2, 9)
    orders = [Order("1000001", vial.material, "L2", pin_line="L2", due=late),
              Order("1000002", vial.material, "L2", pin_line="L2", due=early)]
    r = solve_operational(ds, start, orders, time_limit_s=10, workers=4)
    b = {x["order_no"]: x for x in r.batches}
    assert b["1000002"]["fill_s"] < b["1000001"]["fill_s"]
    assert validate(ds, r) == []


def test_inspection_changeover_after_finished_inspection(tmp_path):
    """A re-plan right after an inspection finished: the next batch on that machine with another container
    must wait for the changeover (the finished inspection is history, not part of the machine's sequence)."""
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    by_c = {}
    for m in ds.materials.values():
        if m.fmt == "VIAL":
            by_c.setdefault(m.container, m)
    orders = [Order("1", by_c["VIAL-2ML"].material, "L2", pin_line="L2"),
              Order("2", by_c["VIAL-10ML"].material, "L2", pin_line="L2")]
    start = datetime(2027, 2, 1)
    r = solve_operational(ds, start, orders, time_limit_s=10, workers=4)
    first, second = sorted(r.batches, key=lambda b: b["insp_e"])
    assert first["insp_unit"] == second["insp_unit"]
    # the second batch is ready for inspection long before the first one ends: only the changeover delays it
    now = r.to_datetime(first["insp_e"])
    r2 = solve_operational(ds, start, orders, time_limit_s=10, workers=4, now=now,
                           hint={b["order_no"]: b for b in r.batches})
    assert validate(ds, r2) == []
    b = {x["order_no"]: x for x in r2.batches}
    done, nxt = b[first["order_no"]], b[second["order_no"]]
    if nxt["insp_unit"] == done["insp_unit"]:
        assert nxt["insp_s"] >= done["insp_e"] + ds.params["inspection_changeover_h"]


def test_deterministic_limit_repeats_the_plan(tmp_path):
    """R10: under the deterministic time limit with one worker, the same input gives the same plan."""
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    mats = sorted(ds.materials)[:6]
    runs = [solve_operational(ds, datetime(2027, 2, 1), [(m, None) for m in mats], workers=1, det_time=3)
            for _ in range(2)]
    assert runs[0].batches == runs[1].batches and runs[0].objective == runs[1].objective


def test_optional_holds_after_filling(tmp_path):
    """Plants may limit the time from the end of the fill (or freeze drying) to inspection and from
    inspection to packaging; set, the plan keeps both and the rule check enforces them."""
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    ds.params["max_fill_to_inspect_h"] = 12
    ds.params["max_inspect_to_pack_h"] = 24
    mats = sorted(ds.materials)[:6]
    res = solve_operational(ds, datetime(2027, 2, 1), [(m, None) for m in mats], time_limit_s=20)
    assert validate(ds, res) == []
    for b in res.batches:
        mat = ds.materials[b["material"]]
        ready = b["lyo_s"] + mat.lyo_cycle_h if mat.is_lyo else b["fill_e"]
        assert b["insp_s"] - ready <= 12
        if "pack_s" in b:
            assert b["pack_s"] - b["insp_e"] <= 24
    b = res.batches[0]
    b["insp_s"] += 100
    b["insp_e"] += 100
    assert any("filling->inspection hold" in e for e in validate(ds, res))


def test_rule_based_plan_keeps_holds_after_filling(tmp_path):
    """The rule-based plan (warm start and fallback) keeps the optional holds after filling too."""
    from kairos.operational import _greedy
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    ds.params["max_fill_to_inspect_h"] = 2
    ds.params["max_inspect_to_pack_h"] = 10  # longer than any assembly step
    mats = [ds.materials[m] for m in sorted(ds.materials)[:12]]
    lines = [sorted(ds.prod_versions[m.material]) for m in mats]
    g = _greedy(ds, mats, lines, [{} for _ in mats], 0, 24 * 60, lambda r: [])
    assert g is not None and len(g) == len(mats)
    for i, pl in g.items():
        mat = mats[i]
        ready = pl["lyo_s"] + mat.lyo_cycle_h if mat.is_lyo else pl["fill_s"] + pl["fill_d"]
        assert pl["insp_s"] - ready <= 2
        if "pack_s" in pl:
            assert pl["pack_s"] - (pl["insp_s"] + mat.inspection_h) <= 10


def test_packaging_hold_shorter_than_assembly_is_reported(tmp_path):
    """An inspection -> packaging limit shorter than a product's assembly can never be kept: the data
    check names it, and the solver reports those orders instead of failing the whole plan."""
    import json
    import pytest
    from server.store import StoreError, check_dataset
    generate(tmp_path, "2027-02", 3)
    p = tmp_path / "params.json"
    params = json.loads(p.read_text())
    params["max_inspect_to_pack_h"] = 4
    p.write_text(json.dumps(params))
    with pytest.raises(StoreError, match="inspection → packaging hold"):
        check_dataset(tmp_path)
    ds = load_dataset(tmp_path)
    asm = [m for m in sorted(ds.materials) if ds.materials[m].assembly_h > 4][:2]
    plain = [m for m in sorted(ds.materials) if not ds.materials[m].assembly_h][:2]
    res = solve_operational(ds, datetime(2027, 2, 1), [(m, None) for m in asm + plain], time_limit_s=20)
    assert sorted(u["material"] for u in res.unscheduled) == sorted(asm)
    assert all("assembly" in u["reason"] for u in res.unscheduled)
    assert len(res.batches) == len(plain) and validate(ds, res) == []


def test_failure_names_the_conflicting_rules(tmp_path):
    """When no plan exists, the error names the rules that cannot all be kept (here: the freeze dryers are
    down for the whole window), not just 'no feasible schedule'."""
    import pytest
    from kairos.data import Downtime
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    lyo = [m for m in sorted(ds.materials) if ds.materials[m].is_lyo][:2]
    ds.downtime = list(ds.downtime) + [Downtime(u, datetime(2027, 1, 20), datetime(2027, 6, 1), "test")
                                       for u in ds.units_in("LYO")]
    with pytest.raises(RuntimeError) as e:
        solve_operational(ds, datetime(2027, 2, 1), [(m, None) for m in lyo], time_limit_s=10)
    msg = str(e.value)
    assert "cannot all be kept" in msg and "(capacity)" in msg
    assert all(ds.label(u) in msg for u in ds.units_in("LYO"))
    assert "planning window" not in msg  # facts (now, window start) are not offered as rules to change


def test_sterile_hold_shorter_than_fill_is_reported(tmp_path):
    """A sterile bulk hold shorter than the fill itself can never be kept: reported per order, and the
    data check rejects it."""
    import json
    import pytest
    from server.store import StoreError, check_dataset
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    m = sorted(ds.materials)[0]
    fill = min(l.fill_h(ds.materials[m]) for l in ds.lines.values() if ds.can_fill(l, ds.materials[m]))
    ds.params["max_filter_to_fill_end_h"] = fill - 1
    others = [x for x in sorted(ds.materials) if x != m][:1]
    res = solve_operational(ds, datetime(2027, 2, 1), [(m, None)] + [(x, None) for x in others], time_limit_s=10)
    assert any(u["material"] == m and "sterile bulk hold" in u["reason"] for u in res.unscheduled)
    p = tmp_path / "params.json"
    params = json.loads(p.read_text())
    params["max_filter_to_fill_end_h"] = 1
    p.write_text(json.dumps(params))
    with pytest.raises(StoreError, match="sterile bulk hold"):
        check_dataset(tmp_path)

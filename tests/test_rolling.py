"""Rolling shop-floor scheduling: SAP orders, frozen zone with disruptions, executed steps,
reject without creating orders, and the demo simulation of SAP confirmations and conversions."""
from datetime import datetime, timedelta

from server.jobs import run_job
from server.rolling import simulate_sap
from server.store import Store


def _job(store, root, sid, kind, **params):
    j = store.add_job(sid, kind, params)
    run_job(str(root), j["id"])
    j = store.job(j["id"])
    assert j["status"] == "done", j["error"]


def test_freeze_disruptions_and_sap_simulation(tmp_path):
    st = Store(tmp_path)
    sid = st.create("rolling")["id"]
    _job(st, tmp_path, sid, "operational", time_limit=15)
    r0 = st.read_result(sid, "operational")
    all_rows = st.read_table(sid, "process_orders")["rows"]
    sap_orders = {r["order_no"] for r in all_rows if r["status"] not in ("CNF", "TECO")}  # open orders
    history = {r["order_no"] for r in all_rows} - sap_orders
    assert {b["order_no"] for b in r0["batches"]} | {u["order_no"] for u in r0["unscheduled"]} == sap_orders
    assert all(b["due"] and b["status"] in ("CRTD", "REL") for b in r0["batches"])
    assert r0["lookahead"] and r0["horizon_days"] == 42
    st.publish(sid)
    pub = {b["order_no"]: b for b in r0["batches"]}

    st.set_now(sid, "2026-12-05T08:00")
    st.add_incident(sid, {"resource": "L2", "start": "2026-12-05T10:00", "end": "2026-12-07T10:00", "reason": "breakdown"})
    later = sorted((b for b in r0["batches"] if b["fill_start"] > "2026-12-10"), key=lambda b: b["fill_start"])
    held, rejected = later[0]["order_no"], later[1]["order_no"]
    st.update_order(sid, held, {"hold_until": "2026-12-15T00:00", "hold_reason": "deviation"})
    st.reject_order(sid, rejected, "sterility concern")
    _job(st, tmp_path, sid, "operational", time_limit=15)
    r1 = st.read_result(sid, "operational")
    b1 = {b["order_no"]: b for b in r1["batches"]}

    assert r1["violations"] == []
    assert r1["window_start"] == "2026-12-02T08:00"  # window = now (look-back 72 h for executed steps)
    # frozen orders keep their published fill start; only if the pins cannot all be met (fallback stage 2) may one
    # move, and then it is reported as a missed pin with the note
    missed = {m["order_no"] for m in r1["pins_missed"]}
    moved = [b["order_no"] for b in r1["batches"] if b["frozen"] and b["fill_start"] != pub[b["order_no"]]["fill_start"]]
    assert all(no in missed for no in moved), (moved, missed)
    if moved:
        assert any("pins treated as targets" in n for n in r1["notes"])
    # every step that starts before now is an executed step: exactly where it was published
    for b in r1["batches"]:
        before = {(s["step"], s["resource"]): s["start"] for s in pub.get(b["order_no"], {"steps": []})["steps"]}
        for s in b["steps"]:
            if s["start"] < "2026-12-05T08:00":
                assert before.get((s["step"], s["resource"])) == s["start"], (b["order_no"], s)
    assert any(b["executed"] for b in r1["batches"])
    # no filling on L2 during the incident; held order waits
    assert not any(b["line_id"] == "L2" and "2026-12-05T10:00" <= b["fill_start"] < "2026-12-07T10:00" for b in r1["batches"])
    assert b1[held]["fill_start"] >= "2026-12-15T00:00"
    # rejected: out of the schedule, flagged for SAP; the scheduler creates no order
    assert rejected not in b1 and rejected in r1["cancelled"]
    assert {o["order_no"] for o in st.read_orders(sid)["orders"]} == sap_orders

    # demo: three days pass; SAP confirms finished orders and the planner converts planned orders
    plos = len(st.read_table(sid, "planned_orders")["rows"])
    summary = simulate_sap(st, sid, 3)
    assert st.get(sid)["now"] == "2026-12-08T08:00"
    rows = {r["order_no"]: r for r in st.read_table(sid, "process_orders")["rows"] if r["order_no"] not in history}
    assert summary["converted"] > 0 and len(rows) == len(sap_orders) + summary["converted"]
    assert len(st.read_table(sid, "planned_orders")["rows"]) == plos  # the supply plan keeps rolling
    assert sum(r["status"] == "PCNF" for r in rows.values()) >= 1
    _job(st, tmp_path, sid, "operational", time_limit=15)
    r2 = st.read_result(sid, "operational")
    # reported delays can break a hold time of a batch in process: allowed only if reported as a warning
    warned = {n[2:].split(":")[0] for n in r2["notes"] if n.startswith("⚠")}
    assert all("hold" in v and v.split(":")[0] in warned for v in r2["violations"]), (r2["violations"], r2["notes"])
    confirmed = {n for n, r in rows.items() if r["status"] == "CNF"}
    assert not confirmed & {b["order_no"] for b in r2["batches"]}  # confirmed orders leave the schedule
    new = set(rows) - sap_orders
    assert new <= {b["order_no"] for b in r2["batches"]} | {u["order_no"] for u in r2["unscheduled"]}


def test_hold_on_in_process_batch_is_reported_not_fatal(tmp_path):
    """Holding a batch between compounding and filling breaks its bulk hold time: the plan is
    still built, and the batch is reported (reject it) instead of the whole solve failing."""
    st = Store(tmp_path)
    sid = st.create("hold")["id"]
    _job(st, tmp_path, sid, "operational", time_limit=15)
    r0 = st.read_result(sid, "operational")
    st.publish(sid)
    for b in sorted(r0["batches"], key=lambda b: b["fill_start"]):
        ce = next(s["end"] for s in b["steps"] if s["step"] == "compounding")
        if b["fill_start"] > ce and b["fill_start"] > "2026-12-03":
            break
    now = datetime.fromisoformat(ce) + timedelta(minutes=30)
    st.set_now(sid, now.isoformat(timespec="minutes"))
    st.update_order(sid, b["order_no"],
                    {"hold_until": (now + timedelta(days=3)).isoformat(timespec="minutes"), "hold_reason": "deviation"})
    _job(st, tmp_path, sid, "operational", time_limit=15)
    r1 = st.read_result(sid, "operational")
    assert any(n.startswith("⚠ " + b["order_no"]) for n in r1["notes"])
    assert any(v.startswith(b["order_no"]) and "hold" in v for v in r1["violations"])

"""Rolling planning: frozen zone with disruptions, executed steps, roll forward, carry-over."""
from datetime import datetime

from server.jobs import run_job
from server.rolling import roll_forward
from server.store import Store


def _job(store, root, sid, kind, **params):
    j = store.add_job(sid, kind, params)
    run_job(str(root), j["id"])
    j = store.job(j["id"])
    assert j["status"] == "done", j["error"]


def test_freeze_disruptions_and_roll(tmp_path):
    st = Store(tmp_path)
    sid = st.create("rolling")["id"]
    _job(st, tmp_path, sid, "tactical", time_limit=20)
    _job(st, tmp_path, sid, "operational", month="2026-12", time_limit=15)
    r0 = st.read_result(sid, "operational_2026-12")
    st.publish(sid, "2026-12")
    pub = {b["order_no"]: b for b in r0["batches"]}

    st.set_now(sid, "2026-12-05T08:00")
    st.add_incident(sid, {"resource": "L2", "start": "2026-12-05T10:00", "end": "2026-12-07T10:00", "reason": "breakdown"})
    later = sorted((b for b in r0["batches"] if b["fill_start"] > "2026-12-10"), key=lambda b: b["fill_start"])
    held, rejected = later[0]["order_no"], later[1]["order_no"]
    st.update_order(sid, "2026-12", held, {"hold_until": "2026-12-15T00:00", "hold_reason": "deviation"})
    st.reject_order(sid, "2026-12", rejected, "sterility concern")
    _job(st, tmp_path, sid, "operational", month="2026-12", time_limit=15)
    r1 = st.read_result(sid, "operational_2026-12")
    b1 = {b["order_no"]: b for b in r1["batches"]}

    assert r1["violations"] == []
    # frozen orders keep their published fill start
    assert all(b["fill_start"] == pub[b["order_no"]]["fill_start"] for b in r1["batches"] if b["frozen"])
    # every step that starts before now is an executed step: exactly where it was published
    for b in r1["batches"]:
        before = {s["step"]: s["start"] for s in pub.get(b["order_no"], {"steps": []})["steps"]}
        for s in b["steps"]:
            if s["start"] < "2026-12-05T08:00":
                assert before.get(s["step"]) == s["start"], (b["order_no"], s)
    assert any(b["executed"] for b in r1["batches"])
    # no filling on L2 during the incident; held order waits; rejected order replaced
    assert not any(b["line_id"] == "L2" and "2026-12-05T10:00" <= b["fill_start"] < "2026-12-07T10:00" for b in r1["batches"])
    assert b1[held]["fill_start"] >= "2026-12-15T00:00"
    assert rejected not in b1 and rejected in r1["cancelled"]
    replacement = next(o for o in st.read_orders(sid, "2026-12")["orders"] if o.get("replaces") == rejected)
    assert replacement["order_no"] in b1

    # roll forward: December closes, January starts from December's end state
    lots_before = sum(float(r["qty"]) for r in st.read_table(sid, "lots")["rows"])
    summary = roll_forward(st, sid)
    assert summary["closed"] == "2026-12" and summary["new_month"] == "2028-12"
    assert sum(float(r["qty"]) for r in st.read_table(sid, "lots")["rows"]) < lots_before
    assert min(r["month"] for r in st.read_table(sid, "demand")["rows"]) == "2027-01"
    assert st.get(sid)["now"] == "2027-01-01T00:00"
    _job(st, tmp_path, sid, "tactical", time_limit=20)
    _job(st, tmp_path, sid, "operational", month="2027-01", time_limit=15)
    rj = st.read_result(sid, "operational_2027-01")
    assert rj["violations"] == []
    # December steps that run into January's window (from 29 Dec, thawing may start 72 h early) block equipment
    dec = st.read_result(sid, "operational_2026-12")
    spills = any(s["end"] > "2026-12-29T00:00" for b in dec["batches"] for s in b["steps"])
    has_carry = any(d["kind"] == "CARRY_OVER" for evs in rj["downtime_events"].values() for d in evs)
    assert has_carry == spills
    assert rj["line_start"]  # lines start with December's last container and campaign count


def test_hold_on_in_process_batch_is_reported_not_fatal(tmp_path):
    """Holding a batch between compounding and filling breaks its bulk hold time: the plan is
    still built, and the batch is reported (reject it) instead of the whole solve failing."""
    from datetime import timedelta

    st = Store(tmp_path)
    sid = st.create("hold")["id"]
    _job(st, tmp_path, sid, "tactical", time_limit=20)
    _job(st, tmp_path, sid, "operational", month="2026-12", time_limit=15)
    r0 = st.read_result(sid, "operational_2026-12")
    st.publish(sid, "2026-12")
    for b in sorted(r0["batches"], key=lambda b: b["fill_start"]):
        ce = next(s["end"] for s in b["steps"] if s["step"] == "compounding")
        if b["fill_start"] > ce and b["fill_start"] > "2026-12-03":
            break
    now = datetime.fromisoformat(ce) + timedelta(minutes=30)
    st.set_now(sid, now.isoformat(timespec="minutes"))
    st.update_order(sid, "2026-12", b["order_no"],
                    {"hold_until": (now + timedelta(days=3)).isoformat(timespec="minutes"), "hold_reason": "deviation"})
    _job(st, tmp_path, sid, "operational", month="2026-12", time_limit=15)
    r1 = st.read_result(sid, "operational_2026-12")
    assert any(n.startswith("⚠ " + b["order_no"]) for n in r1["notes"])
    assert any(v.startswith(b["order_no"]) and "hold" in v for v in r1["violations"])

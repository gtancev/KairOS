"""Safety margin on hold times: plans keep the margin, or report where they use it; the limit stays hard."""
import json

from server.jobs import run_job
from server.kpis import hold_phases
from server.store import Store
from kairos.data import load_dataset

KEY = {"thawed drug substance": "thawhold", "dispensed material": "disphold", "bioburden (to filtration)": "biohold",
       "sterile bulk (to fill end)": "sterilehold",
       "filled vials → freeze dryer": "lyohold"}


def test_hold_margin(tmp_path):
    st = Store(str(tmp_path))
    sid = st.create("margin")["id"]
    pp = st.data_dir(sid) / "params.json"
    P = json.loads(pp.read_text())
    P["hold_margin_pct"] = 25
    pp.write_text(json.dumps(P))
    j = st.add_job(sid, "operational", {"time_limit": 20})
    run_job(str(tmp_path), j["id"])
    assert st.job(j["id"])["status"] == "done"
    r = st.read_result(sid, "operational")
    ds = load_dataset(st.data_dir(sid))
    checked = 0
    for b in r["batches"]:
        used = b.get("margin_used") or {}
        for label, a, z, lim in hold_phases(ds, b):
            planned = (z - a).total_seconds() / 3600
            assert planned <= lim + 1e-6  # the validated limit is never planned beyond
            margin = int(lim * 25 / 100)
            assert planned <= lim - margin + used.get(KEY[label], 0) + 1e-6, (b["order_no"], label, planned)
            checked += 1
    assert checked > 50
    # the dispatch list aims at the target and shows the limit
    from server.dispatch import build_dispatch
    d = build_dispatch(ds, r, st.get(sid))
    dl = [t["deadline"] for s in d["shifts"] for a in s["areas"] for t in a["tasks"] if t.get("deadline")]
    assert dl and all(x["limit"] is None or x["limit"] > x["at"] for x in dl)

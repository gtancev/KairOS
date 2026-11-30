"""Alerts: situations a planner or shift lead has to act on, derived from the schedule, SAP
data and confirmations. Each alert has a stable id, so it can be acknowledged once.

Severity: critical (act now), warning (act this shift), info.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from kairos.data import Dataset

from .kpis import execution, hold_phases
from .stock import build_stock

STEP_LABEL = {"thaw": "thaw", "dispensing": "dispensing", "compounding": "compounding", "filling": "filling",
              "lyophilisation": "freeze drying", "inspection": "inspection", "assembly": "assembly", "packaging": "packaging"}


def _t(x):
    return datetime.fromisoformat(x) if x else None


def _fmt(x) -> str:
    d = _t(x) if isinstance(x, str) else x
    return f"{d:%d.%m. %H:%M}" if d else "–"


def more(l: dict) -> str:
    return f" (+{l['orders'] - 1} more orders)" if l["orders"] > 1 else ""


def build_alerts(ds: Dataset, op: dict | None, published: dict | None, orders_doc: dict, incidents: list, meta: dict,
                 baseline: dict | None, acks: dict) -> dict:
    now = _t(meta.get("now")) or datetime.now()
    out = []

    def add(aid, severity, category, title, detail="", order_no=None):
        out.append({"id": aid, "severity": severity, "category": category, "title": title, "detail": detail,
                    "order_no": order_no, "ack": acks.get(aid)})

    if op is None:
        add("no-schedule", "info", "Schedule", "No schedule yet", "Schedule the open process orders.")
    else:
        batches = op["batches"]
        if meta.get("data_version", 0) > op.get("data_version", 0):
            add(f"stale|{op.get('data_version')}", "info", "Schedule", "SAP data changed since the last schedule",
                "Re-optimise so the plan uses the current orders, lots and confirmations.")
        # hold times
        for b in batches:
            for label, a, z, lim in hold_phases(ds, b):
                planned = (z - a).total_seconds() / 3600
                if a <= now < z:
                    left = lim - (now - a).total_seconds() / 3600
                    if planned > lim + 1e-6:
                        add(f"hold|{b['order_no']}|{label}", "critical", "Hold time",
                            f"{b['order_no']}: {label} hold will exceed its limit",
                            f"planned {planned:.0f} h of {lim:.0f} h; reject or deviation", b["order_no"])
                    elif left < 4:
                        add(f"hold|{b['order_no']}|{label}", "warning", "Hold time",
                            f"{b['order_no']}: {left:.1f} h left on the {label} hold",
                            f"limit {lim:.0f} h, next step planned {_fmt(z)}", b["order_no"])
        # plans that run into the safety margin of a hold time, starting within 72 h
        from kairos.operational import HOLD_LABEL, HOLD_PARAM
        from .serialize import with_phases
        opens = {"thawhold": "thaw", "disphold": "dispensing", "biohold": "mixing", "sterilehold": "filtration",
                 "lyohold": "filling"}
        for b in batches:
            st = with_phases(b)
            for n, h in (b.get("margin_used") or {}).items():
                s0 = st.get(opens[n])
                start = _t(s0["end"]) if s0 else None
                if start and now - timedelta(hours=1) <= start <= now + timedelta(hours=72):
                    add(f"margin|{b['order_no']}|{n}", "warning", "Hold time",
                        f"{b['order_no']}: plan uses {h} h of the safety margin ({HOLD_LABEL[n]})",
                        f"limit {ds.params[HOLD_PARAM[n]]} h; hold starts {_fmt(start)}. Little room for delays.",
                        b["order_no"])
        for n in op.get("notes", []):
            if n.startswith("⚠"):
                no = n[2:].split(":")[0]
                add(f"note|{n}", "critical", "Hold time", n[2:], "", no)
        # frozen zone hit by an incident or hold
        frozen_until = now + timedelta(hours=int(ds.params.get("frozen_h", 336)))
        pub = {b["order_no"]: b for b in (published or {}).get("batches", [])}
        for b in batches:
            p = pub.get(b["order_no"])
            if b.get("affected") and p and now <= _t(p["fill_start"]) < frozen_until:
                add(f"frozen|{b['order_no']}", "critical", "Frozen zone",
                    f"{b['order_no']}: frozen order hit by an incident or hold",
                    f"published fill {_fmt(p['fill_start'])}, now {_fmt(b['fill_start'])}", b["order_no"])
        # not schedulable, newly late
        for u in op.get("unscheduled", []):
            add(f"unsched|{u['order_no']}", "critical", "Delivery", f"{u['order_no']}: cannot be scheduled", u["reason"], u["order_no"])
        for b in batches:
            p = pub.get(b["order_no"])
            if published and b.get("late") and (not p or not p.get("late")):  # compared with the published plan
                add(f"late|{b['order_no']}", "warning", "Delivery",
                    f"{b['order_no']}: now packed after its due date",
                    f"due {b.get('due')}, packed {_fmt(b['packed'])} ({b.get('tardiness_h', 0) / 24:.1f} days late)", b["order_no"])
        # materials
        st = build_stock(ds, op, meta)
        for l in st["pipeline"]:
            if l["status"] == "QUALITY" and l["overdue"] and l["first_need"]:
                add(f"qc-overdue|{l['component']}|{l['lot']}", "critical", "Material",
                    f"QC release of {l['component']} lot {l['lot']} is overdue",
                    f"expected {_fmt(l['release_date'])}, needed {_fmt(l['first_need'])} for {l['first_order']}", l["first_order"])
            elif (l["slack_h"] is not None and l["slack_h"] < 12 and l["first_need"]
                  and _t(l["first_need"]) < now + timedelta(hours=72)):
                add(f"qc-tight|{l['component']}|{l['lot']}", "warning", "Material",
                    f"{l['first_order']} waits for the QC release of {l['component']} lot {l['lot']}",
                    f"expected release {_fmt(l['release_date'])}, needed {_fmt(l['first_need'])}"
                    f"{more(l)}; "
                    "any delay in QC moves the order", l["first_order"])
        for e in st["expiry"]:
            if e["used_after_expiry"]:
                add(f"expiry|{e['component']}|{e['lot']}", "critical", "Material",
                    f"{e['component']} lot {e['lot']} expires before its planned use",
                    f"expires {e['expiry']}; planned for {', '.join(e['used_after_expiry'])}", e["used_after_expiry"][0])
        # execution against the published plan (SAP confirmations)
        ex = execution(ds, baseline, now)
        if ex["available"]:
            for o in ex["overdue"]:
                if o["overdue_h"] > ex["tolerance_h"]:
                    add(f"notstarted|{o['order_no']}|{o['step']}", "warning", "Execution",
                        f"{o['order_no']}: {STEP_LABEL.get(o['step'], o['step'])} not started",
                        f"planned {_fmt(o['planned'])}, no confirmation from SAP ({o['overdue_h']:.0f} h overdue)", o["order_no"])
            for d in ex["deviations"]:
                if d["delay_h"] > ex["tolerance_h"]:
                    add(f"delay|{d['order_no']}|{d['step']}", "info", "Execution",
                        f"{d['order_no']}: {STEP_LABEL.get(d['step'], d['step'])} started {d['delay_h']:.0f} h late",
                        f"planned {_fmt(d['planned'])}, actual {_fmt(d['actual'])}", d["order_no"])
    for i in incidents:
        if _t(i["start"]) <= now < _t(i["end"]):
            add(f"incident|{i['id']}", "warning", "Incident", f"{i['resource']} down: {i['reason']}",
                f"since {_fmt(i['start'])}, expected until {_fmt(i['end'])}")
    rank = {"critical": 0, "warning": 1, "info": 2}
    out.sort(key=lambda a: (a["ack"] is not None, rank[a["severity"]], a["category"], a["title"]))
    active = [a for a in out if a["ack"] is None]
    return {"now": now.isoformat(timespec="minutes"), "alerts": out,
            "counts": {s: sum(1 for a in active if a["severity"] == s) for s in rank}}

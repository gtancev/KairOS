"""Operational schedule: batch-level finite scheduling with CP-SAT.

Every batch runs thaw -> dispensing -> compounding -> filling -> (lyophilisation)
-> visual inspection. Each step is an interval on an explicit resource unit.

Constraints:
* resource units never overlap, and never overlap downtime (maintenance, shutdowns)
* hold times: thawed drug substance, dispensed material, bulk (compounding end to
  fill end), filled vials to freeze dryer
* compounding vessel is occupied from compounding start until the fill ends and the
  vessel is cleaned
* filling lines: batches are sequenced in positions; every batch is followed by a
  cleaning/sterilisation, every `campaign_size`-th batch by an extended cleaning
* freeze dryer is occupied for the cycle plus its turnaround

Objective: maximise utilisation of the fixed workload, i.e. minimise the makespan
(the time until the last batch is inspected); tie-breakers are total completion time
and a small preference for the high-speed lines.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ortools.sat.python import cp_model

from .data import Dataset, month_end, month_start


@dataclass
class OperationalResult:
    status: str
    month: str
    origin: datetime  # time 0 of the model
    batches: list  # one dict per batch with all start/end hours and assigned units
    line_events: list  # dicts: line_id, kind (fill/clean/ext_clean), start, end, batch_id
    downtime: dict  # resource -> [(start_h, end_h)]
    makespan_h: int
    month_start_h: int
    month_end_h: int
    solve_time_s: float
    objective: float
    notes: list = field(default_factory=list)

    def to_datetime(self, h: float) -> datetime:
        return self.origin + timedelta(hours=h)


def _int_windows(ds: Dataset, resource: str, origin: datetime, horizon_h: int):
    end = origin + timedelta(hours=horizon_h)
    out = []
    for s, e in ds.downtime_windows(resource, origin, end):
        a = int((s - origin).total_seconds() // 3600)
        b = -int(-(e - origin).total_seconds() // 3600)
        if b > a:
            out.append((a, b))
    return out


def _greedy(ds: Dataset, mats: list, lines_ok: list, m_start_h: int, H: int, dt) -> dict | None:
    """Serial schedule generation used as a warm start for CP-SAT.

    Batches are placed one at a time (lyophilised batches first, longest cycles
    first) at the earliest time where the whole chain fits: thaw, dispensing,
    compounding, filling within the bulk hold, freeze dryer, inspection.
    Returns {batch index: placement}, or None if some batch does not fit.
    """
    P = ds.params
    camp = int(P["campaign_size"])
    busy = {}

    def iv(r):
        if r not in busy:
            busy[r] = list(dt(r))
        return busy[r]

    def earliest(u, s, dur, latest):
        t = s
        while t <= latest:
            clash = [b for a, b in iv(u) if a < t + dur and t < b]
            if not clash:
                return t
            t = max(clash)
        return None

    def first_free(units, s, dur, latest):
        best = None
        for u in units:
            t = earliest(u, s, dur, latest)
            if t is not None and (best is None or t < best[0]):
                best = (t, u)
        return best

    line_state = {lid: [m_start_h, 0] for lid in ds.lines}  # next free time, batches so far
    prods = [ds.products[m.product_id] for m in mats]
    order = sorted(range(len(mats)), key=lambda i: (not mats[i].is_lyo,
                                                    -(prods[i].lyo_cycle_h if mats[i].is_lyo else 0),
                                                    -prods[i].thaw_h))
    out = {}
    for i in order:
        mat, prod = mats[i], prods[i]
        lyo_occ = prod.lyo_cycle_h + P["lyo_turnaround_h"]
        placed, t = None, 0
        while placed is None and t <= H:
            th = first_free(ds.units_in("THAW"), t, prod.thaw_h, H)
            if th is None:
                return None
            ts, tu = th
            te = ts + prod.thaw_h
            d = first_free(ds.units_in("DISP"), max(te, m_start_h), P["dispensing_h"], te + P["max_thaw_to_dispense_h"])
            if d is not None:
                d_s, du = d
                de = d_s + P["dispensing_h"]
                for cs in range(de, de + P["max_dispense_to_compound_h"] + 1):
                    ce = cs + prod.compounding_h
                    best = None
                    for lid in lines_ok[i]:
                        line = ds.lines[lid]
                        fd = line.fill_h(mat)
                        after = line.clean_h + (line.ext_clean_h if (line_state[lid][1] + 1) % camp == 0 else 0)
                        fs = earliest(lid, max(ce, line_state[lid][0]), fd + after,
                                      ce + P["max_compound_to_fill_end_h"] - fd)
                        if fs is None:
                            continue
                        fe = fs + fd
                        vessel = first_free(ds.units_in("VESSEL"), cs, fe + P["vessel_clean_h"] - cs, cs)
                        if vessel is None:
                            continue
                        lyo, ready = None, fe
                        if mat.is_lyo:
                            lyo = first_free(ds.units_in("LYO"), fe, lyo_occ, fe + P["max_fill_to_lyo_h"])
                            if lyo is None:
                                continue
                            ready = lyo[0] + prod.lyo_cycle_h
                        insp = first_free(ds.units_in(mat.inspection_pool), ready, mat.inspection_h, H)
                        if insp is None:
                            continue
                        cand = (insp[0] + mat.inspection_h, fe, lid, fs, fd, after, vessel, lyo, insp)
                        if best is None or cand[:2] < best[:2]:
                            best = cand
                    if best is not None:
                        _, fe, lid, fs, fd, after, (vs, vu), lyo, (is_, iu) = best
                        placed = {"thaw_s": ts, "thaw_unit": tu, "disp_s": d_s, "disp_unit": du,
                                  "comp_s": cs, "vessel_unit": vu, "fill_s": fs, "fill_d": fd,
                                  "line_id": lid, "slot": line_state[lid][1], "insp_s": is_, "insp_unit": iu}
                        iv(tu).append((ts, te))
                        iv(du).append((d_s, de))
                        iv(vu).append((cs, fe + P["vessel_clean_h"]))
                        iv(lid).append((fs, fe + after))
                        iv(iu).append((is_, is_ + mat.inspection_h))
                        if lyo is not None:
                            placed["lyo_s"], placed["lyo_unit"] = lyo
                            iv(lyo[1]).append((lyo[0], lyo[0] + lyo_occ))
                        line_state[lid] = [fe + after, line_state[lid][1] + 1]
                        break
            if placed is None:
                t = ts + 1
        if placed is None:
            return None
        out[i] = placed
    return out


def solve_operational(
    ds: Dataset,
    month: str,
    batch_list: list,
    time_limit_s: float = 60,
    fix_lines: bool = False,
    horizon_days: int = 62,
    workers: int = 8,
) -> OperationalResult:
    """batch_list: [(material, planned_line_id), ...] e.g. TacticalResult.batches_in(month)."""
    P = ds.params
    pre = int(P["pre_thaw_h"])
    origin = month_start(month) - timedelta(hours=pre)
    H = pre + horizon_days * 24
    m_start_h = pre
    m_end_h = pre + int((month_end(month) - month_start(month)).total_seconds() // 3600)

    model = cp_model.CpModel()
    downtime = {}

    def dt(res):
        if res not in downtime:
            downtime[res] = _int_windows(ds, res, origin, H)
        return downtime[res]

    unit_intervals = {u: [] for u in ds.units}
    batches = []
    for i, (mat_id, planned) in enumerate(sorted(batch_list)):
        mat = ds.materials[mat_id]
        prod = ds.products[mat.product_id]
        bid = f"B{month.replace('-', '')}-{i + 1:02d}"
        b = {"batch_id": bid, "material": mat_id, "product_id": mat.product_id, "format": mat.fmt,
             "planned_line": planned, "v": {}, "lits": {}}
        v = b["v"]

        def choose(pool, start, size, end, key, b=b, bid=bid):
            lits = {}
            for u in ds.units_in(pool):
                lit = model.NewBoolVar(f"{bid}_{key}_{u}")
                iv = model.NewOptionalIntervalVar(start, size, end, lit, f"{bid}_{key}_{u}_iv")
                unit_intervals[u].append(iv)
                lits[u] = lit
            model.AddExactlyOne(lits.values())
            b["lits"][key] = lits

        # thaw
        v["thaw_s"] = model.NewIntVar(0, H, f"{bid}_ts")
        v["thaw_e"] = model.NewIntVar(0, H, f"{bid}_te")
        choose("THAW", v["thaw_s"], prod.thaw_h, v["thaw_e"], "thaw")
        # dispensing
        dh = P["dispensing_h"]
        v["disp_s"] = model.NewIntVar(m_start_h, H, f"{bid}_ds")
        v["disp_e"] = model.NewIntVar(m_start_h, H, f"{bid}_de")
        model.Add(v["disp_s"] >= v["thaw_e"])
        model.Add(v["disp_s"] <= v["thaw_e"] + P["max_thaw_to_dispense_h"])
        choose("DISP", v["disp_s"], dh, v["disp_e"], "disp")
        # compounding
        v["comp_s"] = model.NewIntVar(m_start_h, H, f"{bid}_cs")
        v["comp_e"] = model.NewIntVar(m_start_h, H, f"{bid}_ce")
        model.Add(v["comp_e"] == v["comp_s"] + prod.compounding_h)
        model.Add(v["comp_s"] >= v["disp_e"])
        model.Add(v["comp_s"] <= v["disp_e"] + P["max_dispense_to_compound_h"])
        # filling (line chosen below)
        lines_ok = [l for l in ds.lines.values() if l.can_fill(mat) and (not fix_lines or l.line_id == planned)]
        fill_opts = sorted({l.fill_h(mat) for l in lines_ok})
        v["fill_s"] = model.NewIntVar(m_start_h, H, f"{bid}_fs")
        v["fill_d"] = model.NewIntVarFromDomain(cp_model.Domain.FromValues(fill_opts), f"{bid}_fd")
        v["fill_e"] = model.NewIntVar(m_start_h, H, f"{bid}_fe")
        model.Add(v["fill_e"] == v["fill_s"] + v["fill_d"])
        model.Add(v["fill_s"] >= v["comp_e"])
        model.Add(v["fill_e"] <= v["comp_e"] + P["max_compound_to_fill_end_h"])
        # compounding vessel: compounding start -> fill end + vessel CIP/SIP
        v["vessel_e"] = model.NewIntVar(m_start_h, H, f"{bid}_ve")
        model.Add(v["vessel_e"] == v["fill_e"] + P["vessel_clean_h"])
        v["vessel_d"] = model.NewIntVar(0, H, f"{bid}_vd")
        choose("VESSEL", v["comp_s"], v["vessel_d"], v["vessel_e"], "vessel")
        # lyophilisation
        if mat.is_lyo:
            occ = prod.lyo_cycle_h + P["lyo_turnaround_h"]
            v["lyo_s"] = model.NewIntVar(m_start_h, H, f"{bid}_ls")
            v["lyo_busy_e"] = model.NewIntVar(m_start_h, H, f"{bid}_lbe")
            model.Add(v["lyo_s"] >= v["fill_e"])
            model.Add(v["lyo_s"] <= v["fill_e"] + P["max_fill_to_lyo_h"])
            choose("LYO", v["lyo_s"], occ, v["lyo_busy_e"], "lyo")
            ready = v["lyo_s"] + prod.lyo_cycle_h
        else:
            ready = v["fill_e"]
        # visual inspection
        v["insp_s"] = model.NewIntVar(m_start_h, H, f"{bid}_is")
        v["insp_e"] = model.NewIntVar(m_start_h, H, f"{bid}_ie")
        model.Add(v["insp_s"] >= ready)
        choose(mat.inspection_pool, v["insp_s"], mat.inspection_h, v["insp_e"], "insp")

        b["lines_ok"] = [l.line_id for l in lines_ok]
        batches.append(b)

    # ---------------------------------------------------------------- filling lines
    camp = int(P["campaign_size"])
    assign = {}  # (batch idx, line, slot) -> lit
    slots = {}  # line -> list of (used, S, D, after)
    for l in ds.lines.values():
        cand = [i for i, b in enumerate(batches) if l.line_id in b["lines_ok"]]
        if not cand:
            continue
        line_ivs = []
        prev = None
        slots[l.line_id] = []
        for k in range(len(cand)):
            used = model.NewBoolVar(f"{l.line_id}_u{k}")
            lits = []
            for i in cand:
                a = model.NewBoolVar(f"a_{i}_{l.line_id}_{k}")
                assign[i, l.line_id, k] = a
                lits.append((i, a))
            model.Add(sum(a for _, a in lits) == used)
            S = model.NewIntVar(m_start_h, H, f"{l.line_id}_S{k}")
            maxd = max(l.fill_h(ds.materials[batches[i]["material"]]) for i in cand)
            D = model.NewIntVar(0, maxd, f"{l.line_id}_D{k}")
            model.Add(D == sum(a * l.fill_h(ds.materials[batches[i]["material"]]) for i, a in lits))
            for i, a in lits:
                model.Add(batches[i]["v"]["fill_s"] == S).OnlyEnforceIf(a)
                model.Add(batches[i]["v"]["fill_d"] == l.fill_h(ds.materials[batches[i]["material"]])).OnlyEnforceIf(a)
            after = l.clean_h + (l.ext_clean_h if (k + 1) % camp == 0 else 0)
            occ_size = model.NewIntVar(0, maxd + after, f"{l.line_id}_os{k}")
            model.Add(occ_size == D + after)
            occ_end = model.NewIntVar(m_start_h, H + maxd + after, f"{l.line_id}_oe{k}")
            line_ivs.append(model.NewOptionalIntervalVar(S, occ_size, occ_end, used, f"{l.line_id}_occ{k}"))
            if prev is not None:
                p_used, p_end = prev
                model.AddImplication(used, p_used)
                model.Add(S >= p_end).OnlyEnforceIf(used)
            prev = (used, occ_end)
            slots[l.line_id].append((used, S, D, after))
        for a, b_ in dt(l.line_id):
            line_ivs.append(model.NewIntervalVar(a, b_ - a, b_, f"{l.line_id}_down_{a}"))
        model.AddNoOverlap(line_ivs)
    for i, b in enumerate(batches):
        model.AddExactlyOne(a for (j, _, _), a in assign.items() if j == i)
    # symmetry breaking: batches of the same material are interchangeable, keep them in order
    for i in range(1, len(batches)):
        if (batches[i]["material"], batches[i]["lines_ok"]) == (batches[i - 1]["material"], batches[i - 1]["lines_ok"]):
            model.Add(batches[i - 1]["v"]["fill_s"] <= batches[i]["v"]["fill_s"])

    # ---------------------------------------------------------------- unit no-overlap
    for u, ivs in unit_intervals.items():
        for a, b_ in dt(u):
            ivs.append(model.NewIntervalVar(a, b_ - a, b_, f"{u}_down_{a}"))
        if ivs:
            model.AddNoOverlap(ivs)

    # ---------------------------------------------------------------- objective
    makespan = model.NewIntVar(0, H, "makespan")
    for b in batches:
        model.Add(makespan >= b["v"]["insp_e"])
    # tie-breaker: prefer the high-speed lines (preference_cost 0) over legacy ones
    pref = sum(int(10 * ds.lines[lid].preference_cost) * a for (_, lid, _), a in assign.items())
    model.Minimize(200 * makespan + sum(b["v"]["insp_e"] for b in batches) + pref)

    # warm start: a greedy schedule as solution hint, which CP-SAT then improves
    mats = [ds.materials[b["material"]] for b in batches]
    g = _greedy(ds, mats, [b["lines_ok"] for b in batches], m_start_h, H, dt)
    notes = []
    if g is not None:
        # identical batches are interchangeable: hand placements out in fill order so the
        # hint respects the symmetry-breaking constraint above
        groups = {}
        for i, b in enumerate(batches):
            groups.setdefault((b["material"], tuple(b["lines_ok"])), []).append(i)
        g2 = {}
        for idx in groups.values():
            for i, p in zip(idx, sorted((g[j] for j in idx), key=lambda r: r["fill_s"])):
                g2[i] = p
        g = g2
        hint_end = 0
        for i, b in enumerate(batches):
            r, v, mat = g[i], b["v"], mats[i]
            prod = ds.products[mat.product_id]
            fe = r["fill_s"] + r["fill_d"]
            vals = {"thaw_s": r["thaw_s"], "thaw_e": r["thaw_s"] + prod.thaw_h,
                    "disp_s": r["disp_s"], "disp_e": r["disp_s"] + P["dispensing_h"],
                    "comp_s": r["comp_s"], "comp_e": r["comp_s"] + prod.compounding_h,
                    "fill_s": r["fill_s"], "fill_d": r["fill_d"], "fill_e": fe,
                    "vessel_e": fe + P["vessel_clean_h"], "vessel_d": fe + P["vessel_clean_h"] - r["comp_s"],
                    "insp_s": r["insp_s"], "insp_e": r["insp_s"] + mat.inspection_h}
            if mat.is_lyo:
                vals["lyo_s"] = r["lyo_s"]
                vals["lyo_busy_e"] = r["lyo_s"] + prod.lyo_cycle_h + P["lyo_turnaround_h"]
            for k, val in vals.items():
                model.AddHint(v[k], val)
            for key in b["lits"]:
                for u, lit in b["lits"][key].items():
                    model.AddHint(lit, u == r[f"{key}_unit"])
            hint_end = max(hint_end, vals["insp_e"])
        for (i, lid, k), a in assign.items():
            model.AddHint(a, g[i]["line_id"] == lid and g[i]["slot"] == k)
        for lid, sl in slots.items():
            on_line = {g[i]["slot"]: i for i in g if g[i]["line_id"] == lid}
            for k, (used, S, D, _after) in enumerate(sl):
                model.AddHint(used, k in on_line)
                if k in on_line:
                    model.AddHint(S, g[on_line[k]]["fill_s"])
                    model.AddHint(D, g[on_line[k]]["fill_d"])
        model.AddHint(makespan, hint_end)
        notes.append(f"greedy warm start: last inspection at h{hint_end}")
    else:
        notes.append("greedy warm start found no complete schedule")

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_workers = workers
    st = solver.Solve(model)
    status = solver.StatusName(st)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"Operational model: {status}")

    out_batches, line_events = [], []
    for i, b in enumerate(batches):
        r = {k: b[k] for k in ("batch_id", "material", "product_id", "format", "planned_line")}
        for k, var in b["v"].items():
            r[k] = solver.Value(var)
        for key, lits in b["lits"].items():
            r[f"{key}_unit"] = next(u for u, lit in lits.items() if solver.Value(lit))
        r["line_id"], r["line_slot"] = next(
            (lid, k) for (j, lid, k), a in assign.items() if j == i and solver.Value(a)
        )
        if "lyo_s" in r:
            r["lyo_e"] = r["lyo_s"] + ds.products[b["product_id"]].lyo_cycle_h
        out_batches.append(r)
    by_slot = {(r["line_id"], r["line_slot"]): r for r in out_batches}
    for lid, sl in slots.items():
        line = ds.lines[lid]
        for k, (used, S, D, after) in enumerate(sl):
            if not solver.Value(used):
                break
            r = by_slot[lid, k]
            fe = r["fill_e"]
            line_events.append({"line_id": lid, "kind": "fill", "start": r["fill_s"], "end": fe, "batch_id": r["batch_id"]})
            line_events.append({"line_id": lid, "kind": "clean", "start": fe, "end": fe + line.clean_h, "batch_id": r["batch_id"]})
            if (k + 1) % camp == 0:
                line_events.append({"line_id": lid, "kind": "ext_clean", "start": fe + line.clean_h,
                                    "end": fe + line.clean_h + line.ext_clean_h, "batch_id": r["batch_id"]})
    for res in list(ds.units) + list(ds.lines):
        dt(res)
    return OperationalResult(
        status, month, origin, out_batches, line_events, downtime, solver.Value(makespan),
        m_start_h, m_end_h, solver.WallTime(), solver.ObjectiveValue(), notes,
    )


# --------------------------------------------------------------------------- KPIs
def utilization(ds: Dataset, res: OperationalResult) -> list:
    """Busy share of available time per resource between month start and makespan."""
    lo, hi = res.month_start_h, res.makespan_h
    busy = {}

    def add(r, s, e):
        s, e = max(s, lo), min(e, hi)
        if e > s:
            busy[r] = busy.get(r, 0) + (e - s)

    P = ds.params
    for b in res.batches:
        add(b["thaw_unit"], b["thaw_s"], b["thaw_e"])
        add(b["disp_unit"], b["disp_s"], b["disp_e"])
        add(b["vessel_unit"], b["comp_s"], b["vessel_e"])
        if "lyo_s" in b:
            add(b["lyo_unit"], b["lyo_s"], b["lyo_s"] + ds.products[b["product_id"]].lyo_cycle_h + P["lyo_turnaround_h"])
        add(b["insp_unit"], b["insp_s"], b["insp_e"])
    for e in res.line_events:
        add(e["line_id"], e["start"], e["end"])
    rows = []
    for r in list(ds.lines) + sorted(ds.units):
        down = sum(max(0, min(b, hi) - max(a, lo)) for a, b in res.downtime.get(r, []))
        avail = (hi - lo) - down
        pool = "LINE" if r in ds.lines else ds.units[r]
        rows.append({"resource": r, "pool": pool, "busy_h": busy.get(r, 0), "avail_h": avail,
                     "utilization": busy.get(r, 0) / avail if avail > 0 else 0.0})
    return rows

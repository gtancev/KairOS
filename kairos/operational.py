"""Operational schedule: process-order-level finite scheduling with CP-SAT.

Every process order (one batch) runs

    thaw -> dispensing -> compounding -> filtration -> filling -> [lyophilisation] -> visual inspection
         -> [assembly, prefilled syringes only] -> packaging

and each step is an interval on an explicit resource unit.

Constraints:
* resource units never overlap, and never overlap downtime (maintenance, shutdowns)
* hold times: thawed drug substance, dispensed material, bioburden (compounding end to
  filtration), sterile bulk (filtration end to fill end), filled vials to freeze dryer
* compounding vessel is occupied from compounding start until filtration has ended and
  it is cleaned; the storage vessel from filtration until the fill has ended and it is
  cleaned (allowed vessels: SAP order, else the equipment matrix, else the pool)
* filling lines: orders are sequenced in positions; every batch is followed by a
  cleaning/sterilisation, every `campaign_size`-th batch by an extended cleaning
* freeze dryer is occupied for the cycle plus its turnaround
* materials (policy "strict"): a step starts only once the component lots reserved
  for it are QC released
* changeovers: a change of container (vial / syringe size) between consecutive batches
  costs `fill_changeover_h` on a filling line and `inspection_changeover_h` on a visual
  inspection machine
* planner decisions: pinned line, pinned fill start, "fill not before"

The window starts at the planning time ("now") and covers `horizon_days` (the SAP
opening period); the process orders come from SAP with a due date (basic finish date).

Objective: meet the due dates (tardiness, weighted by `tardiness_weight` per hour),
then keep the lines busy (makespan, total completion time), avoid changeovers and
prefer the high-speed lines. Pins that cannot all be met are relaxed to soft
targets and reported.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ortools.sat.python import cp_model

from .data import Dataset
from .materials import reserve, step_ready


@dataclass
class Order:
    """A process order = one batch of one ERP material."""
    order_no: str
    material: str
    planned_line: str | None = None
    pin_line: str | None = None  # planner: fill on this line
    pin_fill_start: datetime | None = None  # planner: fill starts exactly here
    not_before: datetime | None = None  # planner: fill starts no earlier than this
    hold_until: datetime | None = None  # deviation / QA hold: remaining steps wait until then
    target_fill_start: datetime | None = None  # published fill start: moving away costs a little (stability)
    due: datetime | None = None  # SAP basic finish date: packed by then
    status: str = ""  # SAP system status (CRTD, REL, PCNF)
    line_soft: bool = False  # pin_line comes from the frozen zone: a target once pins cannot all be met


# schedule values per order: start times and assigned units, used for warm starts and to
# keep steps that already started (before "now") exactly where they are
STEP_KEYS = ("thaw_s", "disp_s", "comp_s", "filt_s", "fill_s", "lyo_s", "insp_s", "asm_s", "pack_s")
UNIT_KEYS = {"thaw": "thaw_unit", "disp": "disp_unit", "vessel": "vessel_unit", "recv": "recv_unit", "lyo": "lyo_unit",
             "insp": "insp_unit", "asm": "asm_unit", "pack": "pack_unit"}
STEP_OF_UNIT = {"thaw": "thaw_s", "disp": "disp_s", "vessel": "comp_s", "recv": "filt_s", "lyo": "lyo_s", "insp": "insp_s",
                "asm": "asm_s", "pack": "pack_s"}
# steps after filling/freeze-drying: re-placed when not started (their old slots are no guide)
DOWNSTREAM = ("insp_s", "asm_s", "pack_s")
DOWNSTREAM_KEYS = {"insp_s": "insp_s", "insp_unit": "insp_s", "asm_s": "asm_s", "asm_unit": "asm_s",
                   "pack_s": "pack_s", "pack_unit": "pack_s"}
LB_OF_STEP = {"thaw_s": "thaw", "disp_s": "disp", "fill_s": "fill", "insp_s": "insp", "asm_s": "asm", "pack_s": "pack"}


@dataclass
class OperationalResult:
    status: str
    month: str
    origin: datetime  # time 0 of the model
    batches: list  # one dict per scheduled order with all start/end hours and assigned units
    line_events: list  # dicts: line_id, kind (fill/clean/ext_clean), start, end, batch_id
    downtime: dict  # resource -> [(start_h, end_h)]
    makespan_h: int
    month_start_h: int  # window start (hours from origin)
    month_end_h: int  # window end
    solve_time_s: float
    objective: float
    notes: list = field(default_factory=list)
    unscheduled: list = field(default_factory=list)  # [{order_no, material, reason}]
    pins_missed: list = field(default_factory=list)  # [{order_no, wanted_h, got_h}]
    reservations: dict = field(default_factory=dict)  # order_no -> material items
    line_start: dict = field(default_factory=dict)  # line -> {container, count} at the start of the window
    now_h: int | None = None
    bound: float | None = None  # solver's best lower bound on the objective (for the optimality gap)
    rule_based: dict | None = None  # lateness of the greedy (earliest-due-date) plan, for comparison
    stages: list = field(default_factory=list)  # [(stage, solver status)] of every fallback stage tried

    def to_datetime(self, h: float) -> datetime:
        return self.origin + timedelta(hours=h)


def as_orders(label: str, items: list) -> list:
    """Accept Order objects or (material, planned_line) tuples (numbered automatically)."""
    out = []
    for i, it in enumerate(sorted(items, key=lambda x: x if isinstance(x, tuple) else (x.order_no,))):
        out.append(it if isinstance(it, Order) else Order(f"B{label.replace('-', '')}-{i + 1:02d}", it[0], it[1]))
    return sorted(out, key=lambda o: o.order_no)


def _int_windows(ds: Dataset, resource: str, origin: datetime, horizon_h: int):
    end = origin + timedelta(hours=horizon_h)
    out = []
    for s, e in ds.downtime_windows(resource, origin, end):
        a = int((s - origin).total_seconds() // 3600)
        b = -int(-(e - origin).total_seconds() // 3600)
        if b > a:
            out.append((a, b))
    return out


# --------------------------------------------------------------------------- greedy warm start
def _place_in_process(ds: Dataset, q: dict, H: int, iv, earliest, first_free, line_state: dict, camp: int,
                      co_fill: int, has_recv: bool, hold_aware: bool = True) -> dict | None:
    """One batch already in process, for the greedy warm start (see _greedy, pre).

    hold_aware=False gives the naive placement (every remaining step as early as possible), kept for the
    evaluation of the warm start."""
    P = ds.params
    mat, fixed, fu, no = q["mat"], q["fixed"], q["fixed_units"], q["order_no"]
    prod = ds.products[mat.product_id]
    lb, now_h = q["lb"], q["now_h"]
    units = lambda pool: ds.units_for(pool, no)

    def step(key, ukey, pool, earliest_s, dur, tag=None):
        """(start, unit): as executed, else the earliest free unit from earliest_s."""
        if key in fixed:
            u = fu.get(ukey)
            if u not in ds.units:  # unit not reported: one free at that time, else any allowed one
                hit = first_free(units(pool), fixed[key], dur, fixed[key], tag)
                u = hit[1] if hit else units(pool)[0]
            return fixed[key], u
        return first_free(units(pool), max(earliest_s, now_h), dur, H, tag)

    out = {}
    tc = int(P.get("thaw_clean_h", 0))
    th = step("thaw_s", "thaw", "THAW", lb.get("thaw", 0), prod.thaw_h + tc)
    if th is None:
        return None
    ts, tu = th
    te = ts + prod.thaw_h
    # dispensing, compounding (fixed or the earliest free vessel), filtration (into a free storage vessel),
    # filling. A storage vessel can still hold an earlier bulk: then filtration waits, or compounding starts
    # later. When the line is free only later, the steps not yet run move later within their hold times,
    # so the bulk does not wait for the line longer than allowed.
    clean = P["vessel_clean_h"]
    lim_i, lim_p = int(P.get("max_fill_to_inspect_h") or 0), int(P.get("max_inspect_to_pack_h") or 0)
    c_lo, f_lo, d_lo, fill_lo = now_h, 0, 0, 0
    d_at = None
    for _ in range(4 * H):
        if d_at != d_lo:
            d = step("disp_s", "disp", "DISP", max(te, lb.get("disp", 0), d_lo), P["dispensing_h"])
            if d is None:
                return None
            ds_, du = d
            de = ds_ + P["dispensing_h"]
            d_at = d_lo
        c_lo = max(c_lo, de)
        if "comp_s" in fixed:
            cs = fixed["comp_s"]
        else:
            hit = first_free(units("VESSEL"), c_lo, prod.compounding_h + P["filtration_h"] + clean, H)
            if hit is None:
                return None
            cs = hit[0]
            # compounding later than the dispensed material may wait: dispense later too (within the thaw hold)
            if hold_aware and "disp_s" not in fixed and cs > de + P["max_dispense_to_compound_h"]:
                want_d = min(cs - P["max_dispense_to_compound_h"] - P["dispensing_h"], te + P["max_thaw_to_dispense_h"])
                if want_d > d_lo:
                    d_lo = want_d
                    continue
        ce = cs + prod.compounding_h
        fl_s = fixed.get("filt_s", max(ce, f_lo))
        fl_e = fl_s + P["filtration_h"]
        if "fill_s" in fixed:
            lid = q["lines_ok"][0]
            fs, fd = fixed["fill_s"], q.get("fill_d") or ds.lines[lid].fill_h(mat)
            setup = 0
        else:
            best = None
            for l in q["lines_ok"]:
                line = ds.lines[l]
                fd_l = line.fill_h(mat)
                after_l = line.clean_h + (line.ext_clean_h if (line_state[l][1] + 1) % camp == 0 else 0)
                last_c = line_state[l][2]
                setup_l = co_fill if last_c and last_c != mat.container else 0
                t0 = earliest(l, max(fl_e, now_h, lb.get("fill", 0), fill_lo, line_state[l][0] + setup_l) - setup_l,
                              fd_l + after_l + setup_l, H)
                if t0 is not None and (best is None or t0 + setup_l < best[0]):
                    best = (t0 + setup_l, l, fd_l, setup_l)
            if best is None:
                return None
            fs, lid, fd, setup = best
        fe = fs + fd
        if hold_aware and mat.is_lyo and "fill_s" not in fixed and "lyo_s" not in fixed:
            # the filled vials may wait only briefly for a freeze dryer: fill later if none is free in time
            ly = first_free(units("LYO"), fe, mat.lyo_cycle_h + P["lyo_turnaround_h"], H)
            if ly is not None and ly[0] > fe + P["max_fill_to_lyo_h"]:
                fill_lo = ly[0] - P["max_fill_to_lyo_h"] - fd
                continue
        if hold_aware and "fill_s" not in fixed and "insp_s" not in fixed and (lim_i or lim_p):
            # optional holds after filling: fill later if inspection or packaging would wait too long
            rd = fe
            if mat.is_lyo:
                ly = first_free(units("LYO"), fe, mat.lyo_cycle_h + P["lyo_turnaround_h"], H)
                rd = (ly[0] if ly else fe) + mat.lyo_cycle_h
            ins = first_free(units(mat.inspection_pool), max(rd, now_h), mat.inspection_h, H, mat.container)
            late = ins[0] - rd - lim_i if ins and lim_i else 0
            if ins and lim_p and mat.packaging_h:
                e = ins[0] + mat.inspection_h
                if mat.assembly_h:
                    a = first_free(units("ASSEMBLY"), max(e, lb.get("asm", 0)), mat.assembly_h, H)
                    e2 = a[0] + mat.assembly_h if a else e
                else:
                    e2 = e
                pk = first_free(units(mat.packaging_pool), max(e2, lb.get("pack", 0)), mat.packaging_h, H)
                if pk:
                    late = max(late, pk[0] - e - lim_p)
            if late > 0:
                fill_lo = fs + late
                continue
        if hold_aware and "fill_s" not in fixed and "filt_s" not in fixed and fe - fl_e > P["max_filter_to_fill_end_h"]:
            want_f = fe - P["max_filter_to_fill_end_h"] - P["filtration_h"]  # filtration as late as the hold needs
            if "comp_s" in fixed:  # compounded already: only as late as the bioburden hold allows
                want_f = min(want_f, ce + P["max_compound_to_filter_h"])
            moved = False
            if want_f > f_lo and (want_f <= ce + P["max_compound_to_filter_h"] or "comp_s" in fixed):
                f_lo, moved = want_f, True
            elif "comp_s" not in fixed:
                want_c = want_f - P["max_compound_to_filter_h"] - prod.compounding_h
                if want_c > c_lo:
                    c_lo, f_lo, moved = want_c, want_f, True
            if moved:
                continue
        v_end = (fl_e if has_recv else fe) + clean
        if "comp_s" in fixed:  # executed: the vessel it ran in (not reported: one free then, else any allowed)
            vu = fu.get("vessel")
            if vu not in ds.units:
                hit = first_free(units("VESSEL"), cs, v_end - cs, cs)
                vu = hit[1] if hit else units("VESSEL")[0]
        else:
            hit = first_free(units("VESSEL"), cs, v_end - cs, cs)
            if hit is None:  # the bulk would wait too long in this vessel: start compounding later
                c_lo = cs + 1
                continue
            vu = hit[1]
        recv = None
        if has_recv:
            if "filt_s" in fixed:
                recv = step("filt_s", "recv", "RECV", fl_s, fe + clean - fl_s)
            else:
                recv = first_free(units("RECV"), fl_s, fe + clean - fl_s, fl_s)
                if recv is None:  # no storage vessel free for this bulk yet: filtration (or compounding) later
                    if "comp_s" in fixed:
                        f_lo = fl_s + 1
                    else:
                        c_lo = cs + 1
                    continue
        break
    else:
        return None
    line = ds.lines[lid]
    n = line_state[lid][1] + 1
    after = line.clean_h + (line.ext_clean_h if n % camp == 0 else 0)
    iv(lid).append((fs - setup, fe + after, None))
    line_state[lid] = [max(line_state[lid][0], fe + after), n, mat.container]
    iv(tu).append((ts, te + tc, None))
    iv(du).append((ds_, de, None))
    iv(vu).append((cs, v_end, None))
    out.update({"thaw_s": ts, "thaw_unit": tu, "disp_s": ds_, "disp_unit": du, "comp_s": cs, "vessel_unit": vu,
                "filt_s": fl_s, "fill_s": fs, "fill_d": fd, "line_id": lid})
    if recv is not None:
        out["recv_unit"] = recv[1]
        iv(recv[1]).append((fl_s, fe + clean, None))
    ready = fe
    if mat.is_lyo:
        occ_l = mat.lyo_cycle_h + P["lyo_turnaround_h"]
        ly = step("lyo_s", "lyo", "LYO", fe, occ_l)
        if ly is None:
            return None
        out["lyo_s"], out["lyo_unit"] = ly
        iv(ly[1]).append((ly[0], ly[0] + occ_l, None))
        ready = ly[0] + mat.lyo_cycle_h
    ins = step("insp_s", "insp", mat.inspection_pool, ready, mat.inspection_h, mat.container)
    if ins is None:
        return None
    out["insp_s"], out["insp_unit"] = ins
    iv(ins[1]).append((ins[0], ins[0] + mat.inspection_h, mat.container))
    end = ins[0] + mat.inspection_h
    if mat.assembly_h:
        a = step("asm_s", "asm", "ASSEMBLY", max(end, lb.get("asm", 0)), mat.assembly_h)
        if a is None:
            return None
        out["asm_s"], out["asm_unit"] = a
        iv(a[1]).append((a[0], a[0] + mat.assembly_h, None))
        end = a[0] + mat.assembly_h
    if mat.packaging_h:
        pk = step("pack_s", "pack", mat.packaging_pool, max(end, lb.get("pack", 0)), mat.packaging_h)
        if pk is None:
            return None
        out["pack_s"], out["pack_unit"] = pk
        iv(pk[1]).append((pk[0], pk[0] + mat.packaging_h, None))
    return out


def _greedy(ds: Dataset, mats: list, lines_ok: list, lbs: list, m_start_h: int, H: int, dt,
            line_start: dict | None = None, dues: list | None = None, extra_busy: dict | None = None,
            line_seed: dict | None = None, order_nos: list | None = None, pre: list | None = None,
            hold_aware: bool = True) -> dict | None:
    """Serial schedule generation used as a warm start for CP-SAT.

    Orders are placed one at a time (earliest due date first, then lyophilised, longest cycles) at the
    earliest time where the whole chain fits. lbs[i] holds lower bounds per step
    (material release, "not before"). Returns {index: placement} or None.

    pre: batches already in process, placed first: [{"mat", "lines_ok", "lb", "fixed", "fixed_units",
    "order_no", "now_h"}]. Their executed steps stay where and when they ran, the remaining steps go to the
    earliest free time after their predecessor (hold times may already be broken, so they do not limit the
    search). Their placements are returned under ("pre", j); None for a batch that does not fit.
    """
    P = ds.params
    camp = int(P["campaign_size"])
    has_recv = bool(ds.units_in("RECV"))  # data without storage vessels: the bulk stays in the compounding vessel
    busy = {}

    co_fill = int(P.get("fill_changeover_h", 0))
    co_vi = int(P.get("inspection_changeover_h", 0))
    lim_i, lim_p = int(P.get("max_fill_to_inspect_h") or 0), int(P.get("max_inspect_to_pack_h") or 0)

    def iv(r):
        if r not in busy:
            busy[r] = [(a, b, None) for a, b in dt(r)] + list((extra_busy or {}).get(r, []))
        return busy[r]

    def earliest(u, s, dur, latest, tag=None):
        """Earliest start >= s; with a tag (container), keep a changeover gap to other containers."""
        t = s
        while t <= latest:
            clash = []
            for a, b, tg in iv(u):
                pad = co_vi if tag and tg and tg != tag else 0
                if a < t + dur + pad and t < b + pad:
                    clash.append(b + pad)
            if not clash:
                return t
            t = max(clash)
        return None

    def first_free(units, s, dur, latest, tag=None):
        best = None
        for u in units:
            t = earliest(u, s, dur, latest, tag)
            if t is not None and (best is None or t < best[0]):
                best = (t, u)
        return best

    line_start = line_start or {}
    line_state = {lid: [m_start_h, int(line_start.get(lid, {}).get("count", 0)), line_start.get(lid, {}).get("container")]
                  for lid in ds.lines}  # next free, batches so far, last container
    for lid, fills in (line_seed or {}).items():  # fills of batches already in process come first
        line = ds.lines[lid]
        for fs, fe, cont in sorted(fills):
            n = line_state[lid][1] + 1
            after = line.clean_h + (line.ext_clean_h if n % camp == 0 else 0)
            line_state[lid] = [max(line_state[lid][0], fe + after), n, cont]
    prods = [ds.products[m.product_id] for m in mats]
    out = {}
    for j, q in enumerate(pre or []):
        out[("pre", j)] = _place_in_process(ds, q, H, iv, earliest, first_free, line_state, camp, co_fill, has_recv,
                                            hold_aware)
    dues = dues or [None] * len(mats)
    order = sorted(range(len(mats)), key=lambda i: (dues[i] if dues[i] is not None else H,
                                                    not mats[i].is_lyo,
                                                    -mats[i].lyo_cycle_h,
                                                    -prods[i].thaw_h))
    for i in order:
        mat, prod, lb = mats[i], prods[i], lbs[i]
        no = order_nos[i] if order_nos else None
        units = lambda pool: ds.units_for(pool, no)
        lyo_occ = mat.lyo_cycle_h + P["lyo_turnaround_h"]
        placed, t = None, lb.get("thaw", 0)
        while placed is None and t <= H:
            th = first_free(units("THAW"), t, prod.thaw_h + int(P.get("thaw_clean_h", 0)), H)
            if th is None:
                return None
            ts, tu = th
            te = ts + prod.thaw_h
            d = first_free(units("DISP"), max(te, m_start_h, lb.get("disp", 0)), P["dispensing_h"],
                           te + P["max_thaw_to_dispense_h"])
            if d is not None:
                d_s, du = d
                de = d_s + P["dispensing_h"]
                for cs in range(de, de + P["max_dispense_to_compound_h"] + 1):
                    ce = cs + prod.compounding_h
                    fl_s, fl_e = ce, ce + P["filtration_h"]  # filtration straight after compounding
                    best = None
                    for lid in lines_ok[i]:
                        line = ds.lines[lid]
                        fd = line.fill_h(mat)
                        after = line.clean_h + (line.ext_clean_h if (line_state[lid][1] + 1) % camp == 0 else 0)
                        last_c = line_state[lid][2]
                        setup = co_fill if last_c and last_c != mat.container else 0
                        t0 = earliest(lid, max(fl_e, line_state[lid][0] + setup, lb.get("fill", 0)) - setup,
                                      fd + after + setup, fl_e + P["max_filter_to_fill_end_h"] - fd - setup)
                        if t0 is None:
                            continue
                        fs = t0 + setup
                        fe = fs + fd
                        v_end = (fl_e if has_recv else fe) + P["vessel_clean_h"]  # compounding vessel free again
                        vessel = first_free(units("VESSEL"), cs, v_end - cs, cs)
                        if vessel is None:
                            continue
                        recv = None
                        if has_recv:  # the filtered bulk waits in a storage vessel until the fill has ended
                            recv = first_free(units("RECV"), fl_s, fe + P["vessel_clean_h"] - fl_s, fl_s)
                            if recv is None:
                                continue
                        lyo, ready = None, fe
                        if mat.is_lyo:
                            lyo = first_free(units("LYO"), fe, lyo_occ, fe + P["max_fill_to_lyo_h"])
                            if lyo is None:
                                continue
                            ready = lyo[0] + mat.lyo_cycle_h
                        insp = first_free(units(mat.inspection_pool), ready, mat.inspection_h,
                                          ready + lim_i if lim_i else H, mat.container)
                        if insp is None:
                            continue
                        end, asm, pack = insp[0] + mat.inspection_h, None, None
                        if mat.assembly_h:
                            asm = first_free(units("ASSEMBLY"), max(end, lb.get("asm", 0)), mat.assembly_h, H)
                            if asm is None:
                                continue
                            end = asm[0] + mat.assembly_h
                        if mat.packaging_h:
                            pack = first_free(units(mat.packaging_pool), max(end, lb.get("pack", 0)), mat.packaging_h,
                                              insp[0] + mat.inspection_h + lim_p if lim_p else H)
                            if pack is None:
                                continue
                            end = pack[0] + mat.packaging_h
                        cand = (end, fe, lid, fs, fd, after, vessel, lyo, insp, asm, pack, setup, recv, v_end)
                        if best is None or cand[:2] < best[:2]:
                            best = cand
                    if best is not None:
                        _, fe, lid, fs, fd, after, (vs, vu), lyo, (is_, iu), asm, pack, setup, recv, v_end = best
                        placed = {"thaw_s": ts, "thaw_unit": tu, "disp_s": d_s, "disp_unit": du,
                                  "comp_s": cs, "vessel_unit": vu, "filt_s": fl_s, "fill_s": fs, "fill_d": fd,
                                  "line_id": lid, "slot": line_state[lid][1], "insp_s": is_, "insp_unit": iu}
                        iv(tu).append((ts, te + int(P.get("thaw_clean_h", 0)), None))
                        iv(du).append((d_s, de, None))
                        iv(vu).append((cs, v_end, None))
                        if recv is not None:
                            placed["recv_unit"] = recv[1]
                            iv(recv[1]).append((fl_s, fe + P["vessel_clean_h"], None))
                        iv(lid).append((fs - setup, fe + after, None))
                        iv(iu).append((is_, is_ + mat.inspection_h, mat.container))
                        if lyo is not None:
                            placed["lyo_s"], placed["lyo_unit"] = lyo
                            iv(lyo[1]).append((lyo[0], lyo[0] + lyo_occ, None))
                        if asm is not None:
                            placed["asm_s"], placed["asm_unit"] = asm
                            iv(asm[1]).append((asm[0], asm[0] + mat.assembly_h, None))
                        if pack is not None:
                            placed["pack_s"], placed["pack_unit"] = pack
                            iv(pack[1]).append((pack[0], pack[0] + mat.packaging_h, None))
                        line_state[lid] = [fe + after, line_state[lid][1] + 1, mat.container]
                        break
            if placed is None:
                t = ts + 1
        if placed is None:
            return None
        out[i] = placed
    return out


def never_plannable(ds: Dataset, order_no: str | None, mat, fixed: dict, P: dict, has_recv: bool) -> str | None:
    """Why an order can never be planned, whatever else is in the plan: a step without any allowed unit
    or line, or a hold limit shorter than the steps it must cover. None if there is no such reason."""
    if "fill_s" not in fixed and not any(ds.can_fill(l, mat) for l in ds.lines.values()):
        return f"no filling line can fill {mat.fmt} (production versions)"
    pools = [("THAW", "thaw_s"), ("DISP", "disp_s"), ("VESSEL", "comp_s"), ("RECV" if has_recv else None, "filt_s"),
             ("LYO" if mat.is_lyo else None, "lyo_s"), (mat.inspection_pool, "insp_s"),
             ("ASSEMBLY" if mat.assembly_h else None, "asm_s"), (mat.packaging_pool if mat.packaging_h else None, "pack_s")]
    for pool, key in pools:
        if pool and key not in fixed and not ds.units_for(pool, order_no):
            return f"no {pool} unit it may use (equipment matrix or SAP order)"
    lines = [l for l in ds.lines.values() if ds.can_fill(l, mat)]
    if lines and "fill_s" not in fixed and "filt_s" not in fixed:
        fill = min(l.fill_h(mat) for l in lines)
        if fill > P["max_filter_to_fill_end_h"]:
            return (f"filling takes at least {fill} h, longer than the sterile bulk hold "
                    f"({P['max_filter_to_fill_end_h']} h, filtration end → fill end)")
    lim_p = int(P.get("max_inspect_to_pack_h") or 0)
    if lim_p and mat.packaging_h and mat.assembly_h > lim_p and "pack_s" not in fixed:
        return f"assembly ({mat.assembly_h} h) longer than the inspection → packaging hold ({lim_p} h)"
    return None


def _fill_done(ds: Dataset, fixed: dict, prev: dict | None, mat, now_h) -> bool:
    """The fill started before now (reported or executed): it is history for the line sequence."""
    return "fill_s" in fixed and bool(prev) and prev.get("line_id") in ds.lines and now_h is not None


def _hold_already_broken(fixed: dict, prod, mat, P: dict, now_h, lines_ok: list) -> set:
    """Holds of a batch in process that its reported (fixed) steps already make impossible: the next
    step cannot start before now any more. Only these holds are relaxed (and the excess reported);
    all other holds of the batch stay hard."""
    out = set()
    if not fixed or now_h is None:
        return out
    if "thaw_s" in fixed and "disp_s" not in fixed and fixed["thaw_s"] + prod.thaw_h + P["max_thaw_to_dispense_h"] < now_h:
        out.add("thawhold")
    if "disp_s" in fixed and "comp_s" not in fixed and fixed["disp_s"] + P["dispensing_h"] + P["max_dispense_to_compound_h"] < now_h:
        out.add("disphold")
    if "comp_s" in fixed and "filt_s" not in fixed and fixed["comp_s"] + prod.compounding_h + P["max_compound_to_filter_h"] < now_h:
        out.add("biohold")
    if "filt_s" in fixed and "fill_s" not in fixed and fixed["filt_s"] + P["filtration_h"] + P["max_filter_to_fill_end_h"] < now_h + 1:
        out.add("sterilehold")
    return out


# --------------------------------------------------------------------------- solve
HOLD_PARAM = {"thawhold": "max_thaw_to_dispense_h", "disphold": "max_dispense_to_compound_h",
              "biohold": "max_compound_to_filter_h", "sterilehold": "max_filter_to_fill_end_h",
              "lyohold": "max_fill_to_lyo_h", "insphold": "max_fill_to_inspect_h",
              "packhold": "max_inspect_to_pack_h"}
# the step whose end starts each hold (its start key)
HOLD_OPENER = {"thawhold": "thaw_s", "disphold": "disp_s", "biohold": "comp_s", "sterilehold": "filt_s",
               "lyohold": "fill_s", "insphold": "fill_s", "packhold": "insp_s"}
HOLD_LABEL = {"thawhold": "thawed drug substance → dispensing", "disphold": "dispensing → compounding",
              "biohold": "bioburden hold (compounding → filtration)",
              "sterilehold": "sterile bulk hold (filtration → end of fill)", "lyohold": "filling → freeze dryer",
              "insphold": "filling → visual inspection", "packhold": "visual inspection → packaging"}

def limit_det(solver, det: float | None) -> None:
    """Stop at a deterministic time instead of the wall clock, with a fixed seed and interleaved search, so
    that the run does not depend on machine load. With one worker CP-SAT then returns the same solution on
    every run; with several (interleaved) almost always, but not guaranteed (OR-Tools 9.15)."""
    if det is None:
        return
    solver.parameters.max_time_in_seconds = 1e7
    solver.parameters.max_deterministic_time = det
    solver.parameters.random_seed = 0
    solver.parameters.interleave_search = True


def solve_operational(
    ds: Dataset,
    start: datetime,
    orders: list,
    time_limit_s: float = 60,
    fix_lines: bool = False,
    horizon_days: int | None = None,
    workers: int = 8,
    reservations: dict | None = None,
    hint: dict | None = None,
    now: datetime | None = None,
    line_start: dict | None = None,
    warm: bool = True,
    warm_start: str = "aware",
    label: str = "window",
    slack_days: int = 28,
    det_time: float | None = None,
) -> OperationalResult:
    """orders: [Order] or [(material, planned_line)].
    reservations: {order_no: items} from materials.reserve (computed here if None).
    hint: {order_no: previous placement in model hours} to warm-start a re-optimisation.
    now: planning time; steps of `hint` that started before it are executed and stay fixed,
         everything else starts at or after it.
    line_start: {line: {"container": c, "count": n}} state the lines start with.
    start: beginning of the window (normally "now"); the window covers horizon_days, orders may
    finish up to slack_days later.
    det_time: if set, every solve stops at CP-SAT's deterministic time (budget split like time_limit_s)
    instead of the wall clock, so the plan does not depend on machine load (see limit_det).
    warm_start: "aware" (default), "naive" (batches in process placed as early as possible, ignoring hold
    times) or "none" (no solution hint); the last two exist only to evaluate the warm start."""
    P = ds.params
    pre = int(P["pre_thaw_h"])  # look-back: steps that ran before the window stay visible and fixed
    has_recv = bool(ds.units_in("RECV"))  # data without storage vessels: the bulk stays in the compounding vessel

    def margin_h(param):
        """Safety margin of a hold time in whole hours: hold_margin_pct of the limit, rounded up, so that
        at least that share is kept (a 2 h hold gets 1 h; rounding down would give none)."""
        x = int(P[param]) * float(P.get("hold_margin_pct", 0)) / 100
        return math.ceil(x - 1e-9) if x > 0 else 0

    days = int(horizon_days or P.get("horizon_days", 42))
    start = start.replace(minute=0, second=0, microsecond=0)
    origin = start - timedelta(hours=pre)
    H = pre + (days + slack_days) * 24
    m_start_h = pre
    m_end_h = pre + days * 24
    LO = -24 * 21  # steps of in-process orders may lie before the window (executed, fixed)
    strict = P.get("material_policy", "strict") == "strict"
    orders = as_orders(label, orders)
    month = label
    notes, unscheduled = [], []

    if reservations is None:
        by_due = sorted(orders, key=lambda o: (o.due or datetime.max, o.order_no))  # earlier due dates draw first
        reservations = reserve(ds, "", [(o.order_no, o.material) for o in by_due]) if ds.bom else {}

    def to_h(d: datetime | None, ceil=True):
        if d is None:
            return None
        x = (d - origin).total_seconds() / 3600
        return max(0, math.ceil(x) if ceil else math.floor(x))

    downtime = {}

    clip_h = to_h(now) if now is not None and now > origin else None

    def dt(res):
        # before now, history wins: downtime only constrains what is still to be scheduled
        if res not in downtime:
            ws = _int_windows(ds, res, origin, H)
            if clip_h is not None:
                ws = [(max(a, clip_h), b) for a, b in ws if b > clip_h]
            downtime[res] = ws
        return downtime[res]

    # ---- per-order inputs: lower bounds from materials and planner decisions
    prepared = []
    line_start = line_start or {}
    now_h = to_h(now) if now is not None and now > origin else None
    for o in orders:
        mat = ds.materials[o.material]
        items = reservations.get(o.order_no, [])
        ready = step_ready(items) if strict else {}
        short = [it for it in items if it["ready"] is None]
        if strict and short:
            unscheduled.append({"order_no": o.order_no, "material": o.material,
                                "reason": "shortage: " + ", ".join(f"{it['component']} ({it['shortage']:g} {it['uom']})" for it in short)})
            continue
        lb = {"thaw": to_h(ready.get("THAW")) or 0, "disp": to_h(ready.get("DISPENSING")) or 0,
              "fill": to_h(ready.get("FILLING")) or 0, "asm": to_h(ready.get("ASSEMBLY")) or 0,
              "pack": to_h(ready.get("PACKAGING")) or 0}
        if not mat.assembly_h:  # no assembly step: its components gate packaging
            lb["pack"] = max(lb["pack"], lb["asm"])
        lb["insp"] = 0
        # executed steps (started before now) stay where they are; everything else waits for now and holds
        prev = (hint or {}).get(o.order_no) if now_h is not None else None
        # confirmed steps (exact_end) are executed even when their start rounds up to now
        conf_keys = (prev or {}).get("exact_end", {})
        fixed = {k: prev[k] for k in STEP_KEYS if prev and k in prev and (prev[k] < now_h or k in conf_keys)}
        fixed_units = {key: prev[uk] for key, uk in UNIT_KEYS.items() if prev and uk in prev} if fixed else {}
        hold_h = to_h(o.hold_until)
        for key, lbk in LB_OF_STEP.items():
            if key in fixed:
                lb[lbk] = LO
            else:  # not yet started: not before now (or the window start), nor before a hold ends
                lb[lbk] = max(lb[lbk], now_h if now_h is not None else (0 if lbk == "thaw" else m_start_h), hold_h or 0)
        if fixed and any(prev[k] < LO for k in fixed):
            unscheduled.append({"order_no": o.order_no, "material": o.material,
                                "reason": "started more than 3 weeks ago and still not confirmed in SAP"})
            continue
        why = never_plannable(ds, o.order_no, mat, fixed, P, has_recv)
        if why:
            unscheduled.append({"order_no": o.order_no, "material": o.material, "reason": why})
            continue
        if hold_h is not None and hold_h > H - 24 * 7:
            unscheduled.append({"order_no": o.order_no, "material": o.material,
                                "reason": f"on hold until {o.hold_until:%Y-%m-%d}"})
            continue
        late = max(lb.values())
        if late > H - 24 * 7:
            unscheduled.append({"order_no": o.order_no, "material": o.material,
                                "reason": f"materials released only on {origin + timedelta(hours=late):%Y-%m-%d}"})
            continue
        lines_ok = [l.line_id for l in ds.lines.values() if ds.can_fill(l, mat)]
        if fix_lines and o.planned_line in lines_ok:
            lines_ok = [o.planned_line]
        lines_all = None
        if o.pin_line:
            if o.pin_line in lines_ok:
                lines_all = lines_ok if o.line_soft and len(lines_ok) > 1 else None
                lines_ok = [o.pin_line]
            else:
                notes.append(f"{o.order_no}: line {o.pin_line} cannot fill {mat.fmt}, pin ignored")
        pin_h = to_h(o.pin_fill_start, ceil=False)
        if pin_h is not None and pin_h < m_start_h:
            notes.append(f"{o.order_no}: pinned fill start before the window, moved to its start")
            pin_h = m_start_h
        nb_h = to_h(o.not_before)
        if nb_h is not None:
            lb["fill"] = max(lb["fill"], nb_h)
        if "fill_s" in fixed:
            lines_ok = [prev["line_id"]]
            pin_h, lines_all = None, None
        prepared.append({"o": o, "mat": mat, "prod": ds.products[mat.product_id], "lb": lb,
                         "lines_ok": lines_ok, "lines_all": lines_all, "pin_h": pin_h, "ready": ready, "fixed": fixed,
                         "fixed_units": fixed_units, "exact_end": (prev or {}).get("exact_end", {}) if fixed else {}, "target_h": to_h(o.target_fill_start, ceil=False),
                         "must_soft": _hold_already_broken(fixed, ds.products[mat.product_id], mat, P, now_h, lines_ok),
                         "fill_done": _fill_done(ds, fixed, prev, mat, now_h),
                         "insp_done": "insp_s" in fixed and fixed["insp_s"] + mat.inspection_h <= (now_h or 0),
                         "due_h": to_h(o.due, ceil=False)})

    if not prepared:
        raise RuntimeError("No process order can be scheduled: " + "; ".join(u["reason"] for u in unscheduled))

    def constrained(p):
        """planner moved or held the order: its previous position is no guide"""
        o = p["o"]
        return bool(o.pin_line or p["pin_h"] is not None or o.not_before or o.hold_until)

    def sym_key(p):
        o = p["o"]
        if constrained(p) or p["fixed"] or p["target_h"] is not None:
            return None
        return (o.material, tuple(p["lines_ok"]), tuple(sorted(p["lb"].items())))

    # greedy placement. With a previous schedule, batches already in process keep their old
    # placement and the greedy places all others around them (time has moved on, so the old
    # positions of not-yet-started batches are mostly outdated).
    # Frozen orders still where the previous schedule had them are kept the same way.
    def kept(p):
        # only batches in process: frozen orders that have not started go through the greedy, which places
        # pinned orders first at their pinned fill start (an old position can collide with what ran since)
        return bool(p["fixed"])
    inproc = [i for i, p in enumerate(prepared) if kept(p)] if (hint and warm) else []
    sub = [i for i in range(len(prepared)) if i not in inproc]
    # batches in process (steps executed) are placed afresh by the greedy around what already ran: their old
    # placement, with unconfirmed steps merely moved to "now", collides with other executed steps
    # furthest along first: what already ran (a filtered bulk in its storage vessel) claims its units first.
    # Equally far along: in the previous plan's fill order, which met the hold times (the first executed step
    # says little: two batches thawed together may compound a day apart, and the later one would take the line)
    def progress(i):
        p = prepared[i]
        old_fill = (hint.get(p["o"].order_no) or {}).get("fill_s")
        return (-len(p["fixed"]), old_fill if old_fill is not None else float("inf"), min(p["fixed"].values()))
    active = sorted((i for i in inproc if prepared[i]["fixed"]), key=progress)

    def old_spans(skip):
      extra, seed = {}, {}
      for i in inproc:
        if i in skip:
            continue
        p = prepared[i]
        r = hint.get(p["o"].order_no, {})
        mat, prod = p["mat"], p["prod"]
        spans = [("thaw_unit", "thaw_s", prod.thaw_h + int(P.get("thaw_clean_h", 0))), ("disp_unit", "disp_s", P["dispensing_h"]),
                 ("insp_unit", "insp_s", mat.inspection_h), ("asm_unit", "asm_s", mat.assembly_h),
                 ("pack_unit", "pack_s", mat.packaging_h)]
        if mat.is_lyo:
            spans.append(("lyo_unit", "lyo_s", mat.lyo_cycle_h + P["lyo_turnaround_h"]))
        for uk, sk, d in spans:
            if sk in DOWNSTREAM and sk not in p["fixed"]:
                continue  # not started: placed afresh (an outdated slot would block others and drift later)
            if uk in r and sk in r and d:
                extra.setdefault(r[uk], []).append((r[sk], r[sk] + d, mat.container if uk == "insp_unit" else None))
        if "fill_s" in r and "fill_d" in r and "line_id" in r:
            fe = r["fill_s"] + r["fill_d"]
            seed.setdefault(r["line_id"], []).append((r["fill_s"], fe, mat.container))
            split = "filt_s" in r and "recv_unit" in r  # bulk moved to a storage vessel at filtration
            if "vessel_unit" in r and "comp_s" in r:
                v_end = (r["filt_s"] + P["filtration_h"] if split else fe) + P["vessel_clean_h"]
                extra.setdefault(r["vessel_unit"], []).append((r["comp_s"], v_end, None))
            if split:
                extra.setdefault(r["recv_unit"], []).append((r["filt_s"], fe + P["vessel_clean_h"], None))
      return extra, seed

    pre = [{"mat": prepared[i]["mat"], "lines_ok": prepared[i]["lines_ok"], "lb": prepared[i]["lb"],
            "fixed": prepared[i]["fixed"], "fixed_units": prepared[i]["fixed_units"],
            "order_no": prepared[i]["o"].order_no, "now_h": now_h if now_h is not None else m_start_h,
            "fill_d": (hint.get(prepared[i]["o"].order_no) or {}).get("fill_d")} for i in active]
    greedy, pre_pl = None, {}
    if sub or active:
        lbs = []
        for i in sub:
            lb = dict(prepared[i]["lb"])
            if prepared[i]["pin_h"] is not None:
                lb["fill"] = max(lb["fill"], prepared[i]["pin_h"])
            lbs.append(lb)
        def greedy_run(pre_list, skip):
            extra, seed = old_spans(skip)
            return _greedy(ds, [prepared[i]["mat"] for i in sub], [prepared[i]["lines_ok"] for i in sub], lbs,
                           m_start_h, H, dt, line_start,
                           # pinned (frozen) orders first, so they get their spot; then earliest due date
                           [-10 ** 6 + prepared[i]["pin_h"] if prepared[i]["pin_h"] is not None else prepared[i]["due_h"]
                            for i in sub], extra, seed, [prepared[i]["o"].order_no for i in sub], pre=pre_list,
                           hold_aware=warm_start != "naive")
        g = greedy_run(pre, set(active))
        if g is not None and any(g.get(("pre", j)) is None for j in range(len(active))):
            g = greedy_run(None, set())  # an in-process batch does not fit: keep the old placements
        if g is not None:
            pre_pl = {active[j]: g.pop(("pre", j)) for j in range(len(active)) if ("pre", j) in g}
            g = {sub[j]: pl for j, pl in g.items()}
            groups = {}
            for i in sub:
                k = sym_key(prepared[i])
                groups.setdefault(k if k else ("solo", i), []).append(i)
            greedy = {}
            for idx in groups.values():
                for i, pl in zip(idx, sorted((g[j] for j in idx), key=lambda r: r["fill_s"])):
                    greedy[i] = pl

    # fills that already ended are history for the line: they block it (fill + cleaning) and set the
    # campaign count and container the remaining sequence starts from, instead of being re-sequenced
    # (reported sequences need not match the model's campaign numbering)
    line_start = {k: dict(v) for k, v in (line_start or {}).items()}
    camp_size = int(P["campaign_size"])
    done_events, blocked = [], {}
    for lid in ds.lines:
        done = sorted((p["fixed"]["fill_s"], p) for p in prepared if p["fill_done"] and p["lines_ok"] == [lid])
        if not done:
            continue
        line = ds.lines[lid]
        st0 = line_start.setdefault(lid, {"container": None, "count": 0})
        for idx, (fs, p) in enumerate(done):
            fe = fs + line.fill_h(p["mat"])
            st0["count"] = int(st0.get("count", 0)) + 1
            st0["container"] = p["mat"].container
            nxt = done[idx + 1][0] if idx + 1 < len(done) else None
            if nxt is not None:  # history decides: was there room for an extended cleaning?
                ext = nxt - fe >= line.clean_h + line.ext_clean_h
                end = min(fe + line.clean_h + (line.ext_clean_h if ext else 0), nxt)
            else:
                ext = st0["count"] % camp_size == 0
                end = fe + line.clean_h + (line.ext_clean_h if ext else 0)
            if ext:
                st0["count"] = 0
            blocked.setdefault(lid, []).append((fs, end))
            done_events.append({"line_id": lid, "kind": "fill", "start": fs, "end": fe, "batch_id": p["o"].order_no})
            done_events.append({"line_id": lid, "kind": "clean", "start": fe, "end": min(fe + line.clean_h, end),
                                "batch_id": p["o"].order_no})
            if end > fe + line.clean_h:
                done_events.append({"line_id": lid, "kind": "ext_clean", "start": fe + line.clean_h, "end": end,
                                    "batch_id": p["o"].order_no})
        st0["count"] %= camp_size

    H_run = H
    STEP_TEXT = {"thaw": "thawing", "disp": "dispensing", "fill": "filling", "insp": "inspection",
                 "asm": "assembly", "pack": "packaging"}

    def build(soft_pins: bool, soft_waits: bool = False, diag: dict | None = None):
        """The model. diag: diagnosis after a failure. The rules a planner or the data can change (earliest
        starts, holds, pins, executed steps, downtime, the window) are then switched by assumption
        literals, collected in diag {literal index: text}; there is no objective."""
        # in a diagnosis, the window is a switched rule too: the variables may run a year beyond it
        H = H_run + (24 * 365 if diag is not None else 0)
        model = cp_model.CpModel()
        unit_intervals = {u: [] for u in ds.units}
        batches = []

        def sw(text):
            """An assumption literal for one rule (diagnosis only), else None."""
            if diag is None:
                return None
            lit = model.NewBoolVar(f"rule_{len(diag)}")
            diag[lit.Index()] = text
            return lit

        def when(ct, lit):
            if lit is not None:
                ct.OnlyEnforceIf(lit)

        def at(h):
            return f"{origin + timedelta(hours=int(h)):%Y-%m-%d %H:%M}"

        def start_var(lbk, p, name):
            """Start variable of a step with its earliest start; in a diagnosis the earliest start is a rule."""
            lo = p["lb"][lbk]
            if diag is None or lo <= LO:
                return model.NewIntVar(lo, H, name)
            o = p["o"]
            if (now_h is not None and lo == now_h) or lo == (m_start_h if lbk != "thaw" else 0):
                return model.NewIntVar(lo, H, name)  # now and the window start are facts, not rules to change
            x = model.NewIntVar(LO, H, name)
            if o.hold_until is not None and lo == to_h(o.hold_until):
                why = "the order is on hold"
            elif lbk == "fill" and o.not_before is not None and lo == to_h(o.not_before):
                why = "not-before date"
            else:
                why = "material release"
            when(model.Add(x >= lo), sw(f"{o.order_no}: {STEP_TEXT[lbk]} not before {at(lo)} ({why})"))
            return x
        for p in prepared:
            if soft_pins and p["lines_all"]:
                # frozen order whose pins cannot all be met: its line becomes a target too, so it can move to
                # another line instead of waiting out a shutdown or maintenance on its own (stages only relax)
                p["lines_ok"] = p["lines_all"]
            o, mat, prod, lb = p["o"], p["mat"], p["prod"], p["lb"]
            bid = o.order_no
            b = {"p": p, "v": {}, "lits": {}}
            v = b["v"]

            def choose(pool, start, size, end, key, b=b, bid=bid, p=p, virtual=False):
                lits = {}
                if virtual:  # last resort: a unit outside the plan (its occupancy is not modelled), reported
                    lits[None] = model.NewBoolVar(f"{bid}_{key}_unknown")
                    b.setdefault("unknown_units", []).append(lits[None])
                units = ds.units_for(pool, p["o"].order_no)  # a unit named in the SAP order, or the whole pool
                done_u = p["fixed_units"].get(key) if STEP_OF_UNIT.get(key) in p["fixed"] else None
                if done_u and done_u not in units and done_u in ds.units:  # what already ran wins
                    units = units + [done_u]
                for u in units:
                    lit = model.NewBoolVar(f"{bid}_{key}_{u}")
                    unit_intervals[u].append(model.NewOptionalIntervalVar(start, size, end, lit, f"{bid}_{key}_{u}_iv"))
                    lits[u] = lit
                model.AddExactlyOne(lits.values())
                b["lits"][key] = lits

            v["thaw_s"] = start_var("thaw", p, f"{bid}_ts")
            v["thaw_e"] = model.NewIntVar(LO, H, f"{bid}_te")
            tc = int(P.get("thaw_clean_h", 0))  # the thaw unit is blocked until it is cleaned
            v["thaw_busy_e"] = model.NewIntVar(LO, H, f"{bid}_tbe")
            model.Add(v["thaw_busy_e"] == v["thaw_e"] + tc)
            choose("THAW", v["thaw_s"], prod.thaw_h + tc, v["thaw_busy_e"], "thaw")
            v["disp_s"] = start_var("disp", p, f"{bid}_ds")
            v["disp_e"] = model.NewIntVar(LO, H, f"{bid}_de")
            model.Add(v["disp_s"] >= v["thaw_e"])
            # maximum waits; for batches already in process they may become soft as a last resort
            def max_wait(expr, limit, name, b=b, p=p, opener=None):
                """limit = start of the hold + validated maximum. The validated limit is hard; the safety
                margin below it is a strong preference, so a batch that runs into it is planned and
                reported instead of making the plan infeasible. When the hold started with a confirmed
                operation, the deadline is its exact end (minutes) plus the limit, rounded down."""
                opener = opener or HOLD_OPENER[name]
                if opener in p["fixed"] and opener in p["exact_end"]:
                    limit = math.floor(p["exact_end"][opener] + int(P[HOLD_PARAM[name]]) + 1e-9)
                ex = 0
                if (soft_waits and p["fixed"]) or name in p["must_soft"]:
                    ex = model.NewIntVar(0, H, f"{bid}_{name}_excess")
                    b.setdefault("excess", []).append(ex)
                when(model.Add(expr <= limit + ex),
                     sw(f"{bid}: {HOLD_LABEL[name]} at most {P[HOLD_PARAM[name]]} h"))
                m = margin_h(HOLD_PARAM[name])
                if m > 0 and diag is None:  # the margin is a preference, never the reason for no plan
                    use = model.NewIntVar(0, m, f"{bid}_{name}_margin")
                    model.Add(expr <= limit - m + use + ex)
                    b.setdefault("margin", []).append((name, use))

            max_wait(v["disp_s"], v["thaw_e"] + P["max_thaw_to_dispense_h"], "thawhold")
            choose("DISP", v["disp_s"], P["dispensing_h"], v["disp_e"], "disp")
            v["comp_s"] = model.NewIntVar(LO, H, f"{bid}_cs")
            v["comp_e"] = model.NewIntVar(LO, H, f"{bid}_ce")
            model.Add(v["comp_e"] == v["comp_s"] + prod.compounding_h)
            model.Add(v["comp_s"] >= v["disp_e"])
            max_wait(v["comp_s"], v["disp_e"] + P["max_dispense_to_compound_h"], "disphold")
            # microbial filtration: compounding vessel -> storage vessel
            v["filt_s"] = model.NewIntVar(LO, H, f"{bid}_ls_f")
            v["filt_e"] = model.NewIntVar(LO, H, f"{bid}_fe_f")
            model.Add(v["filt_e"] == v["filt_s"] + P["filtration_h"])
            model.Add(v["filt_s"] >= v["comp_e"])
            max_wait(v["filt_s"], v["comp_e"] + P["max_compound_to_filter_h"], "biohold")
            fill_opts = sorted({ds.lines[l].fill_h(mat) for l in p["lines_ok"]})
            v["fill_s"] = start_var("fill", p, f"{bid}_fs")
            v["fill_d"] = model.NewIntVarFromDomain(cp_model.Domain.FromValues(fill_opts), f"{bid}_fd")
            v["fill_e"] = model.NewIntVar(LO, H, f"{bid}_fe")
            model.Add(v["fill_e"] == v["fill_s"] + v["fill_d"])
            model.Add(v["fill_s"] >= v["filt_e"])
            max_wait(v["fill_e"], v["filt_e"] + P["max_filter_to_fill_end_h"], "sterilehold")
            if p["pin_h"] is not None:
                if soft_pins:
                    b["dev"] = model.NewIntVar(0, H, f"{bid}_dev")
                    model.Add(b["dev"] >= v["fill_s"] - p["pin_h"])
                    model.Add(b["dev"] >= p["pin_h"] - v["fill_s"])
                else:
                    when(model.Add(v["fill_s"] == p["pin_h"]),
                         sw(f"{bid}: fill start pinned to {at(p['pin_h'])}"))
            # compounding vessel: until filtration has ended and it is cleaned; storage vessel: from filtration
            # until the fill has ended and it is cleaned (without storage vessels the bulk stays until the fill)
            v["vessel_e"] = model.NewIntVar(LO, H, f"{bid}_ve")
            model.Add(v["vessel_e"] == (v["filt_e"] if has_recv else v["fill_e"]) + P["vessel_clean_h"])
            v["vessel_d"] = model.NewIntVar(0, H, f"{bid}_vd")
            # confirmed compoundings whose vessel occupancies contradict each other (two batches confirmed on
            # one vessel at once): in the last stage the occupancy is not enforced, the conflict is reported
            choose("VESSEL", v["comp_s"], v["vessel_d"], v["vessel_e"], "vessel",
                   virtual=soft_waits and "comp_s" in p["fixed"])
            if has_recv:
                v["recv_e"] = model.NewIntVar(LO, H, f"{bid}_re")
                model.Add(v["recv_e"] == v["fill_e"] + P["vessel_clean_h"])
                v["recv_d"] = model.NewIntVar(0, H, f"{bid}_rd")
                # confirmed filtrations whose storage vessels cannot all be free any more (fills ran late,
                # contradictory confirmations): in the last stage the bulk may sit in an unknown vessel
                choose("RECV", v["filt_s"], v["recv_d"], v["recv_e"], "recv",
                       virtual=soft_waits and "filt_s" in p["fixed"])
            if mat.is_lyo:
                v["lyo_s"] = model.NewIntVar(LO, H, f"{bid}_ls")
                v["lyo_busy_e"] = model.NewIntVar(LO, H, f"{bid}_lbe")
                model.Add(v["lyo_s"] >= v["fill_e"])
                max_wait(v["lyo_s"], v["fill_e"] + P["max_fill_to_lyo_h"], "lyohold")
                choose("LYO", v["lyo_s"], mat.lyo_cycle_h + P["lyo_turnaround_h"], v["lyo_busy_e"], "lyo")
                ready = v["lyo_s"] + mat.lyo_cycle_h
            else:
                ready = v["fill_e"]
            v["insp_s"] = start_var("insp", p, f"{bid}_is")
            v["insp_e"] = model.NewIntVar(LO, H, f"{bid}_ie")
            model.Add(v["insp_s"] >= ready)
            if int(P.get("max_fill_to_inspect_h") or 0):  # optional: ready (fill or freeze drying end) -> inspection
                max_wait(v["insp_s"], ready + P["max_fill_to_inspect_h"], "insphold",
                         opener="lyo_s" if mat.is_lyo else "fill_s")
            choose(mat.inspection_pool, v["insp_s"], mat.inspection_h, v["insp_e"], "insp")
            last = v["insp_e"]
            if mat.assembly_h:
                v["asm_s"] = start_var("asm", p, f"{bid}_as")
                v["asm_e"] = model.NewIntVar(LO, H, f"{bid}_ae")
                model.Add(v["asm_s"] >= last)
                choose("ASSEMBLY", v["asm_s"], mat.assembly_h, v["asm_e"], "asm")
                last = v["asm_e"]
            if mat.packaging_h:
                v["pack_s"] = start_var("pack", p, f"{bid}_ps")
                v["pack_e"] = model.NewIntVar(LO, H, f"{bid}_pe")
                model.Add(v["pack_s"] >= last)
                if int(P.get("max_inspect_to_pack_h") or 0):  # optional: inspection end -> packaging (spans assembly)
                    max_wait(v["pack_s"], v["insp_e"] + P["max_inspect_to_pack_h"], "packhold")
                choose(mat.packaging_pool, v["pack_s"], mat.packaging_h, v["pack_e"], "pack")
                last = v["pack_e"]
            b["end"] = last
            if p["due_h"] is not None:  # finishing after the SAP due date costs per hour
                b["tard"] = model.NewIntVar(0, H, f"{bid}_tard")
                model.Add(b["tard"] >= last - p["due_h"])
            # executed steps: exactly as before, on the same units
            done_lit = sw(f"{bid}: steps already run or confirmed in SAP stay as reported") if p["fixed"] else None
            for key, val in p["fixed"].items():
                if key in v:
                    when(model.Add(v[key] == int(val)), done_lit)
            for key, u in p["fixed_units"].items():
                if STEP_OF_UNIT[key] in p["fixed"] and u in b["lits"].get(key, {}):
                    lk = b["lits"][key]  # the unit it ran on, or (last stage) its occupancy not enforced
                    model.Add(lk[u] + lk[None] == 1 if None in lk else lk[u] == 1)
            # stability: moving a published order costs a little per hour
            if p["target_h"] is not None and p["pin_h"] is None and "fill_s" not in p["fixed"]:
                b["drift"] = model.NewIntVar(0, H, f"{bid}_drift")
                model.Add(b["drift"] >= v["fill_s"] - p["target_h"])
                model.Add(b["drift"] >= p["target_h"] - v["fill_s"])
            batches.append(b)

        # ---- filling lines: positional sequencing with cleaning, campaigns and changeovers
        camp = int(P["campaign_size"])
        assign, slots, changeovers = {}, {}, []
        for l in ds.lines.values():
            cand = [i for i, b in enumerate(batches) if l.line_id in b["p"]["lines_ok"] and not b["p"]["fill_done"]]
            for i, b in enumerate(batches):
                if b["p"]["fill_done"] and b["p"]["lines_ok"] == [l.line_id]:
                    model.Add(b["v"]["fill_d"] == l.fill_h(b["p"]["mat"]))
            if not cand:
                continue
            line_ivs, prev = [], None
            slots[l.line_id] = []
            fh = {i: l.fill_h(batches[i]["p"]["mat"]) for i in cand}
            maxd = max(fh.values())
            cont = {i: batches[i]["p"]["mat"].container for i in cand}
            types = sorted(set(cont.values()))
            start_c = line_start.get(l.line_id, {}).get("container")
            offset = int(line_start.get(l.line_id, {}).get("count", 0))
            needs_co = len(types) > 1 or (start_c and set(types) != {start_c})
            co = int(P.get("fill_changeover_h", 0)) if needs_co else 0
            prev_x = None
            for k in range(len(cand)):
                used = model.NewBoolVar(f"{l.line_id}_u{k}")
                lits = []
                for i in cand:
                    a = model.NewBoolVar(f"a_{i}_{l.line_id}_{k}")
                    assign[i, l.line_id, k] = a
                    lits.append((i, a))
                model.Add(sum(a for _, a in lits) == used)
                S = model.NewIntVar(LO, H, f"{l.line_id}_S{k}")
                D = model.NewIntVar(0, maxd, f"{l.line_id}_D{k}")
                model.Add(D == sum(a * fh[i] for i, a in lits))
                for i, a in lits:
                    model.Add(batches[i]["v"]["fill_s"] == S).OnlyEnforceIf(a)
                    model.Add(batches[i]["v"]["fill_d"] == fh[i]).OnlyEnforceIf(a)
                after = l.clean_h + (l.ext_clean_h if (k + 1 + offset) % camp == 0 else 0)
                # container of this slot, and a changeover if it differs from the previous slot
                x = {t: sum(a for i, a in lits if cont[i] == t) for t in types}
                ch = None
                if co and prev_x is not None:
                    ch = model.NewBoolVar(f"{l.line_id}_co{k}")
                    for t in types:
                        model.Add(ch >= prev_x[t] - x[t] + used - 1)
                    changeovers.append(ch)
                elif co and start_c:  # first slot: changeover from the container the line ended with
                    ch = model.NewBoolVar(f"{l.line_id}_co{k}")
                    model.Add(ch >= used - (x[start_c] if start_c in x else 0))
                    changeovers.append(ch)
                prev_x = x
                setup = co * ch if ch is not None else 0
                occ_s = model.NewIntVar(LO - co, H, f"{l.line_id}_osS{k}")
                model.Add(occ_s == S - setup)
                occ_size = model.NewIntVar(0, maxd + after + co, f"{l.line_id}_os{k}")
                model.Add(occ_size == D + after + setup)
                occ_end = model.NewIntVar(LO, H + maxd + after, f"{l.line_id}_oe{k}")
                line_ivs.append(model.NewOptionalIntervalVar(occ_s, occ_size, occ_end, used, f"{l.line_id}_occ{k}"))
                if prev is not None:
                    model.AddImplication(used, prev[0])
                    model.Add(occ_s >= prev[1]).OnlyEnforceIf(used)
                prev = (used, occ_end)
                slots[l.line_id].append((used, S, D, ch))
            for a, b_ in dt(l.line_id):
                lit = sw(f"{ds.label(l.line_id)} not available {at(a)} – {at(b_)} (downtime)")
                line_ivs.append(model.NewIntervalVar(a, b_ - a, b_, f"{l.line_id}_down_{a}_{b_}") if lit is None else
                                model.NewOptionalIntervalVar(a, b_ - a, b_, lit, f"{l.line_id}_down_{a}_{b_}"))
            for a, b_ in blocked.get(l.line_id, []):  # fills that already ran: history
                line_ivs.append(model.NewIntervalVar(a, b_ - a, b_, f"{l.line_id}_done_{a}_{b_}"))
            model.AddNoOverlap(line_ivs)
        for i in range(len(batches)):
            if not batches[i]["p"]["fill_done"]:
                model.AddExactlyOne(a for (j, _, _), a in assign.items() if j == i)
        # symmetry breaking: interchangeable orders (same material, lines, material
        # readiness, no planner constraints) keep their order-number sequence
        last_of = {}
        for i, b in enumerate(batches):
            k = sym_key(b["p"])
            if k is None:
                continue
            if k in last_of:
                model.Add(batches[last_of[k]]["v"]["fill_s"] <= b["v"]["fill_s"])
            last_of[k] = i

        for u, ivs in unit_intervals.items():
            for a, b_ in dt(u):
                lit = sw(f"{ds.label(u)} not available {at(a)} – {at(b_)} (downtime)")
                ivs.append(model.NewIntervalVar(a, b_ - a, b_, f"{u}_down_{a}") if lit is None else
                           model.NewOptionalIntervalVar(a, b_ - a, b_, lit, f"{u}_down_{a}"))
            if ivs:
                model.AddNoOverlap(ivs)

        # ---- visual inspection: sequence each machine; a container change costs a changeover
        co_vi = int(P.get("inspection_changeover_h", 0))
        for pool in ("VI-VIAL", "VI-SYRINGE", "VI-LYO"):
            for u in ds.units_in(pool):
                nodes = [i for i, b in enumerate(batches) if u in b["lits"].get("insp", {}) and not b["p"]["insp_done"]]
                # the machine continues from the last inspection that already finished on it: a batch with another
                # container waits for the changeover (like a filling line continues from its last fill)
                done = [(b["p"]["fixed"]["insp_s"] + b["p"]["mat"].inspection_h, b["p"]["mat"].container)
                        for b in batches if b["p"]["insp_done"] and b["p"]["fixed_units"].get("insp") == u]
                if co_vi and done and nodes:
                    last_e, last_c = max(done)
                    for i in nodes:  # (an inspection already running is history, as reported)
                        if batches[i]["p"]["mat"].container != last_c and "insp_s" not in batches[i]["p"]["fixed"]:
                            model.Add(batches[i]["v"]["insp_s"] >= last_e + co_vi).OnlyEnforceIf(
                                batches[i]["lits"]["insp"][u])
                if not co_vi or len({batches[i]["p"]["mat"].container for i in nodes}) < 2:
                    continue
                arcs = [(0, 0, model.NewBoolVar(f"{u}_empty"))]
                for n, i in enumerate(nodes, 1):
                    arcs.append((0, n, model.NewBoolVar(f"{u}_first{n}")))
                    arcs.append((n, 0, model.NewBoolVar(f"{u}_last{n}")))
                    arcs.append((n, n, batches[i]["lits"]["insp"][u].Not()))
                for n, i in enumerate(nodes, 1):
                    for m, j in enumerate(nodes, 1):
                        if n == m:
                            continue
                        lit = model.NewBoolVar(f"{u}_{n}_{m}")
                        arcs.append((n, m, lit))
                        differ = batches[i]["p"]["mat"].container != batches[j]["p"]["mat"].container
                        model.Add(batches[j]["v"]["insp_s"] >= batches[i]["v"]["insp_e"] + (co_vi if differ else 0)).OnlyEnforceIf(lit)
                        if differ:
                            changeovers.append(lit)
                model.AddCircuit(arcs)

        makespan = model.NewIntVar(LO, H, "makespan")
        for b in batches:
            model.Add(makespan >= b["end"])
        if diag is not None:
            when(model.Add(makespan <= H_run), sw(f"all orders finish within the window plus {slack_days} days"))
            return model, batches, assign, slots, makespan
        pref = sum(int(10 * ds.lines[lid].preference_cost) * a for (_, lid, _), a in assign.items())
        devs = sum(1000 * b["dev"] for b in batches if "dev" in b)
        # a frozen order off its published line costs as much as two days off its pinned fill start
        devs += sum(48000 * a for (i, lid, _), a in assign.items()
                    if batches[i]["p"]["lines_all"] and lid != batches[i]["p"]["o"].pin_line)
        devs += sum(int(P.get("stability_weight", 30)) * b["drift"] for b in batches if "drift" in b)
        devs += sum(10000 * ex for b in batches for ex in b.get("excess", []))
        devs += sum(10 ** 6 * x for b in batches for x in b.get("unknown_units", []))
        devs += sum(int(P.get("hold_margin_weight", 2000)) * use for b in batches for _n, use in b.get("margin", []))
        # changeovers cost time only where they are on the critical path; a small weight
        # keeps the plan from switching container sizes for nothing
        tard = sum(int(P.get("tardiness_weight", 500)) * b["tard"] for b in batches if "tard" in b)
        model.Minimize(tard + 20 * makespan + sum(b["end"] for b in batches) + pref + devs + 50 * sum(changeovers))
        return model, batches, assign, slots, makespan

    def add_hints(model, batches, assign, slots, makespan, placements: dict, level: str = "all"):
        """placements: {batch index: placement dict (hours, units, line_id, slot)}.
        level: "times" (start times only), "units" (+ equipment units), "all" (+ line positions)."""
        for i, b in enumerate(batches):
            r = placements.get(i)
            if r is None:
                continue
            v, mat, prod = b["v"], b["p"]["mat"], b["p"]["prod"]
            vals = {}
            for k in ("thaw_s", "disp_s", "comp_s", "filt_s", "fill_s", "fill_d", "lyo_s", "insp_s", "asm_s", "pack_s"):
                if k in r and k in v:
                    vals[k] = r[k]
            if "thaw_s" in vals:
                vals["thaw_e"] = vals["thaw_s"] + prod.thaw_h
                vals["thaw_busy_e"] = vals["thaw_e"] + int(P.get("thaw_clean_h", 0))
            if "disp_s" in vals:
                vals["disp_e"] = vals["disp_s"] + P["dispensing_h"]
            if "comp_s" in vals:
                vals["comp_e"] = vals["comp_s"] + prod.compounding_h
                vals.setdefault("filt_s", vals["comp_e"])  # placements from before filtration was modelled
            if "filt_s" in vals:
                vals["filt_e"] = vals["filt_s"] + P["filtration_h"]
            if "fill_s" in vals and "fill_d" in vals:
                vals["fill_e"] = vals["fill_s"] + vals["fill_d"]
                if "recv_e" in v:
                    vals["recv_e"] = vals["fill_e"] + P["vessel_clean_h"]
                    if "filt_s" in vals:
                        vals["recv_d"] = vals["recv_e"] - vals["filt_s"]
                v_end = vals["filt_e"] if ("recv_e" in v and "filt_e" in vals) else vals["fill_e"]
                vals["vessel_e"] = v_end + P["vessel_clean_h"]
                if "comp_s" in vals:
                    vals["vessel_d"] = vals["vessel_e"] - vals["comp_s"]
            if "lyo_s" in vals:
                vals["lyo_busy_e"] = vals["lyo_s"] + mat.lyo_cycle_h + P["lyo_turnaround_h"]
            if "insp_s" in vals:
                vals["insp_e"] = vals["insp_s"] + mat.inspection_h
            if "asm_s" in vals:
                vals["asm_e"] = vals["asm_s"] + mat.assembly_h
            if "pack_s" in vals:
                vals["pack_e"] = vals["pack_s"] + mat.packaging_h
            for k, val in vals.items():
                model.AddHint(v[k], int(val))
            if level == "times":
                continue
            for key, lits in b["lits"].items():
                u = r.get(f"{key}_unit")
                if u in lits:
                    for uu, lit in lits.items():
                        model.AddHint(lit, uu == u)
        for (i, lid, k), a in assign.items():
            r = placements.get(i)
            if level == "all" and r is not None and "line_id" in r:
                model.AddHint(a, r["line_id"] == lid and r.get("slot") == k)

    hint_status = []
    baseline = {}  # lateness of the rule-based (greedy) plan, for comparison with the optimised one

    def rule_based_lateness(batches, pl):
        """Lateness of the greedy placement, if it covers every batch (end = last step placed)."""
        tard, late, worst, fills = 0, 0, 0, {}
        for i, b in enumerate(batches):
            r, mat, due = pl.get(i), b["p"]["mat"], b["p"]["due_h"]
            if r is None or "insp_s" not in r:
                return None
            end = r["insp_s"] + mat.inspection_h
            if mat.assembly_h and "asm_s" in r:
                end = r["asm_s"] + mat.assembly_h
            if mat.packaging_h and "pack_s" in r:
                end = r["pack_s"] + mat.packaging_h
            t = max(0, end - due) if due is not None else 0
            tard, late, worst = tard + t, late + (t > 0), max(worst, t)
            fills[b["p"]["o"].order_no] = [r.get("fill_s"), r.get("line_id")]
        return {"tard_h": tard, "late": late, "max_late_h": worst, "fills": fills}

    def run(soft_pins: bool, soft_waits: bool = False):
        model, batches, assign, slots, makespan = build(soft_pins, soft_waits)
        pl = {}
        if hint and warm:
            idx = {b["p"]["o"].order_no: i for i, b in enumerate(batches)}
            for no, r in hint.items():
                # a constrained order was just moved by the planner: its old position would mislead the search
                if no not in idx or not (idx[no] in inproc or greedy is None):
                    continue
                pp = batches[idx[no]]["p"]
                same_pin = pp["pin_h"] is not None and r.get("fill_s") == pp["pin_h"]  # frozen where it was
                # a batch in process stays in the hint (unless the planner held or moved it): left out, the search
                # must place it and every later line position (campaign cleanings, changeovers) shifts
                in_process = pp["fixed"] and not (pp["o"].hold_until or pp["o"].not_before or
                                                  pp["o"].pin_line and not pp["o"].line_soft)
                if not constrained(pp) or same_pin or in_process:
                    # downstream steps that have not started are left to the solver (see extra above)
                    pl[idx[no]] = {k: x for k, x in r.items()
                                   if not (k in DOWNSTREAM_KEYS and DOWNSTREAM_KEYS[k] not in pp["fixed"])}
        for i, r in pre_pl.items():  # batches in process: placed by the greedy around what already ran
            pl[i] = dict(r)
        for i, r in (greedy or {}).items():
            pin = batches[i]["p"]["pin_h"]
            if pin is not None and r.get("fill_s") != pin and not soft_pins:
                continue  # greedy could not meet the pin: leave this order to the solver (unless pins are targets)
            pl.setdefault(i, dict(r))
        # line positions follow the fill order of the combined placement
        by_line = {}
        for i, r in pl.items():
            if "line_id" in r and "fill_s" in r:
                by_line.setdefault(r["line_id"], []).append((r["fill_s"], i))
        for lid, lst in by_line.items():
            for k, (_, i) in enumerate(sorted(lst)):
                pl[i]["slot"] = k
        if not baseline and greedy is not None:  # the greedy's own plan, also where it misses a pin
            baseline["value"] = rule_based_lateness(batches, {**greedy, **pre_pl, **pl})
        spent = det_spent = 0.0
        if warm_start == "none":  # evaluation only: CP-SAT without any solution hint
            pl = {}
        if pl:
            # the placement hints only part of the variables (no changeover flags, tardiness...), and
            # orders left out of it (pinned, in process) shift line positions. Complete it with a short
            # solve that keeps the hinted times (and units, if they fit), then give the search the full
            # assignment; otherwise CP-SAT may not find its way back to it.
            done = False
            for level in ("units", "times"):
                add_hints(model, batches, assign, slots, makespan, pl, level)
                s1 = cp_model.CpSolver()
                s1.parameters.fix_variables_to_their_hinted_value = True
                s1.parameters.max_time_in_seconds = max(2.0, min(10.0, time_limit_s / 8))
                s1.parameters.num_workers = workers
                limit_det(s1, max(2.0, min(10.0, det_time / 8)) if det_time else None)
                st1 = s1.Solve(model)
                spent += s1.WallTime()
                det_spent += s1.ResponseProto().deterministic_time
                hint_status.append(s1.StatusName(st1))
                model.ClearHints()
                if st1 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                    resp = s1.ResponseProto()
                    model.Proto().solution_hint.vars.extend(range(len(resp.solution)))
                    model.Proto().solution_hint.values.extend(resp.solution)
                    done = True
                    break
            if not done:
                # a few steps of the placement collide with what already ran (unconfirmed steps moved to "now"
                # without looking at the units): complete it as close as possible instead of all or nothing.
                # The same build gives a model with the same variables; its objective is the distance to the
                # placement, and its solution becomes the hint of the real model.
                m2, b2, _a2, _s2, _mk2 = build(soft_pins, soft_waits)
                m2.ClearObjective()
                dist = []
                for i, r in pl.items():
                    for k in ("thaw_s", "disp_s", "comp_s", "filt_s", "fill_s", "lyo_s", "insp_s", "asm_s", "pack_s"):
                        if k in r and k in b2[i]["v"]:
                            d = m2.NewIntVar(0, 2 * H, f"near_{i}_{k}")
                            m2.AddAbsEquality(d, b2[i]["v"][k] - int(r[k]))
                            dist.append(d)
                m2.Minimize(sum(dist))
                s2 = cp_model.CpSolver()
                s2.parameters.max_time_in_seconds = max(3.0, min(15.0, time_limit_s / 4))
                s2.parameters.num_workers = workers
                limit_det(s2, max(3.0, min(15.0, det_time / 4)) if det_time else None)
                st2 = s2.Solve(m2)
                spent += s2.WallTime()
                det_spent += s2.ResponseProto().deterministic_time
                hint_status.append("near " + s2.StatusName(st2))
                n_main = len(model.Proto().variables)
                if st2 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                    sol = list(s2.ResponseProto().solution)[:n_main]  # the distance variables come after the model's
                    model.Proto().solution_hint.vars.extend(range(n_main))
                    model.Proto().solution_hint.values.extend(sol)
                    done = True
        solver = cp_model.CpSolver()
        if pl and not done:  # the placement contradicts the model somewhere: let CP-SAT repair it
            add_hints(model, batches, assign, slots, makespan, pl, "times")
            solver.parameters.repair_hint = True
        solver.parameters.max_time_in_seconds = max(1.0, time_limit_s - spent)
        solver.parameters.num_workers = workers
        # rounded: the pre-solves' deterministic time varies in the last digits between processes
        limit_det(solver, max(1.0, round(det_time - det_spent, 2)) if det_time else None)
        st = solver.Solve(model)
        return solver, st, batches, assign, slots, makespan

    def diagnose(soft_pins: bool, soft_waits: bool):
        """After a failure: which rules cannot all be kept. Every rule a planner or the data can change is
        an assumption; CP-SAT returns a set of them that is infeasible on its own, which is then reduced
        until no rule can be left out. Returns the rules' texts, [] if the fixed structure alone allows no
        plan, None if no conflict could be proven in the time (a plan may exist, the search found none)."""
        diag = {}
        model = build(soft_pins, soft_waits, diag=diag)[0]
        if not diag:
            return None
        budget = max(5.0, min(30.0, time_limit_s / 2))
        t0 = time.monotonic()

        def infeasible(assume):
            model.ClearAssumptions()
            model.AddAssumptions([model.GetBoolVarFromProtoIndex(i) for i in assume])
            sv = cp_model.CpSolver()
            sv.parameters.max_time_in_seconds = max(1.0, budget - (time.monotonic() - t0))
            sv.parameters.num_workers = workers
            st_ = sv.Solve(model)
            return (st_ == cp_model.INFEASIBLE), sv

        ok, sv = infeasible(list(diag))
        if not ok:
            return None
        core = list(sv.SufficientAssumptionsForInfeasibility())
        # leave out one rule at a time: if the rest still conflict, it is not needed to explain the conflict
        for idx in list(core):
            if len(core) <= 1 or time.monotonic() - t0 > budget:
                break
            rest = [c for c in core if c != idx]
            ok, sv = infeasible(rest)
            if ok:
                core = [c for c in rest if c in set(sv.SufficientAssumptionsForInfeasibility())] or rest
        return [diag[c] for c in sorted(core)]

    found = (cp_model.OPTIMAL, cp_model.FEASIBLE)
    # each stage relaxes the previous one; move on when a stage is infeasible or finds no plan in its time
    solver, st, batches, assign, slots, makespan = run(soft_pins=False)
    stages = [("pins", solver.StatusName(st))]
    if st not in found and any(p["pin_h"] is not None for p in prepared):
        notes.append("pinned fill starts cannot all be met; pins treated as targets")
        solver, st, batches, assign, slots, makespan = run(soft_pins=True)
        stages.append(("targets", solver.StatusName(st)))
    if st not in found and any(p["fixed"] for p in prepared):
        # a batch already in process cannot respect its hold times any more (hold, incident):
        # schedule everything else and report it, instead of failing the whole plan
        solver, st, batches, assign, slots, makespan = run(soft_pins=True, soft_waits=True)
        stages.append(("holds", solver.StatusName(st)))
        if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            for b in batches:
                over = sum(solver.Value(ex) for ex in b.get("excess", []))
                if over:
                    notes.append(f"⚠ {b['p']['o'].order_no}: in-process batch exceeds its maximum hold time by {over} h "
                                 f"(hold or incident); consider rejecting it (decide in SAP)")
    if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for b in batches:
            over = sum(solver.Value(ex) for ex in b.get("excess", []))
            note = (f"⚠ {b['p']['o'].order_no}: in-process batch exceeds its maximum hold time by {over} h "
                    f"(hold or incident); consider rejecting it (decide in SAP)")
            if over and note not in notes:
                notes.append(note)
    status = solver.StatusName(st)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        last = stages[-1][0]
        why = diagnose(soft_pins=last != "pins", soft_waits=last == "holds")
        window = f"all orders finish within the window plus {slack_days} days"
        if why and why != [window]:
            more = " (capacity)" if window in why else ""
            raise RuntimeError(f"No feasible schedule{more}: these rules cannot all be kept together: "
                               + "; ".join(why) + ". Change one of them.")
        if why == []:
            raise RuntimeError(f"No feasible schedule found ({status}): the lines and equipment the orders may use "
                               "allow no plan, whatever the dates and holds (check production versions and the "
                               "equipment matrix).")
        if why or (sub and greedy is None):  # too little capacity for the window
            raise RuntimeError(f"No feasible schedule found ({status}): the orders do not fit within the window "
                               f"plus {slack_days} days (capacity).")
        raise RuntimeError(f"No feasible schedule found ({status}) in the solver time, and no conflict between "
                           "rules was found: try a longer solver time.")
    if hint and warm and inproc:
        notes.append("warm start: batches in process as before, the others placed greedily" if greedy is not None
                     else "warm start: previous schedule")
    elif greedy is not None:
        notes.append("warm start: greedy schedule")


    camp = int(P["campaign_size"])
    out_batches, line_events, pins_missed = [], [], []
    for i, b in enumerate(batches):
        p, o = b["p"], b["p"]["o"]
        r = {"batch_id": o.order_no, "order_no": o.order_no, "material": o.material,
             "product_id": p["mat"].product_id, "format": p["mat"].fmt, "container": p["mat"].container,
             "planned_line": o.planned_line}
        for k, var in b["v"].items():
            r[k] = solver.Value(var)
        for key, lits in b["lits"].items():
            r[f"{key}_unit"] = next(u for u, lit in lits.items() if solver.Value(lit))
            if r[f"{key}_unit"] is None and key == "vessel":
                u = p["fixed_units"].get("vessel") or next(u for u in lits if u is not None)
                r["vessel_unit"] = u
                notes.append(f"⚠ {o.order_no}: compounding vessel {u} is confirmed for this batch while another batch "
                             f"occupies it (contradictory confirmations); check in SAP")
            elif r[f"{key}_unit"] is None:
                del r[f"{key}_unit"]
                notes.append(f"⚠ {o.order_no}: the storage vessel holding its filtered bulk cannot be planned (the "
                             f"confirmations put more bulk in the allowed storage vessels than they hold); check in SAP")
        if p["fill_done"]:
            r["line_id"], r["line_slot"] = p["lines_ok"][0], -1
        else:
            r["line_id"], r["line_slot"] = next((lid, k) for (j, lid, k), a in assign.items() if j == i and solver.Value(a))
        if "lyo_s" in r:
            r["lyo_e"] = r["lyo_s"] + p["mat"].lyo_cycle_h
        r["end"] = solver.Value(b["end"])
        r["due_h"] = p["due_h"]
        r["tardiness_h"] = max(0, r["end"] - p["due_h"]) if p["due_h"] is not None else 0
        r["status"] = o.status
        r["lb"] = p["lb"]
        r["pin_line"] = o.pin_line
        r["line_soft"] = bool(p["lines_all"])  # frozen line: a target once pins cannot all be met
        r["pin_fill_start_h"] = p["pin_h"]
        r["not_before_h"] = to_h(o.not_before)
        r["hold_until_h"] = to_h(o.hold_until)
        r["executed"] = sorted(p["fixed"])
        r["margin_used"] = {n: solver.Value(use) for n, use in b.get("margin", []) if solver.Value(use)}
        for n, h in r["margin_used"].items():
            notes.append(f"{o.order_no}: {HOLD_LABEL[n]} uses {h} h of its {margin_h(HOLD_PARAM[n])} h safety margin "
                         f"(limit {P[HOLD_PARAM[n]]} h)")
        if p["pin_h"] is not None and (r["fill_s"] != p["pin_h"] or o.pin_line and r["line_id"] != o.pin_line):
            pins_missed.append({"order_no": o.order_no, "wanted_h": p["pin_h"], "got_h": r["fill_s"],
                                **({"wanted_line": o.pin_line, "got_line": r["line_id"]}
                                   if o.pin_line and r["line_id"] != o.pin_line else {})})
        out_batches.append(r)
    by_slot = {(r["line_id"], r["line_slot"]): r for r in out_batches}
    for lid, sl in slots.items():
        line = ds.lines[lid]
        for k, (used, S, D, ch) in enumerate(sl):
            if not solver.Value(used):
                break
            r = by_slot[lid, k]
            fe = r["fill_e"]
            if ch is not None and solver.Value(ch):
                co = int(P["fill_changeover_h"])
                prev_c = by_slot[lid, k - 1]["container"] if k > 0 else line_start.get(lid, {}).get("container", "")
                line_events.append({"line_id": lid, "kind": "changeover", "start": r["fill_s"] - co, "end": r["fill_s"],
                                    "batch_id": r["batch_id"], "detail": f"{prev_c} → {r['container']}"})
            line_events.append({"line_id": lid, "kind": "fill", "start": r["fill_s"], "end": fe, "batch_id": r["batch_id"]})
            line_events.append({"line_id": lid, "kind": "clean", "start": fe, "end": fe + line.clean_h, "batch_id": r["batch_id"]})
            if (k + 1 + int(line_start.get(lid, {}).get("count", 0))) % camp == 0:
                line_events.append({"line_id": lid, "kind": "ext_clean", "start": fe + line.clean_h,
                                    "end": fe + line.clean_h + line.ext_clean_h, "batch_id": r["batch_id"]})
    line_events.extend(done_events)  # fills that already ended (outside the line sequence)
    co_vi = int(P.get("inspection_changeover_h", 0))
    by_unit = {}
    for r in out_batches:
        by_unit.setdefault(r["insp_unit"], []).append(r)
    for u, rs in by_unit.items():
        rs.sort(key=lambda r: r["insp_s"])
        for a, b in zip(rs, rs[1:]):
            if co_vi and a["container"] != b["container"]:
                line_events.append({"line_id": u, "kind": "changeover", "start": b["insp_s"] - co_vi, "end": b["insp_s"],
                                    "batch_id": b["batch_id"], "detail": f"{a['container']} → {b['container']}"})
    for res in list(ds.units) + list(ds.lines):
        dt(res)
    return OperationalResult(
        status, month, origin, out_batches, line_events, downtime, solver.Value(makespan),
        m_start_h, m_end_h, solver.WallTime(), solver.ObjectiveValue(), notes, unscheduled, pins_missed,
        {k: v for k, v in reservations.items()}, line_start, now_h, solver.BestObjectiveBound(),
        baseline.get("value"), stages,
    )


# --------------------------------------------------------------------------- KPIs
def utilization(ds: Dataset, res: OperationalResult) -> list:
    """Busy share of available time per resource within the scheduling window."""
    lo, hi = res.month_start_h, res.month_end_h
    busy = {}

    def add(r, s, e):
        s, e = max(s, lo), min(e, hi)
        if e > s:
            busy[r] = busy.get(r, 0) + (e - s)

    P = ds.params
    for b in res.batches:
        add(b["thaw_unit"], b["thaw_s"], b.get("thaw_busy_e", b["thaw_e"]))
        add(b["disp_unit"], b["disp_s"], b["disp_e"])
        add(b["vessel_unit"], b["comp_s"], b["vessel_e"])
        if "recv_unit" in b:
            add(b["recv_unit"], b["filt_s"], b["recv_e"])
        if "lyo_s" in b:
            add(b["lyo_unit"], b["lyo_s"], b["lyo_busy_e"])
        add(b["insp_unit"], b["insp_s"], b["insp_e"])
        if "asm_s" in b:
            add(b["asm_unit"], b["asm_s"], b["asm_e"])
        if "pack_s" in b:
            add(b["pack_unit"], b["pack_s"], b["pack_e"])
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

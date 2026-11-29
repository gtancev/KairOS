"""Tactical plan: rolling 24-month capacitated lot-sizing (MILP).

Decides how many whole batches of each material are produced on which line in
which month, within the component lots released by then. Each container size a line or inspection machine runs in a month
beyond the first costs a changeover, which nudges the plan to group sizes. Capacity is checked in hours per month for every resource pool:
filling lines (incl. cleaning and a pro-rated extended cleaning), thaw units,
dispensing, compounding vessels, freeze dryers and visual inspection.

Objective (lexicographic through weights): no backlog > keep safety stock >
low inventory > prefer high-speed lines. Volume is fixed by demand, so at this
level utilisation is a result; the operational scheduler is where utilisation
is maximised.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import pandas as pd
from ortools.linear_solver import pywraplp

from .data import Dataset, month_end, month_start


@dataclass
class TacticalResult:
    status: str
    objective: float
    plan: pd.DataFrame  # month, material, product_id, format, line_id, batches
    utilization: pd.DataFrame  # resource, month, load_h, avail_h, utilization
    service: pd.DataFrame  # material, month, demand, production, inventory, backlog, ss_shortfall
    binding_materials: list = None  # [{month, component, used, supply}]

    def batches_in(self, month: str) -> list:
        """(material, planned_line) per batch of one month."""
        rows = self.plan[self.plan.month == month]
        out = []
        for r in rows.itertuples():
            out += [(r.material, r.line_id)] * int(r.batches)
        return out


def line_hours_per_batch(ds: Dataset, line, mat) -> float:
    camp = ds.params["campaign_size"]
    return line.fill_h(mat) + line.clean_h + line.ext_clean_h / camp


def resource_loads(ds: Dataset, mat, line) -> dict:
    """Hours of each capacity row consumed by one batch of `mat` on `line`."""
    P, prod = ds.params, ds.products[mat.product_id]
    loads = {
        line.line_id: line_hours_per_batch(ds, line, mat),
        "THAW": prod.thaw_h + P.get("thaw_clean_h", 0),
        "DISP": P["dispensing_h"],
        mat.inspection_pool: mat.inspection_h,
    }
    if ds.units_in("RECV"):  # compounding vessel until filtration ends; storage vessel from filtration to fill end
        loads["VESSEL"] = prod.compounding_h + P["filtration_h"] + P["vessel_clean_h"]
        loads["RECV"] = P["filtration_h"] + line.fill_h(mat) + P["vessel_clean_h"]
    else:  # the bulk stays in the compounding vessel until the fill has ended
        loads["VESSEL"] = prod.compounding_h + P["filtration_h"] + line.fill_h(mat) + P["vessel_clean_h"]
    if mat.is_lyo:
        loads["LYO"] = mat.lyo_cycle_h + P["lyo_turnaround_h"]
    if mat.assembly_h:
        loads["ASSEMBLY"] = mat.assembly_h
    if mat.packaging_h:
        loads[mat.packaging_pool] = mat.packaging_h
    return loads


KIND_LABEL = {"MAINTENANCE": "maintenance", "MEDIA_FILL": "media fill", "SHUTDOWN": "site shutdown",
              "REQUALIFICATION": "requalification"}


def downtime_note(ds: Dataset, resource: str, month: str) -> str:
    """Short text of the downtime that reduces a resource's capacity in a month."""
    s, e = month_start(month), month_end(month)
    units = [resource] if resource in ds.lines else ds.units_in(resource)
    notes = []
    for u in units:
        for d in ds.downtime_events(u, s, e):
            h = (min(d.end, e) - max(d.start, s)).total_seconds() / 3600
            label = KIND_LABEL.get(d.kind, d.kind.lower())
            txt = f"{label} {h:.0f} h" if d.resource == "SITE" or len(units) == 1 else f"{d.resource} {label} {h:.0f} h"
            if txt not in notes:
                notes.append(txt)
    return "; ".join(notes)


def shutdown_tail_hours(ds: Dataset, month: str, tail_h: float) -> float:
    """Hours in the month that fall within `tail_h` before a site shutdown starts: work started
    there (a freeze-drying cycle, thawed drug substance) cannot finish before the shutdown."""
    if tail_h <= 0:
        return 0.0
    s, e = month_start(month), month_end(month)
    lost = 0.0
    for d in ds.downtime:
        if d.resource == "SITE" and s < d.start <= e + timedelta(hours=tail_h):
            a, z = max(s, d.start - timedelta(hours=tail_h)), min(e, d.start)
            lost += max(0.0, (z - a).total_seconds() / 3600)
    return lost


def available(ds: Dataset, resource: str, month: str) -> float:
    s, e = month_start(month), month_end(month)
    eff = ds.params["tactical_efficiency"]
    tail = ds.params.get("shutdown_tail_h", {})
    if resource in ds.lines:
        return (ds.available_hours(resource, s, e) - shutdown_tail_hours(ds, month, tail.get("LINE", 0))) * eff["LINE"]
    units = len(ds.units_in(resource))
    lost = shutdown_tail_hours(ds, month, tail.get(resource, 0)) * units
    return max(0.0, ds.pool_available_hours(resource, s, e) - lost) * eff.get(resource, 0.85)


def solve_tactical(ds: Dataset, months: list | None = None, time_limit_s: int = 60,
                   mip_gap: float = 0.002, fixed_counts: dict | None = None,
                   previous_plan: list | None = None) -> TacticalResult:
    """fixed_counts: {(month, material): batches} for frozen months (process orders exist).
    previous_plan: [{month, material, batches}] of the last plan; changes in the slushy
    months (`slushy_months` after the frozen ones) cost `cost_plan_change_per_batch`."""
    P = ds.params
    months = months or ds.months()
    solver = pywraplp.Solver.CreateSolver("SCIP")
    solver.SetTimeLimit(time_limit_s * 1000)
    inf = solver.infinity()
    mats = list(ds.materials.values())
    lines = list(ds.lines.values())

    x = {}
    for m in mats:
        for l in lines:
            if ds.can_fill(l, m):
                for t in months:
                    x[m.material, l.line_id, t] = solver.IntVar(0, inf, f"x_{m.material}_{l.line_id}_{t}")

    inv, back, short = {}, {}, {}
    obj = solver.Objective()
    for m in mats:
        on_hand, ss = ds.inventory.get(m.material, (0.0, 0.0))
        prev_i, prev_b = on_hand, 0.0
        q = m.batch_units
        for t in months:
            I = inv[m.material, t] = solver.NumVar(0, inf, "")
            B = back[m.material, t] = solver.NumVar(0, inf, "")
            S = short[m.material, t] = solver.NumVar(0, inf, "")
            prod = sum(x[m.material, l.line_id, t] for l in lines if ds.can_fill(l, m)) * q
            d = ds.demand.get((m.material, t), 0.0)
            solver.Add(I - B == prev_i - prev_b + prod - d)
            solver.Add(S >= ss - I)
            obj.SetCoefficient(B, P["cost_backlog_per_batch"] / q)
            obj.SetCoefficient(S, P["cost_ss_shortfall_per_batch"] / q)
            obj.SetCoefficient(I, P["cost_holding_per_batch_month"] / q)
            prev_i, prev_b = I, B
    for (mat, lid, t), var in x.items():
        obj.SetCoefficient(var, ds.lines[lid].preference_cost)
    # ---- time fences: frozen months follow their process orders, slushy months change reluctantly
    fixed_counts = fixed_counts or {}
    frozen_months = sorted({m for m, _ in fixed_counts})
    for (t, mat), n in fixed_counts.items():
        if t in months and mat in ds.materials:
            terms = [x[mat, l.line_id, t] for l in lines if (mat, l.line_id, t) in x]
            if terms:
                solver.Add(sum(terms) == int(n))
    if previous_plan:
        first_free = [t for t in months if t not in frozen_months]
        slushy = first_free[: int(P.get("slushy_months", 2))]
        prev = {}
        for r in previous_plan:
            if r["month"] in slushy:
                prev[r["month"], r["material"]] = prev.get((r["month"], r["material"]), 0) + int(r["batches"])
        for t in slushy:
            for m in mats:
                terms = [x[m.material, l.line_id, t] for l in lines if (m.material, l.line_id, t) in x]
                if not terms:
                    continue
                d = solver.NumVar(0, inf, "")
                p0 = prev.get((t, m.material), 0)
                solver.Add(d >= sum(terms) - p0)
                solver.Add(d >= p0 - sum(terms))
                obj.SetCoefficient(d, P.get("cost_plan_change_per_batch", 20))
    obj.SetMinimization()

    load_expr = {}
    for (mat, lid, t), var in x.items():
        for res, h in resource_loads(ds, ds.materials[mat], ds.lines[lid]).items():
            load_expr.setdefault((res, t), []).append(h * var)

    # Changeovers: every container size a line (or an inspection pool) handles in a month
    # beyond the first costs at least one changeover. y = "container c runs on r in t".
    extra = {}  # (res, t) -> [(hours, var)] for reporting

    def changeover_rows(res, t, by_container: dict, hours: float):
        if hours <= 0 or len(by_container) < 2:
            return
        ys = []
        for c, xs in by_container.items():
            y = solver.BoolVar(f"y_{res}_{t}_{c}")
            for v in xs:
                solver.Add(v <= 40 * y)
            ys.append(y)
        z = solver.NumVar(0, inf, f"co_{res}_{t}")  # number of changeovers
        solver.Add(z >= sum(ys) - 1)
        obj.SetCoefficient(z, 0.5)  # mild preference for fewer container sizes per line and month
        load_expr.setdefault((res, t), []).append(hours * z)
        extra.setdefault((res, t), []).append((hours, z))

    for t in months:
        for l in lines:
            by_c = {}
            for (mat, lid, tt), var in x.items():
                if lid == l.line_id and tt == t:
                    by_c.setdefault(ds.materials[mat].container, []).append(var)
            changeover_rows(l.line_id, t, by_c, P.get("fill_changeover_h", 0))
        for pool in ("VI-VIAL", "VI-SYRINGE", "VI-LYO"):
            by_c = {}
            for (mat, lid, tt), var in x.items():
                if tt == t and ds.materials[mat].inspection_pool == pool:
                    by_c.setdefault(ds.materials[mat].container, []).append(var)
            changeover_rows(pool, t, by_c, P.get("inspection_changeover_h", 0))
    # Material supply: cumulative component use up to month t must not exceed the stock and
    # lots released by the end of month t (the operational schedule then rarely hits a shortage)
    comp_use = {}  # component -> {month: [terms]}
    for (mat, lid, t), var in x.items():
        for it in ds.bom.get(mat, []):
            comp_use.setdefault(it.component, {}).setdefault(t, []).append(it.qty * var)
    supply = {}
    # a lot released in the last days of a month can hardly be thawed, filled and packed in it
    cutoff = {t: month_end(t) - timedelta(days=P.get("material_cutoff_days", 7)) for t in months}
    for c in comp_use:
        lots = [l for l in ds.lots if l.component == c and l.usable]
        if not lots:
            continue
        for t in months:
            supply[c, t] = sum(l.qty for l in lots if l.release_date < cutoff[t])
            cum = [term for tt in months if tt <= t for term in comp_use[c].get(tt, [])]
            if cum:
                solver.Add(sum(cum) <= supply[c, t])

    avail = {}
    for (res, t), terms in load_expr.items():
        avail[res, t] = available(ds, res, t)
        solver.Add(sum(terms) <= avail[res, t])

    sp = pywraplp.MPSolverParameters()
    sp.SetDoubleParam(pywraplp.MPSolverParameters.RELATIVE_MIP_GAP, mip_gap)
    status = solver.Solve(sp)
    name = {pywraplp.Solver.OPTIMAL: "OPTIMAL", pywraplp.Solver.FEASIBLE: "FEASIBLE"}.get(status, "NO_SOLUTION")
    if name == "NO_SOLUTION":
        raise RuntimeError("Tactical model found no solution")

    plan = [
        {"month": t, "material": mat, "product_id": ds.materials[mat].product_id,
         "format": ds.materials[mat].fmt, "line_id": lid, "batches": round(v.solution_value())}
        for (mat, lid, t), v in x.items() if v.solution_value() > 0.5
    ]
    plan = pd.DataFrame(plan, columns=["month", "material", "product_id", "format", "line_id", "batches"])

    util = []
    for (res, t), terms in load_expr.items():
        load = 0.0
        for (mat, lid, tt), var in x.items():
            if tt == t:
                load += resource_loads(ds, ds.materials[mat], ds.lines[lid]).get(res, 0) * round(var.solution_value())
        load += sum(h * v.solution_value() for h, v in extra.get((res, t), []))
        raw_avail = avail[res, t] / (ds.params["tactical_efficiency"]["LINE" if res in ds.lines else res])
        util.append({"resource": res, "month": t, "load_h": round(load, 1),
                     "avail_h": round(raw_avail, 1),
                     "utilization": load / raw_avail if raw_avail > 0 else 0.0})
    for row in util:
        row["events"] = downtime_note(ds, row["resource"], row["month"])
    util = pd.DataFrame(util).sort_values(["resource", "month"]).reset_index(drop=True)

    # components that limit a month: cumulative use within 3 % of cumulative supply
    binding = []
    for (c, t), sup in supply.items():
        used = sum(it.qty * round(var.solution_value())
                   for (mat, lid, tt), var in x.items() if tt <= t for it in ds.bom.get(mat, []) if it.component == c)
        if sup > 0 and used >= 0.97 * sup and comp_use[c].get(t):
            binding.append({"month": t, "component": c, "used": round(used, 1), "supply": round(sup, 1)})

    service = []
    for m in mats:
        for t in months:
            prod = sum(round(x[m.material, l.line_id, t].solution_value()) for l in lines if ds.can_fill(l, m))
            service.append({
                "material": m.material, "month": t,
                "demand": ds.demand.get((m.material, t), 0.0),
                "production": prod * m.batch_units,
                "inventory": inv[m.material, t].solution_value(),
                "backlog": back[m.material, t].solution_value(),
                "ss_shortfall": short[m.material, t].solution_value(),
            })
    return TacticalResult(name, solver.Objective().Value(), plan, util, pd.DataFrame(service), binding)

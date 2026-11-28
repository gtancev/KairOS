"""Independent checker for an operational schedule.

It re-derives every rule from master data rather than trusting the solver model,
so a modelling bug shows up as a violation.
"""
from __future__ import annotations

from .data import Dataset
from .operational import OperationalResult


def validate(ds: Dataset, res: OperationalResult) -> list:
    P = ds.params
    errs = []
    busy = {}  # resource -> [(s, e, label)]

    def occupy(r, s, e, label):
        busy.setdefault(r, []).append((s, e, label))

    for b in res.batches:
        bid, mat = b["batch_id"], ds.materials[b["material"]]
        prod = ds.products[mat.product_id]
        line = ds.lines[b["line_id"]]

        def need(cond, msg):
            if not cond:
                errs.append(f"{bid}: {msg}")

        need(line.can_fill(mat), f"line {line.line_id} cannot fill {mat.fmt}")
        need(ds.units[b["thaw_unit"]] == "THAW", "thaw unit")
        need(ds.units[b["insp_unit"]] == mat.inspection_pool, "inspection pool")
        need(b["thaw_e"] - b["thaw_s"] == prod.thaw_h, "thaw duration")
        need(b["disp_e"] - b["disp_s"] == P["dispensing_h"], "dispensing duration")
        need(b["comp_e"] - b["comp_s"] == prod.compounding_h, "compounding duration")
        need(b["fill_e"] - b["fill_s"] == line.fill_h(mat), "fill duration")
        need(b["insp_e"] - b["insp_s"] == mat.inspection_h, "inspection duration")
        need(0 <= b["disp_s"] - b["thaw_e"] <= P["max_thaw_to_dispense_h"], "thaw->dispense hold")
        need(0 <= b["comp_s"] - b["disp_e"] <= P["max_dispense_to_compound_h"], "dispense->compound hold")
        need(b["fill_s"] >= b["comp_e"], "fill before compounding end")
        need(b["fill_e"] - b["comp_e"] <= P["max_compound_to_fill_end_h"], "bulk hold time exceeded")
        need(b["fill_s"] >= res.month_start_h, "fill before window start")
        occupy(b["thaw_unit"], b["thaw_s"], b["thaw_e"], bid)
        occupy(b["disp_unit"], b["disp_s"], b["disp_e"], bid)
        occupy(b["vessel_unit"], b["comp_s"], b["fill_e"] + P["vessel_clean_h"], bid)
        if mat.is_lyo:
            need("lyo_s" in b, "lyo step missing")
            need(0 <= b["lyo_s"] - b["fill_e"] <= P["max_fill_to_lyo_h"], "fill->lyo hold")
            need(b["insp_s"] >= b["lyo_s"] + prod.lyo_cycle_h, "inspection before lyo end")
            occupy(b["lyo_unit"], b["lyo_s"], b["lyo_s"] + prod.lyo_cycle_h + P["lyo_turnaround_h"], bid)
        else:
            need(b["insp_s"] >= b["fill_e"], "inspection before fill end")
        occupy(b["insp_unit"], b["insp_s"], b["insp_e"], bid)

    # line sequence: clean after each batch, extended clean after every N-th
    camp = P["campaign_size"]
    for lid in ds.lines:
        seq = sorted((b for b in res.batches if b["line_id"] == lid), key=lambda b: b["fill_s"])
        line = ds.lines[lid]
        for k, b in enumerate(seq):
            after = line.clean_h + (line.ext_clean_h if (k + 1) % camp == 0 else 0)
            occupy(lid, b["fill_s"], b["fill_e"] + after, b["batch_id"])

    for r, ivs in busy.items():
        for a, b_ in res.downtime.get(r, []):
            ivs.append((a, b_, "DOWNTIME"))
        ivs.sort()
        for (s1, e1, l1), (s2, e2, l2) in zip(ivs, ivs[1:]):
            if s2 < e1:
                errs.append(f"{r}: overlap {l1} [{s1},{e1}) with {l2} [{s2},{e2})")
    return errs

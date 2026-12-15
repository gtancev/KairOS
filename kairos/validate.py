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

        need(ds.can_fill(line, mat), f"line {line.line_id} cannot fill {mat.material} (format or production version)")
        need(ds.units[b["thaw_unit"]] == "THAW", "thaw unit")
        need(ds.units[b["insp_unit"]] == mat.inspection_pool, "inspection pool")
        # equipment named in the SAP process order (master recipe) is respected, unless the step had already run
        for key, pool, step in (("thaw", "THAW", "thaw_s"), ("disp", "DISP", "disp_s"), ("vessel", "VESSEL", "comp_s"),
                                ("recv", "RECV", "filt_s"),
                                ("lyo", "LYO", "lyo_s"), ("insp", mat.inspection_pool, "insp_s"),
                                ("asm", "ASSEMBLY", "asm_s"), ("pack", mat.packaging_pool, "pack_s")):
            u = b.get(f"{key}_unit")
            if u and step not in b.get("executed", []):
                need(u in ds.units_for(pool, b.get("order_no")), f"{key} on {u}, not allowed for this order "
                     f"(SAP order / equipment matrix: {', '.join(ds.units_for(pool, b.get('order_no')))})")
        need(b["thaw_e"] - b["thaw_s"] == prod.thaw_h, "thaw duration")
        need(b["disp_e"] - b["disp_s"] == P["dispensing_h"], "dispensing duration")
        need(b["comp_e"] - b["comp_s"] == prod.compounding_h, "compounding duration")
        need(b["fill_e"] - b["fill_s"] == line.fill_h(mat), "fill duration")
        need(b["insp_e"] - b["insp_s"] == mat.inspection_h, "inspection duration")
        need(0 <= b["disp_s"] - b["thaw_e"] <= P["max_thaw_to_dispense_h"], "thaw->dispense hold")
        need(0 <= b["comp_s"] - b["disp_e"] <= P["max_dispense_to_compound_h"], "dispense->compound hold")
        need(b["filt_e"] - b["filt_s"] == P["filtration_h"], "filtration duration")
        need(0 <= b["filt_s"] - b["comp_e"] <= P["max_compound_to_filter_h"], "compounding->filtration (bioburden) hold")
        need(b["fill_s"] >= b["filt_e"], "fill before filtration end")
        need(b["fill_e"] - b["filt_e"] <= P["max_filter_to_fill_end_h"], "sterile bulk hold time exceeded")
        need(b["fill_s"] >= res.month_start_h or "fill_s" in b.get("executed", []), "fill before window start")
        occupy(b["thaw_unit"], b["thaw_s"], b["thaw_e"] + int(P.get("thaw_clean_h", 0)), bid)
        occupy(b["disp_unit"], b["disp_s"], b["disp_e"], bid)
        if b.get("recv_unit"):  # compounding vessel until filtration ends, storage vessel until the fill ends
            occupy(b["vessel_unit"], b["comp_s"], b["filt_e"] + P["vessel_clean_h"], bid)
            occupy(b["recv_unit"], b["filt_s"], b["fill_e"] + P["vessel_clean_h"], bid)
        else:
            occupy(b["vessel_unit"], b["comp_s"], b["fill_e"] + P["vessel_clean_h"], bid)
        if mat.is_lyo:
            need("lyo_s" in b, "lyo step missing")
            need(0 <= b["lyo_s"] - b["fill_e"] <= P["max_fill_to_lyo_h"], "fill->lyo hold")
            need(b["insp_s"] >= b["lyo_s"] + mat.lyo_cycle_h, "inspection before lyo end")
            occupy(b["lyo_unit"], b["lyo_s"], b["lyo_s"] + mat.lyo_cycle_h + P["lyo_turnaround_h"], bid)
        else:
            need(b["insp_s"] >= b["fill_e"], "inspection before fill end")
        if int(P.get("max_fill_to_inspect_h") or 0):
            ready = b["lyo_s"] + mat.lyo_cycle_h if mat.is_lyo else b["fill_e"]
            need(b["insp_s"] - ready <= P["max_fill_to_inspect_h"], "filling->inspection hold")
        occupy(b["insp_unit"], b["insp_s"], b["insp_e"], bid)
        last = b["insp_e"]
        if mat.assembly_h:
            need("asm_s" in b, "assembly step missing")
            need(ds.units[b["asm_unit"]] == "ASSEMBLY", "assembly unit")
            need(b["asm_e"] - b["asm_s"] == mat.assembly_h, "assembly duration")
            need(b["asm_s"] >= last, "assembly before inspection end")
            occupy(b["asm_unit"], b["asm_s"], b["asm_e"], bid)
            last = b["asm_e"]
        if mat.packaging_h:
            need("pack_s" in b, "packaging step missing")
            need(ds.units[b["pack_unit"]] == mat.packaging_pool, "packaging pool")
            need(b["pack_e"] - b["pack_s"] == mat.packaging_h, "packaging duration")
            need(b["pack_s"] >= last, "packaging before previous step end")
            if int(P.get("max_inspect_to_pack_h") or 0):
                need(b["pack_s"] - b["insp_e"] <= P["max_inspect_to_pack_h"], "inspection->packaging hold")
            occupy(b["pack_unit"], b["pack_s"], b["pack_e"], bid)
        # materials: steps start only after their components are released (strict policy)
        lb = b.get("lb", {})
        if P.get("material_policy", "strict") == "strict" and lb:
            need(b["thaw_s"] >= lb.get("thaw", 0), "thaw before drug substance release")
            need(b["disp_s"] >= lb.get("disp", 0), "dispensing before excipient release")
            need(b["fill_s"] >= lb.get("fill", 0), "filling before primary packaging release / not-before date")
            if mat.assembly_h:
                need(b["asm_s"] >= lb.get("asm", 0), "assembly before device release")
            if mat.packaging_h:
                need(b["pack_s"] >= lb.get("pack", 0), "packaging before packaging material release")
        if b.get("pin_line") and not b.get("line_soft"):  # a planner's line pin; the frozen line is a target
            need(b["line_id"] == b["pin_line"], f"pinned to line {b['pin_line']}")
        if b.get("hold_until_h") is not None:
            for key in ("thaw_s", "disp_s", "fill_s", "insp_s", "asm_s", "pack_s"):
                if key in b and key not in b.get("executed", []):
                    need(b[key] >= b["hold_until_h"], f"{key[:-2]} during hold")
        if getattr(res, "now_h", None) is not None:
            for key in ("thaw_s", "disp_s", "fill_s", "insp_s", "asm_s", "pack_s"):
                if key in b and key not in b.get("executed", []):
                    need(b[key] >= res.now_h, f"{key[:-2]} planned in the past (before now)")
        if b.get("not_before_h") is not None:
            need(b["fill_s"] >= b["not_before_h"], "filling before the planner's not-before date")

    # line sequence: clean after each batch, extended clean after every N-th
    camp = P["campaign_size"]
    now_h = getattr(res, "now_h", None)
    done = lambda b: now_h is not None and "fill_s" in b.get("executed", [])
    for b in res.batches:  # fills that already ended are history: only the fill itself occupies the line
        if done(b):
            occupy(b["line_id"], b["fill_s"], b["fill_e"], b["batch_id"])
    for lid in ds.lines:
        seq = sorted((b for b in res.batches if b["line_id"] == lid and not done(b)), key=lambda b: b["fill_s"])
        line = ds.lines[lid]
        co = P.get("fill_changeover_h", 0)
        start = getattr(res, "line_start", {}).get(lid, {})
        for k, b in enumerate(seq):
            after = line.clean_h + (line.ext_clean_h if (k + 1 + int(start.get("count", 0))) % camp == 0 else 0)
            prev_c = ds.materials[seq[k - 1]["material"]].container if k > 0 else start.get("container")
            change = bool(prev_c) and prev_c != ds.materials[b["material"]].container
            occupy(lid, b["fill_s"] - (co if change else 0), b["fill_e"] + after, b["batch_id"])

    # visual inspection: a container change needs a changeover gap
    co_vi = P.get("inspection_changeover_h", 0)
    by_unit = {}
    for b in res.batches:
        by_unit.setdefault(b["insp_unit"], []).append(b)
    for u, bs in by_unit.items():
        bs.sort(key=lambda b: b["insp_s"])
        for x, y in zip(bs, bs[1:]):
            if now_h is not None and y["insp_s"] < now_h and "insp_s" in y.get("executed", []):
                continue  # both inspections are history
            cx, cy = ds.materials[x["material"]].container, ds.materials[y["material"]].container
            if cx != cy and y["insp_s"] - x["insp_e"] < co_vi:
                errs.append(f"{u}: no {co_vi} h changeover between {x['batch_id']} ({cx}) and {y['batch_id']} ({cy})")

    for r, ivs in busy.items():
        for a, b_ in res.downtime.get(r, []):
            ivs.append((a, b_, "DOWNTIME"))
        ivs.sort()
        for (s1, e1, l1), (s2, e2, l2) in zip(ivs, ivs[1:]):
            if s2 < e1:
                errs.append(f"{r}: overlap {l1} [{s1},{e1}) with {l2} [{s2},{e2})")
    return errs

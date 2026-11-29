"""Self-contained HTML report (no external assets): tactical heatmap + operational Gantt."""
from __future__ import annotations

import html
from datetime import timedelta

from .data import Dataset, month_start
from .operational import OperationalResult, utilization
from .tactical import TacticalResult

PRODUCT_COLORS = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2",
                  "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#8cd17d"]
FORMAT_COLORS = {"VIAL": "#4e79a7", "LYO": "#b07aa1", "PFS": "#59a14f"}
RESOURCE_LABEL = {"THAW": "Thaw units", "DISP": "Dispensing", "VESSEL": "Compounding vessels",
                  "LYO": "Freeze dryers", "VI-VIAL": "Visual insp. vials", "VI-SYRINGE": "Visual insp. syringes",
                  "ASSEMBLY": "Assembly", "PACK-VIAL": "Packaging vials", "PACK-SYRINGE": "Packaging syringes"}

CSS = """
:root{--bg:#fbfbfa;--fg:#1d1d1f;--muted:#6b6b70;--card:#fff;--line:#e3e3e0;--grid:#ececea}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--fg:#ececec;--muted:#9a9aa0;--card:#1f1f22;--line:#333338;--grid:#2a2a2e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1500px;margin:0 auto;padding:24px 16px 64px}h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 8px}
p.lead{color:var(--muted);margin:0 0 20px;max-width:900px}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}.kpi b{display:block;font-size:22px}.kpi span{color:var(--muted);font-size:12px}
.scroll{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
table{border-collapse:collapse;font-size:12px}th,td{padding:4px 6px;text-align:center;white-space:nowrap}th{color:var(--muted);font-weight:500}
td.r{text-align:left}.legend{display:flex;flex-wrap:wrap;gap:10px 18px;margin:8px 0;font-size:12px;color:var(--muted)}
.legend i{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:6px;vertical-align:-2px}
svg text{fill:var(--fg);font-size:11px}svg .muted{fill:var(--muted)}.note{color:var(--muted);font-size:12px}
"""


def _heat(u: float) -> tuple:
    """background, text colour for a utilisation value (theme independent)."""
    if u <= 0.005:
        return "transparent", "inherit"
    u = min(u, 1.0)
    if u < 0.85:  # comfortable: one blue ramp
        stops = [(0.0, (232, 241, 250)), (0.6, (127, 176, 222)), (0.85, (39, 100, 170))]
    else:  # near the planning limit: orange to red
        stops = [(0.85, (240, 160, 60)), (1.0, (205, 45, 45))]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if u <= b:
            f = (u - a) / (b - a)
            c = tuple(round(x + (y - x) * f) for x, y in zip(ca, cb))
            break
    lum = 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
    return f"rgb{c}", ("#111" if lum > 150 else "#fff")


def _heatmap(ds: Dataset, tr: TacticalResult) -> str:
    u = tr.utilization.pivot(index="resource", columns="month", values="utilization").fillna(0)
    order = list(ds.lines) + ["THAW", "LYO", "DISP", "VESSEL", "VI-VIAL", "VI-SYRINGE", "ASSEMBLY", "PACK-VIAL", "PACK-SYRINGE"]
    months = list(u.columns)
    h = ["<table><tr><th></th>" + "".join(f"<th>{m[2:4]}/{m[5:]}</th>" for m in months) + "</tr>"]
    for r in order:
        if r not in u.index:
            continue
        label = ds.lines[r].name if r in ds.lines else RESOURCE_LABEL.get(r, r)
        cells = []
        for m in months:
            bg, fg = _heat(u.loc[r, m])
            cells.append(f'<td style="background:{bg};color:{fg}">{u.loc[r, m] * 100:.0f}</td>')
        h.append(f'<tr><td class="r">{html.escape(label)}</td>{"".join(cells)}</tr>')
    plan = tr.plan.groupby(["month", "format"]).batches.sum().unstack(fill_value=0)
    for f in ("VIAL", "LYO", "PFS"):
        if f in plan:
            h.append(f'<tr><td class="r"><i style="display:inline-block;width:10px;height:10px;background:{FORMAT_COLORS[f]};margin-right:6px"></i>Batches {f}</td>'
                     + "".join(f"<td>{int(plan.loc[m, f]) if m in plan.index else 0}</td>" for m in months) + "</tr>")
    tot = tr.plan.groupby("month").batches.sum()
    h.append('<tr><td class="r"><b>Batches total</b></td>' + "".join(f"<td><b>{int(tot.get(m, 0))}</b></td>" for m in months) + "</tr>")
    h.append("</table>")
    return "".join(h)


def _batch_bars(tr: TacticalResult) -> str:
    plan = tr.plan.groupby(["month", "format"]).batches.sum().unstack(fill_value=0)
    months = list(plan.index)
    W, Hh, left, bottom = 1100, 220, 34, 26
    bw = (W - left) / len(months)
    vmax = max(plan.sum(axis=1).max(), 1)
    sc = (Hh - bottom - 10) / vmax
    out = [f'<svg viewBox="0 0 {W} {Hh}" width="100%" role="img" aria-label="Batches per month by format">']
    for g in range(0, int(vmax) + 1, 10):
        y = Hh - bottom - g * sc
        out.append(f'<line x1="{left}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--grid)"/>'
                   f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end" class="muted">{g}</text>')
    for i, m in enumerate(months):
        y = Hh - bottom
        for f in ("VIAL", "LYO", "PFS"):
            n = int(plan.loc[m, f]) if f in plan else 0
            if n:
                hgt = n * sc
                y -= hgt
                out.append(f'<rect x="{left + i * bw + 3:.1f}" y="{y:.1f}" width="{bw - 6:.1f}" height="{hgt:.1f}" fill="{FORMAT_COLORS[f]}"><title>{m} {f}: {n}</title></rect>')
        out.append(f'<text x="{left + i * bw + bw / 2:.1f}" y="{Hh - 8}" text-anchor="middle" class="muted">{m[2:4]}/{m[5:]}</text>')
    out.append("</svg>")
    return "".join(out)


def _gantt(ds: Dataset, res: OperationalResult) -> str:
    P = ds.params
    prod_idx = {p: i for i, p in enumerate(sorted(ds.products))}
    rows = (ds.units_in("THAW") + ds.units_in("DISP") + ds.units_in("VESSEL") + list(ds.lines)
            + ds.units_in("LYO") + ds.units_in("VI-VIAL") + ds.units_in("VI-SYRINGE")
            + ds.units_in("ASSEMBLY") + ds.units_in("PACK-VIAL") + ds.units_in("PACK-SYRINGE"))
    label = {r: (f"{r} {ds.lines[r].name.split(' ')[0]}" if r in ds.lines else f"{r} {RESOURCE_LABEL[ds.units[r]].split(' ')[0]}") for r in rows}
    items = {r: [] for r in rows}

    def add(r, s, e, color, tip, text=""):
        items[r].append((s, e, color, tip, text))

    for b in res.batches:
        c = PRODUCT_COLORS[prod_idx[b["product_id"]] % 10]
        mat = ds.materials[b["material"]]
        base = f'{b["order_no"]} | {b["material"]} {mat.description}'
        add(b["thaw_unit"], b["thaw_s"], b["thaw_e"], c, f"{base} | thaw", b["order_no"])
        add(b["disp_unit"], b["disp_s"], b["disp_e"], c, f"{base} | dispensing")
        add(b["vessel_unit"], b["comp_s"], b["comp_e"], c, f"{base} | compounding", b["order_no"])
        add(b["vessel_unit"], b["comp_e"], b["vessel_e"], c + "66", f"{base} | vessel held for fill + CIP/SIP")
        if "lyo_s" in b:
            e = b["lyo_e"]
            add(b["lyo_unit"], b["lyo_s"], e, c, f"{base} | lyophilisation", b["order_no"])
            add(b["lyo_unit"], e, e + P["lyo_turnaround_h"], "#9a9aa0", f"{b['lyo_unit']} turnaround")
        add(b["insp_unit"], b["insp_s"], b["insp_e"], c, f"{base} | visual inspection", b["order_no"])
        if "asm_s" in b:
            add(b["asm_unit"], b["asm_s"], b["asm_e"], c, f"{base} | assembly")
        if "pack_s" in b:
            add(b["pack_unit"], b["pack_s"], b["pack_e"], c, f"{base} | packaging")
    for e in res.line_events:
        if e["kind"] == "fill":
            b = next(x for x in res.batches if x["batch_id"] == e["batch_id"])
            add(e["line_id"], e["start"], e["end"], PRODUCT_COLORS[prod_idx[b["product_id"]] % 10],
                f'{b["batch_id"]} | {b["material"]} {ds.materials[b["material"]].description} | filling', b["order_no"])
        elif e["kind"] == "clean":
            add(e["line_id"], e["start"], e["end"], "#b5b5b8", "Cleaning + sterilisation")
        elif e["kind"] == "changeover":
            add(e["line_id"], e["start"], e["end"], "#c08a1e", f"Changeover {e.get('detail', '')}")
        else:
            add(e["line_id"], e["start"], e["end"], "#55555a", "Extended cleaning (campaign end)")

    t0 = 0
    t1 = max(res.makespan_h, res.month_end_h) + 12
    left, rowh, top = 110, 22, 26
    W = 1460
    sc = (W - left - 10) / (t1 - t0)
    Hh = top + rowh * len(rows) + 10
    X = lambda h: left + (h - t0) * sc
    out = [f'<svg viewBox="0 0 {W} {Hh}" width="100%" style="min-width:1100px" role="img" aria-label="Operational schedule Gantt chart">',
           '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
           '<rect width="6" height="6" fill="#e15759" fill-opacity=".12"/><line x1="0" y1="0" x2="0" y2="6" stroke="#e15759" stroke-width="2" stroke-opacity=".5"/></pattern></defs>']
    day = 0
    while day * 24 <= t1:
        h = day * 24 - (res.origin.hour)
        if h >= t0:
            d = res.to_datetime(h)
            out.append(f'<line x1="{X(h):.1f}" x2="{X(h):.1f}" y1="{top - 4}" y2="{Hh - 10}" stroke="var(--grid)"/>')
            if d.day % 2 == 1:
                out.append(f'<text x="{X(h) + 2:.1f}" y="{top - 10}" class="muted">{d.day:02d}.{d.month:02d}</text>')
        day += 1
    for i, r in enumerate(rows):
        y = top + i * rowh
        out.append(f'<text x="4" y="{y + 15}">{html.escape(label[r])}</text>')
        for a, b_ in res.downtime.get(r, []):
            a, b_ = max(a, t0), min(b_, t1)
            if b_ > a:
                out.append(f'<rect x="{X(a):.1f}" y="{y + 2}" width="{(b_ - a) * sc:.1f}" height="{rowh - 4}" fill="url(#hatch)"><title>Downtime</title></rect>')
        for s, e, c, tip, text in items[r]:
            tip = f"{tip} | {res.to_datetime(s):%d.%m %H:%M} - {res.to_datetime(e):%d.%m %H:%M}"
            out.append(f'<rect x="{X(s):.1f}" y="{y + 3}" width="{max((e - s) * sc, 1):.1f}" height="{rowh - 6}" rx="2" fill="{c}"><title>{html.escape(tip)}</title></rect>')
            if text and (e - s) * sc > len(text) * 5.6 + 4:
                out.append(f'<text x="{X(s) + 3:.1f}" y="{y + 15}" style="fill:#fff;font-size:10px">{text}</text>')
    for h, name, col in [(res.month_start_h, "now", "var(--muted)"), (res.month_end_h, "window end", "#e15759")]:
        if t0 <= h <= t1:
            out.append(f'<line x1="{X(h):.1f}" x2="{X(h):.1f}" y1="{top - 4}" y2="{Hh - 10}" stroke="{col}" stroke-dasharray="4 3"/>')
    out.append("</svg>")
    return "".join(out)


def render(ds: Dataset, tr: TacticalResult, res: OperationalResult, violations: list) -> str:
    ut = tr.utilization
    months = sorted(ut.month.unique())
    avg = lambda r: ut[ut.resource == r].utilization.mean() * 100
    peak = lambda r: ut[ut.resource == r].utilization.max() * 100
    backlog_batches = sum(r.backlog / ds.materials[r.material].batch_units for r in tr.service.itertuples())
    ou = utilization(ds, res)
    pool_u = {}
    for r in ou:
        pool_u.setdefault(r["pool"], []).append(r)
    pu = {p: sum(x["busy_h"] for x in v) / max(sum(x["avail_h"] for x in v), 1) * 100 for p, v in pool_u.items()}
    late = [b for b in res.batches if b.get("tardiness_h", 0) > 0]
    span_days = (res.makespan_h - res.month_start_h) / 24
    waits = sum(1 for b in res.batches if any(v > res.month_start_h for v in b.get("lb", {}).values()))

    kpis = [
        (f"{len(months)}", f"months, {months[0]} to {months[-1]}"),
        (f"{int(tr.plan.batches.sum())}", f"batches planned ({tr.plan.batches.sum() / len(months):.1f}/month)"),
        (f"{backlog_batches:.1f}", "batches of backlog over horizon"),
        (f"{avg('LYO'):.0f}% / {peak('LYO'):.0f}%", "freeze dryers avg / peak (tactical)"),
        (f"{avg('THAW'):.0f}% / {peak('THAW'):.0f}%", "thaw units avg / peak (tactical)"),
    ]
    okpis = [
        (f"{len(res.batches)}", "process orders scheduled"),
        (f"{span_days:.1f} d", "now to last order packed"),
        (f"{waits}", "orders with a step waiting for material release"),
        (f"{pu.get('LYO', 0):.0f}%", "freeze dryer utilisation"),
        (f"{pu.get('THAW', 0):.0f}%", "thaw unit utilisation"),
        (f"{pu.get('LINE', 0):.0f}%", "filling line occupancy (incl. cleaning)"),
        (f"{len(late)}", "orders packed after their due date"),
        ("OK" if not violations else f"{len(violations)} issues", "independent constraint check"),
    ]
    kp = lambda ks: '<div class="kpis">' + "".join(f'<div class="kpi"><b>{a}</b><span>{html.escape(b)}</span></div>' for a, b in ks) + "</div>"
    prod_legend = "".join(f'<span><i style="background:{PRODUCT_COLORS[i]}"></i>{p} {html.escape(ds.products[p].name)}</span>'
                          for i, p in enumerate(sorted(ds.products)))
    util_rows = "".join(
        f'<tr><td class="r">{r["resource"]}</td><td>{r["pool"]}</td><td>{r["busy_h"]}</td><td>{r["avail_h"]}</td>'
        f'<td style="background:{_heat(r["utilization"])[0]};color:{_heat(r["utilization"])[1]}">{r["utilization"] * 100:.0f}%</td></tr>'
        for r in ou)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Aseptic Scheduling Report</title><style>{CSS}</style></head><body><main>
<h1>Aseptic fill-finish scheduling</h1>
<p class="lead">Shop-floor schedule (constraint programming) of the SAP process orders in a
{(res.month_end_h - res.month_start_h) // 24}-day window, with a {len(months)}-month capacity check of the supply plan (MILP). Synthetic dataset: {len(ds.products)} products, {len(ds.materials)} ERP materials, {len(ds.lines)} filling lines.</p>
{kp(kpis)}
<h2>Capacity check: utilisation per resource and month (%)</h2>
<p class="note">Load divided by available hours after maintenance and shutdowns. The plan may load each pool only up to its efficiency factor
(thaw and freeze dryers 90%, lines 85%), so values near those limits mark the binding bottleneck.</p>
<div class="scroll">{_heatmap(ds, tr)}</div>
<h2>Batches per month by format</h2>
<div class="legend">{''.join(f'<span><i style="background:{c}"></i>{f}</span>' for f, c in FORMAT_COLORS.items())}</div>
<div class="scroll">{_batch_bars(tr)}</div>
<h2>Shop-floor schedule (window from now)</h2>
{kp(okpis)}
<div class="legend">{prod_legend}<span><i style="background:#b5b5b8"></i>cleaning + sterilisation</span>
<span><i style="background:#55555a"></i>extended cleaning (every {ds.params['campaign_size']} batches)</span>
<span><i style="background:#c08a1e"></i>container changeover</span><span><i style="background:url(#hatch);background:#e1575933"></i>downtime</span></div>
<p class="note">Hover a bar for details. Vessel rows show compounding (solid) and the time the vessel stays occupied until the fill ends and it is cleaned (light).
Solver: {res.status}, {res.solve_time_s:.0f}s.</p>
<div class="scroll">{_gantt(ds, res)}</div>
<h2>Utilisation in the scheduling window</h2>
<div class="scroll"><table><tr><th>Resource</th><th>Pool</th><th>Busy h</th><th>Available h</th><th>Utilisation</th></tr>{util_rows}</table></div>
</main></body></html>"""

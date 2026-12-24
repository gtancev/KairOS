"""Figures and tables for the evaluation section, generated from the sweep results.

Usage: python analyze.py [results_ab.jsonl [results_disrupt.jsonl [results_sens.jsonl]]]
Writes ../latex/figures/{baseline,stability,outcomes}.png (600 dpi) and ../latex/results.tex (macros and tables)."""
import json, math, statistics as st, sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
FIG = HERE.parent / "latex" / "figures"
C0, GRID, INK = "#1f77b4", "#cccccc", "#222222"
COL_W = 3.5  # IEEE column width in inches
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7,  # matplotlib's standard font, whatever the local matplotlibrc says
                      "axes.labelsize": 7, "xtick.labelsize": 6.5, "ytick.labelsize": 6.5,
                     "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
                     "xtick.minor.width": 0.4, "ytick.minor.width": 0.4, "xtick.major.size": 2.5,
                     "ytick.major.size": 2.5, "axes.spines.top": False, "axes.spines.right": False})

VARIANTS = ["base", "one_vessel", "no_recv", "one_recv", "stale_matrix", "no_matrix", "tight_holds",
            "long_cleaning", "one_thaw"]
LABEL = {"base": "Base plant", "one_vessel": "One compounding vessel", "no_recv": "No storage vessel",
         "one_recv": "One storage vessel", "stale_matrix": "Stale equipment matrix",
         "no_matrix": "No equipment matrix", "tight_holds": "Tight hold times",
         "long_cleaning": "Long cleaning", "one_thaw": "One thaw unit"}


def load(path):
    rows = [json.loads(l) for l in open(path)]
    by = defaultdict(dict)
    for r in rows:
        by[r["mode"]][(r["seed"], r["variant"])] = r
    return by


def outcome(s):
    if not s["ok"]:
        return "failed"
    if s.get("capacity"):
        return "capacity"
    if s.get("stage3"):
        return "holds"
    if s.get("stage2"):
        return "pins"
    return "normal"


def diag(ax, xs, ys, xlabel, ylabel, log=False, open_pts=None):
    """Paired values of one case or re-plan: x for the reference, y for the compared plan; below the diagonal is better."""
    if log:  # tardiness spans orders of magnitude (capacity-starved variants)
        lo = 10 ** int(math.floor(math.log10(max(1, min(v for v in xs + ys if v > 0)))))
        xs, ys = [max(lo, x) for x in xs], [max(lo, y) for y in ys]
        hi = max(xs + ys) * 1.6
        ax.set_xscale("log"); ax.set_yscale("log")
    else:
        lo, hi = 0, max(xs + ys) * 1.08
    ax.plot([lo, hi], [lo, hi], color=GRID, lw=0.8, ls="--", zorder=1)
    ax.set_xlim(lo, hi); ax.set_ylim(lo, hi)
    if open_pts is None:
        ax.scatter(xs, ys, s=9, color=C0, alpha=0.75, linewidths=0, zorder=3)
    else:  # filled: independent base seeds; open: stress variants of two seeds
        fx = [x for x, o in zip(xs, open_pts) if not o]; fy = [y for y, o in zip(ys, open_pts) if not o]
        ox = [x for x, o in zip(xs, open_pts) if o]; oy = [y for y, o in zip(ys, open_pts) if o]
        ax.scatter(ox, oy, s=11, facecolors="none", edgecolors=C0, linewidths=0.6, zorder=3)
        ax.scatter(fx, fy, s=9, color=C0, linewidths=0, zorder=4)
    ax.set_aspect("equal")
    ax.set_xlabel(xlabel); ax.set_ylabel(ylabel)


DLABEL = {"line_breakdown": "Filling line down 48\\,h", "dryer_down": "Freeze dryer down 72\\,h",
          "vessel_cleaning": "Vessel cleaning +24\\,h", "qa_hold": "QA hold on 2 orders",
          "material_delay": "Material late for 3 orders"}


def disruption_tables(path):
    if not path or not Path(path).exists():
        return ["\\providecommand{\\disrupttable}{\\todo{pending}}"]
    rows = [json.loads(l) for l in open(path)]
    cases = [c for r in rows for c in r["cases"] if c.get("ok")]
    t = ["\\newcommand{\\disrupttable}{%", "\\setlength{\\tabcolsep}{3pt}",
         "\\begin{tabular*}{\\columnwidth}{@{\\extracolsep{\\fill}}lrrrrrrr@{}}", "\\toprule",
         " & Static & \\multicolumn{2}{c}{Rule-based} & \\multicolumn{4}{c}{KairOS} \\\\",
         "\\cmidrule(lr){2-2}\\cmidrule(lr){3-4}\\cmidrule(l){5-8}",
         "Disruption & hit & tard. & moved & tard. & moved & lines & rep. \\\\", "\\midrule"]
    def mean(xs):
        xs = [x for x in xs if x is not None]
        return st.mean(xs) if xs else float("nan")
    for d in list(DLABEL) + ["all"]:
        cs = [c for c in cases if d == "all" or c["disruption"] == d]
        if not cs:
            continue
        rb = [c["rule_based"] for c in cs if c.get("rule_based")]
        k = [c["kairos"] for c in cs]
        if d == "all":
            t.append("\\midrule")
        t.append(f"{'All' if d == 'all' else DLABEL[d]} & {mean([c['static_conflicts'] for c in cs]):.1f} & "
                 f"{mean([x['tard_h'] for x in rb]):.0f} & {mean([x['moved'] for x in rb]):.1f} & "
                 f"{mean([x['tard_h'] for x in k]):.0f} & {mean([x['moved'] for x in k]):.1f} & "
                 f"{mean([x['line_changes'] for x in k]):.1f} & {mean([x['warnings'] + x['pins_missed'] for x in k]):.1f} \\\\")
    t += ["\\bottomrule", "\\end{tabular*}}"]
    allk = [c["kairos"] for c in cases]; allr = [c["rule_based"] for c in cases if c.get("rule_based")]
    t.append(f"\\newcommand{{\\rDisN}}{{{len(cases)}}}")
    t.append(f"\\newcommand{{\\rDisSeeds}}{{{len(rows)}}}")
    t.append(f"\\newcommand{{\\rDisViol}}{{{sum(x['violations'] for x in allk)}}}")
    t.append(f"\\newcommand{{\\rDisFail}}{{{sum(1 for r in rows for c in r['cases'] if not c.get('ok')) + sum(len(r['problems']) for r in rows)}}}")
    t.append(f"\\newcommand{{\\rDisTardK}}{{{st.mean(x['tard_h'] for x in allk):.0f}}}")
    t.append(f"\\newcommand{{\\rDisTardR}}{{{st.mean(x['tard_h'] for x in allr):.0f}}}")
    t.append(f"\\newcommand{{\\rDisMovedK}}{{{st.mean(x['moved'] for x in allk):.1f}}}")
    t.append(f"\\newcommand{{\\rDisMovedR}}{{{st.mean(x['moved'] for x in allr):.1f}}}")
    for f, n, fmt in (("late", "Late", ".1f"), ("line_changes", "Lines", ".1f"), ("mean_shift_h", "Shift", ".0f")):
        t.append(f"\\newcommand{{\\rDis{n}K}}{{{st.mean(x[f] for x in allk):{fmt}}}}")
        t.append(f"\\newcommand{{\\rDis{n}R}}{{{st.mean(x[f] for x in allr):{fmt}}}}")
    t.append(f"\\newcommand{{\\rDisStaticMin}}{{{min(c['static_conflicts'] for c in cases)}}}")
    t.append(f"\\newcommand{{\\rDisStaticMax}}{{{max(c['static_conflicts'] for c in cases)}}}")
    t.append(f"\\newcommand{{\\rDisStatic}}{{{st.mean(c['static_conflicts'] for c in cases):.1f}}}")
    t.append(f"\\newcommand{{\\rDisReported}}{{{sum(x['warnings'] + x['pins_missed'] for x in allk)}}}")
    t.append(f"\\newcommand{{\\rDisFewer}}{{{sum(1 for c in cases if c.get('rule_based') and c['kairos']['moved'] < c['rule_based']['moved'])}}}")
    better = sum(1 for c in cases if c.get("rule_based") and c["kairos"]["tard_h"] <= c["rule_based"]["tard_h"])
    t.append(f"\\newcommand{{\\rDisBetter}}{{{better}}}")
    return t


SLABEL = [("aware", "Default"), ("wstab8", "$w_\\rho = 8$"), ("wstab120", "$w_\\rho = 120$"),
          ("wmar500", "$w_\\mu = 500$"), ("wmar8000", "$w_\\mu = 8000$")]


def sensitivity_tables(path, aware, M):
    if not path or not Path(path).exists():
        return ["\\providecommand{\\sensitivitytable}{\\todo{pending}}"]
    rows = [json.loads(l) for l in open(path)]
    by = {}
    for r in rows:
        by.setdefault(r["mode"], {})[(r["seed"], r["variant"])] = r
    by["aware"] = {k: v for k, v in aware.items() if k[1] == "base"}
    t = ["\\newcommand{\\sensitivitytable}{%", "\\setlength{\\tabcolsep}{3pt}", "\\begin{tabular}{@{}lrrrrr@{}}", "\\toprule",
         "Weights & Tard.\\ (h) & Moved & Shift (h) & Pins rel. & Hold exc. \\\\", "\\midrule"]
    for mode, label in SLABEL:
        ss = [s for r in by.get(mode, {}).values() for s in r["solves"][1:] if s["ok"]]
        if not ss:
            continue
        t.append(f"{label} & {st.mean(s['tard_h'] for s in ss):.0f} & {st.mean(s.get('moved', 0) for s in ss):.1f} & "
                 f"{st.mean(s.get('mean_shift_h', 0) for s in ss):.0f} & "
                 f"{round(100 * sum(1 for s in ss if s.get('stage2')) / len(ss))}\\,\\% & "
                 f"{round(100 * sum(1 for s in ss if s.get('stage3')) / len(ss))}\\,\\% \\\\")
    t += ["\\bottomrule", "\\end{tabular}}"]
    return t


def necessity(path, M):
    """R2: were the relaxations necessary? A relaxation is proven necessary when every stage it skipped was
    proven infeasible; otherwise the re-plan was solved again with a ten times longer limit."""
    if not Path(path).exists():
        return
    rows = [json.loads(l) for l in open(path)]
    re = [s for r in rows for s in r["solves"][1:] if s["ok"]]
    rel = [s for s in re if s.get("stage2") or s.get("stage3") or s.get("capacity")]
    M["nTwoSolves"] = sum(len(r["solves"]) for r in rows)
    M["nTwoViol"] = sum(1 for r in rows for p in r["problems"] if "rule check" in p)
    M["nTwoFailed"] = sum(1 for r in rows for s in r["solves"] if not s["ok"])
    M["nRelaxed"] = len(rel)
    M["nReplansTwo"] = len(re)
    M["nProven"] = sum(1 for s in rel if s.get("proven"))
    chk = [s["recheck"] for s in rel if s.get("recheck")]
    M["nRecheck"] = len(chk)
    M["nRecheckSame"] = sum(1 for c in chk if c.get("capacity") or c.get("stage2") or c.get("stage3"))
    M["nUnneeded"] = M["nRelaxed"] - M["nProven"] - M["nRecheckSame"]


SWEIGHTS = [("nostab", "none"), ("wstab2", "2"), ("wstab8", "8"), ("aware", "30"), ("wstab120", "120"),
            ("wstab500", "500"), ("wstab2000", "2000")]


def tradeoff(path, ab, M):
    """R4: stability weight against fills moved and lateness (re-plans of the ten base cases)."""
    if not Path(path).exists():
        return
    by = {}
    for r in map(json.loads, open(path)):
        by.setdefault(r["mode"], {})[r["seed"]] = r
    for mode in ("aware", "nostab"):
        by[mode] = {k[0]: v for k, v in ab.get(mode, {}).items() if k[1] == "base"}
    xs, labels, mv, mv_e, td, td_e = [], [], [], [], [], []
    for i, (mode, lab) in enumerate(SWEIGHTS):
        cases = by.get(mode, {})
        per = [([s["moved"] for s in r["solves"][1:] if s["ok"]], [s["tard_h"] for s in r["solves"][1:] if s["ok"]])
               for r in cases.values()]
        per = [(st.mean(a), st.mean(b)) for a, b in per if a]
        if len(per) < 2:
            continue
        xs.append(i); labels.append(lab)
        m = [a for a, _ in per]; t = [b for _, b in per]
        mv.append(st.mean(m)); mv_e.append(st.stdev(m) / math.sqrt(len(m)))
        td.append(st.mean(t)); td_e.append(st.stdev(t) / math.sqrt(len(t)))
        key = {"none": "None", "2": "Two", "8": "Eight", "30": "Default", "120": "OneTwenty", "500": "FiveHundred",
               "2000": "TwoThousand"}[lab]
        M["moved" + key] = round(st.mean(m), 1); M["tard" + key] = round(st.mean(t))
    if not xs:
        return
    fig, axs = plt.subplots(1, 2, figsize=(COL_W, 1.7))
    for ax, y, e, lab in ((axs[0], mv, mv_e, "Fills moved per re-plan"), (axs[1], td, td_e, "Total tardiness\nper re-plan (h)")):
        ax.errorbar(xs, y, yerr=e, color=C0, lw=1.0, marker="o", ms=3, capsize=1.5, elinewidth=0.6)
        ax.set_xticks(xs, labels, fontsize=6, rotation=45); ax.set_xlabel(r"Stability weight $w_\rho$", labelpad=1)
        ax.set_ylabel(lab); ax.set_ylim(0, max(a + b for a, b in zip(y, e)) * 1.1)
        ax.axvline(xs[labels.index("30")], color=GRID, lw=0.8, ls="--", zorder=0)
    fig.tight_layout(pad=0.3, w_pad=1.2); fig.savefig(FIG / "tradeoff.png", dpi=600); plt.close(fig)
    t = [v for k, v in M.items() if k.startswith("tard") and k[4:] in ("Two", "Eight", "Default", "OneTwenty", "FiveHundred", "TwoThousand")]
    M["tardSpread"] = round(100 * (max(t) - min(t)) / M["tardDefault"])
    # margin weight: one sentence instead of a table
    for mode, key in (("wmar500", "MarLo"), ("wmar8000", "MarHi")):
        ss = [s for r in by.get(mode, {}).values() for s in r["solves"][1:] if s["ok"]]
        if ss:
            M["tard" + key] = round(st.mean(s["tard_h"] for s in ss))


SGRID = [(21, 60), (42, 10), (42, 30), (42, 60), (42, 300), (84, 60), (126, 60), (126, 300)]


def scale_table(path, M):
    """R5, R6: first plans by window length and time limit, over the base seeds."""
    if not Path(path).exists():
        return ["\\providecommand{\\scaletable}{pending}"]
    rows = [json.loads(l) for l in open(path)]
    M["nScaleSeeds"] = len(rows)
    # spans the column: the free space goes between the columns
    t = ["\\newcommand{\\scaletable}{%", "\\setlength{\\tabcolsep}{4pt}",
         "\\begin{tabular*}{\\columnwidth}{@{\\extracolsep{\\fill}}rrrrrr@{}}", "\\toprule",
         "Window & Limit & Batches & Plans & Tardiness & Gap \\\\",
         "(days) & (s) & (median) & found & vs.\\ rule & (median) \\\\", "\\midrule"]
    for days, tl in SGRID:
        rr = [x for r in rows for x in r["runs"] if x["days"] == days and x["tl"] == tl]
        ok = [x for x in rr if x.get("ok")]
        if not rr:
            continue
        red = [1 - x["tard_h"] / x["rule_based"]["tard_h"] for x in ok if x.get("rule_based") and x["rule_based"]["tard_h"]]
        gap = [x["objective"] / x["bound"] for x in ok if x.get("bound")]
        bat = st.median(x["batches"] for x in ok) if ok else 0
        t.append(f"{days} & {tl} & {bat:.0f} & {len(ok)}/{len(rr)} & "
                 f"{'$-$' + str(round(100 * st.median(red))) + chr(92) + ',' + chr(92) + '%' if red else '--'} & "
                 f"{st.median(gap):.1f}$\\times$ \\\\" if gap else f"{days} & {tl} & -- & 0/{len(rr)} & -- & -- \\\\")
        key = f"D{'abcdefghijklmnopqrstuvwxyz'[SGRID.index((days, tl))]}"
        if red:
            M["scaleRed" + key] = round(100 * st.median(red))
        M["scaleOk" + key] = len(ok); M["scaleN" + key] = len(rr)
        if ok:
            M["scaleBatches" + key] = round(bat)
        if gap:
            M["scaleGap" + key] = round(st.median(gap), 1)
        if ok:
            M["scaleViol" + key] = sum(x.get("violations", 0) for x in ok)
    for days, key in ((42, "Mid"), (126, "Long")):
        pr = [(R[(days, 60)], R[(days, 300)]) for R in ({(x["days"], x["tl"]): x for x in r["runs"]} for r in rows)
              if R.get((days, 60), {}).get("ok") and R.get((days, 300), {}).get("ok")]
        if pr:
            M["scaleBetter" + key] = sum(b["tard_h"] < 0.95 * a["tard_h"] for a, b in pr)
            M["scaleWorse" + key] = sum(b["tard_h"] > 1.05 * a["tard_h"] for a, b in pr)
            M["scalePairs" + key] = len(pr)
            M["scaleGain" + key] = round(100 * st.median(1 - b["tard_h"] / a["tard_h"] for a, b in pr if a["tard_h"]))
    t += ["\\bottomrule", "\\end{tabular*}}"]
    return t


def repro(path, M):
    """R10: each first plan twice under the deterministic limit and twice under the wall clock."""
    if not Path(path).exists():
        return
    rows = [json.loads(l) for l in open(path)]
    det, wall, cost, secs = [], [], [], []
    for r in rows:
        R = {(x["kind"], x["rep"]): x for x in r["runs"] if x.get("ok")}
        if all(k in R for k in (("det", 1), ("det", 2), ("wall", 1), ("wall", 2))):
            d1, d2, w1, w2 = R["det", 1], R["det", 2], R["wall", 1], R["wall", 2]
            det.append(d1["plan"] == d2["plan"])
            wall.append((w1["plan"] == w2["plan"], abs(w1["tard_h"] - w2["tard_h"]) / max(w1["tard_h"], w2["tard_h"], 1)))
            cost.append(d1["tard_h"] / max((w1["tard_h"] + w2["tard_h"]) / 2, 1) - 1)
            secs += [d1["wall_s"], d2["wall_s"]]
    if not det:
        return
    M["reproN"] = len(det)
    M["reproSame"] = sum(det)
    M["reproWallSame"] = sum(s for s, _ in wall)
    M["reproWallDiff"] = round(100 * max(d for _, d in wall))
    M["reproWallDiffMed"] = round(100 * st.median(d for _, d in wall))
    M["reproCost"] = round(100 * st.median(cost))
    M["reproSecs"] = round(st.median(secs))


def main(path):
    by = load(path)
    aware = by.get("aware", {})
    M, tex = {}, []

    # Rule check: unexplained violations per solve, all modes
    solves = [s for mode in by.values() for r in mode.values() for s in r["solves"]]
    M["nSolves"] = len(solves)
    M["nViol"] = sum(1 for mode in by.values() for r in mode.values() for p in r["problems"] if "rule check" in p)
    M["nFailed"] = sum(1 for s in solves if not s["ok"])
    M["nRestarted"] = sum(1 for s in solves if s.get("restarted"))
    M["nCases"] = len(aware)

    # Fig. 3: rule-based plan vs KairOS on first plans
    fkeys = [k for k, r in aware.items() if r["solves"] and r["solves"][0]["ok"] and r["solves"][0].get("rule_based")]
    first = [aware[k]["solves"][0] for k in fkeys]
    isvar = [k[1] != "base" for k in fkeys]
    rb_t = [s["rule_based"]["tard_h"] for s in first]; k_t = [s["tard_h"] for s in first]
    rb_l = [s["rule_based"]["late"] for s in first]; k_l = [s["late"] for s in first]
    fig, axs = plt.subplots(1, 2, figsize=(COL_W, 1.9))
    diag(axs[0], rb_t, k_t, "Total tardiness,\nrule-based plan (h)", "Total tardiness,\noptimised plan (h)", log=True, open_pts=isvar)
    diag(axs[1], rb_l, k_l, "Late orders,\nrule-based plan", "Late orders,\noptimised plan", open_pts=isvar)
    fig.tight_layout(pad=0.3, w_pad=1.5); fig.savefig(FIG / "baseline.png", dpi=600); plt.close(fig)
    M["nFirst"] = len(first)
    # Headline over the independent base seeds; the stress variants reuse two seeds and are reported apart
    cases = [(k, r["solves"][0]) for k, r in aware.items() if r["solves"] and r["solves"][0]["ok"] and r["solves"][0].get("rule_based")]
    gain = lambda s: 1 - s["tard_h"] / s["rule_based"]["tard_h"]
    red = [gain(s) for k, s in cases if k[1] == "base"]
    M["nBase"] = len(red)
    M["tardRed"] = round(100 * st.median(red))
    M["tardRedMin"] = round(100 * min(red)); M["tardRedMax"] = round(100 * max(red))
    import random
    rng = random.Random(1)  # bootstrap over the base seeds: 95 % interval of the median reduction
    meds = sorted(st.median(rng.choices(red, k=len(red))) for _ in range(10000))
    M["tardRedLo"], M["tardRedHi"] = round(100 * meds[250]), round(100 * meds[9749])
    qs = st.quantiles(red, n=4); M["tardRedQone"], M["tardRedQthree"] = round(100 * qs[0]), round(100 * qs[2])
    base_first = [s for k, s in cases if k[1] == "base"]
    M["lateRB"] = sum(s["rule_based"]["late"] for s in base_first); M["lateK"] = sum(s["late"] for s in base_first)
    for seed, name in ((3, "Three"), (8, "Eight")):
        g = [gain(s) for k, s in cases if k[0] == seed and k[1] not in ("base", "one_thaw")]
        M[f"var{name}Lo"], M[f"var{name}Hi"] = round(100 * min(g)), round(100 * max(g))
    g = [gain(s) for k, s in cases if k[1] == "one_thaw"]
    M["thawLo"], M["thawHi"] = round(100 * min(g)), round(100 * max(g))
    M["nOptimal"] = sum(1 for s in solves if s.get("status") == "OPTIMAL")
    M["firstBetter"] = sum(1 for k, r in zip(k_t, rb_t) if k < r)

    # Fig. 4: stability, KairOS vs re-planning without stability cost (same case and day)
    nostab = by.get("nostab", {})
    pairs = []
    for key, r in aware.items():
        o = nostab.get(key)
        if not o:
            continue
        for a, b in zip(r["solves"][1:], o["solves"][1:]):
            if a["ok"] and b["ok"] and "moved" in a and "moved" in b:
                pairs.append((a, b))
    if pairs:
        fig, axs = plt.subplots(1, 2, figsize=(COL_W, 1.9), gridspec_kw={"width_ratios": [1, 1.25]})
        # left: mean fills moved per re-plan, one line per case
        per_case = defaultdict(lambda: [[], []])
        for key, r in aware.items():
            o = nostab.get(key)
            if not o:
                continue
            for a, b in zip(r["solves"][1:], o["solves"][1:]):
                if a["ok"] and b["ok"] and "moved" in a and "moved" in b:
                    per_case[key][0].append(b["moved"]); per_case[key][1].append(a["moved"])
        ax = axs[0]
        for n_, k_ in per_case.values():
            ax.plot([0, 1], [st.mean(n_), st.mean(k_)], color=C0, alpha=0.35, lw=0.7, marker="o", ms=2.2, mew=0)
        mn = st.median(st.mean(v[0]) for v in per_case.values()); mk = st.median(st.mean(v[1]) for v in per_case.values())
        ax.plot([0, 1], [mn, mk], color=INK, lw=1.6, marker="o", ms=3.5, zorder=5)
        ax.text(1.08, mk, "median", va="center", fontsize=6)
        ax.set_xticks([0, 1], ["Without", "With"]); ax.set_xlabel("Stability term"); ax.set_xlim(-0.3, 1.45); ax.set_ylim(0, None)
        ax.set_ylabel("Fills moved per re-plan\n(mean per case)")
        # right: tardiness ratio per re-plan, centred on 1 (no cost)
        ax = axs[1]
        q = [a["tard_h"] / b["tard_h"] for a, b in pairs if b["tard_h"] > 0]
        edges = [2 ** (e / 4) for e in range(-8, 5)]
        ax.hist(q, bins=edges, color=C0, alpha=0.8, edgecolor="white", linewidth=0.5)
        ax.set_xscale("log", base=2); ax.set_xticks([0.25, 0.5, 1, 2], ["0.25", "0.5", "1", "2"])
        ax.minorticks_off()
        ax.axvline(1, color=INK, lw=0.8, ls="--")
        ax.set_xlabel("Tardiness ratio per re-plan,\nwith / without stability term")
        ax.set_ylabel("Re-plans")
        ax.text(0.03, 0.95, f"median {st.median(q):.2f}", transform=ax.transAxes, va="top", fontsize=6)
        fig.tight_layout(pad=0.3, w_pad=1.2); fig.savefig(FIG / "stability.png", dpi=600); plt.close(fig)
        M["nPairs"] = len(pairs)
        M["movedK"] = round(st.mean(a["moved"] for a, b in pairs), 1)
        M["movedN"] = round(st.mean(b["moved"] for a, b in pairs), 1)
        M["shiftK"] = round(st.mean(a["mean_shift_h"] for a, b in pairs), 1)
        M["shiftN"] = round(st.mean(b["mean_shift_h"] for a, b in pairs), 1)
        M["linesK"] = round(st.mean(a["line_changes"] for a, b in pairs), 1)
        M["linesN"] = round(st.mean(b["line_changes"] for a, b in pairs), 1)
        M["tardK"] = round(st.mean(a["tard_h"] for a, b in pairs))
        M["tardN"] = round(st.mean(b["tard_h"] for a, b in pairs))

    # Fig. 5: outcome per stress variant (re-plans and first plans, KairOS)
    cats = ["normal", "pins", "holds", "capacity", "failed"]
    clab = ["Normal", "Pins\nrelaxed", "Hold\nexceeded", "Window\nextended", "No\nplan"]
    counts = {v: defaultdict(int) for v in VARIANTS}
    for (seed, v), r in aware.items():
        for s in r["solves"][1:]:  # re-plans: first plans have nothing published or in process to relax
            counts[v][outcome(s)] += 1
    vs = [v for v in VARIANTS if sum(counts[v].values())]
    if vs:
        data = [[counts[v][c] / sum(counts[v].values()) for c in cats] for v in vs]
        fig, ax = plt.subplots(figsize=(COL_W, 0.2 * len(vs) + 0.85))
        ax.imshow(data, cmap="Blues", vmin=0, vmax=1.15, aspect="auto")
        for i, row in enumerate(data):
            for j, x in enumerate(row):
                ax.text(j, i, f"{round(100 * x)}%", ha="center", va="center", fontsize=6.5,
                        color="white" if x > 0.6 else (INK if x else "#aaaaaa"))
        ax.set_xticks(range(len(cats)), clab, fontsize=5.5); ax.set_yticks(range(len(vs)), [LABEL[v] for v in vs])
        ax.set_xticks([x - 0.5 for x in range(1, len(cats))], minor=True)
        ax.set_yticks([y - 0.5 for y in range(1, len(vs))], minor=True)
        ax.grid(which="minor", color="white", lw=1.2); ax.tick_params(which="both", length=0)
        ax.xaxis.tick_top(); ax.xaxis.set_label_position("top")
        ax.set_xlabel("Last fallback stage (share of re-plans)", labelpad=4)
        ax.set_ylabel("Stress variant")
        for sp in ax.spines.values():
            sp.set_visible(False)
        fig.tight_layout(pad=0.3); fig.savefig(FIG / "outcomes.png", dpi=600); plt.close(fig)
    allS = [s for r in aware.values() for s in r["solves"]]
    reS = [s for r in aware.values() for s in r["solves"][1:]]
    for c in cats:
        M["out" + c.capitalize()] = round(100 * sum(1 for s in reS if outcome(s) == c) / max(1, len(reS)))

    # Optimality gap (objective over bound) for KairOS plans
    gaps = [s["objective"] / s["bound"] for s in allS if s["ok"] and s.get("bound")]
    if gaps:
        M["gapMed"] = round(st.median(gaps), 1)
        M["optimal"] = sum(1 for s in allS if s.get("status") == "OPTIMAL")
    M["wallMed"] = round(st.median(s["wall_s"] for s in allS)) if allS else 0

    # Warm start: hold-time-aware vs naive (same cases)
    naive = by.get("naive", {})
    rows = []
    for name, d in (("Hold-time-aware", aware), ("Naive", naive)):
        ks = [k for k in aware if k in naive]
        ss = [s for k in ks for s in d[k]["solves"][1:]]
        if not ss:
            continue
        ok = [s for s in ss if s["ok"]]
        rows.append((name, len(ss), sum(1 for s in ss if s.get("stage3")), sum(1 for s in ss if not s["ok"]),
                     round(st.median(s["max_late_h"] for s in ok)), max(s["max_late_h"] for s in ok),
                     sum(1 for s in ok if s.get("status") == "OPTIMAL" or s.get("objective")) and
                     round(st.median(s["objective"] / s["bound"] for s in ok if s.get("bound")), 1)))
    if rows:
        tex.append("\\newcommand{\\warmstarttable}{%\n\\setlength{\\tabcolsep}{4pt}\n\\begin{tabular}{@{}lrrrrr@{}}\n\\toprule\n"
                   "Warm start & Re-plans & Hold & No & Max.\\ lateness & Gap \\\\\n"
                   " & & exceeded & plan & med.\\ / worst (h) & med. \\\\\n\\midrule")
        for n, a, b, c, d, e, f in rows:
            tex.append(f"{n} & {a} & {b} & {c} & {d} / {e} & {f}$\\times$ \\\\")
        tex.append("\\bottomrule\n\\end{tabular}}")

    for k in ("nPairs", "movedK", "movedN", "shiftK", "shiftN", "linesK", "linesN", "tardK", "tardN", "gapMed"):
        M.setdefault(k, "??")
    tex += disruption_tables(DISRUPT) + sensitivity_tables(SENS, aware, M)
    necessity(HERE / "results_r2.jsonl", M)
    tradeoff(SENS, by, M)
    tex += scale_table(HERE / "results_scale.jsonl", M)
    repro(HERE / "results_repro.jsonl", M)
    out = ["% Generated by docs/paper/analysis/analyze.py; do not edit."]
    out += [f"\\newcommand{{\\r{k}}}{{{v}}}" for k, v in M.items()]
    (HERE.parent / "latex" / "results.tex").write_text("\n".join(out + tex) + "\n")
    for k, v in M.items():
        print(f"{k:12} {v}")


if __name__ == "__main__":
    DISRUPT = sys.argv[2] if len(sys.argv) > 2 else HERE / "results_disrupt.jsonl"
    SENS = sys.argv[3] if len(sys.argv) > 3 else HERE / "results_sens.jsonl"
    main(sys.argv[1] if len(sys.argv) > 1 else HERE / "results_ab.jsonl")

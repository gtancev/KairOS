"""Figures and tables for the evaluation section, generated from the sweep results.

Usage: python analyze.py results_ab.jsonl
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


def diag(ax, xs, ys, xlabel, ylabel, log=False, better="Optimised\nbetter"):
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
    ax.scatter(xs, ys, s=9, color=C0, alpha=0.75, linewidths=0, zorder=3)
    ax.set_aspect("equal")
    ax.set_xlabel(xlabel); ax.set_ylabel(ylabel)
    ax.text(0.97, 0.05, better, transform=ax.transAxes, ha="right", va="bottom", fontsize=6, color="#666666")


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
    first = [r["solves"][0] for r in aware.values() if r["solves"] and r["solves"][0]["ok"] and r["solves"][0].get("rule_based")]
    rb_t = [s["rule_based"]["tard_h"] for s in first]; k_t = [s["tard_h"] for s in first]
    rb_l = [s["rule_based"]["late"] for s in first]; k_l = [s["late"] for s in first]
    fig, axs = plt.subplots(1, 2, figsize=(COL_W, 1.9))
    diag(axs[0], rb_t, k_t, "Total tardiness,\nrule-based plan (h)", "Total tardiness,\noptimised plan (h)", log=True)
    diag(axs[1], rb_l, k_l, "Late orders,\nrule-based plan", "Late orders,\noptimised plan")
    fig.tight_layout(pad=0.3, w_pad=1.5); fig.savefig(FIG / "baseline.png", dpi=600); plt.close(fig)
    red = [1 - k / r for k, r in zip(k_t, rb_t) if r > 0]
    M["nFirst"] = len(first)
    M["tardRed"] = round(100 * st.median(red))
    M["tardRedMin"] = round(100 * min(red)); M["tardRedMax"] = round(100 * max(red))
    M["lateRB"] = sum(rb_l); M["lateK"] = sum(k_l)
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
        for s in r["solves"]:
            counts[v][outcome(s)] += 1
    vs = [v for v in VARIANTS if sum(counts[v].values())]
    if vs:
        data = [[counts[v][c] / sum(counts[v].values()) for c in cats] for v in vs]
        fig, ax = plt.subplots(figsize=(COL_W, 0.2 * len(vs) + 0.85))
        ax.imshow(data, cmap="Blues", vmin=0, vmax=1.15, aspect="auto")
        for i, row in enumerate(data):
            for j, x in enumerate(row):
                ax.text(j, i, f"{round(100 * x)}", ha="center", va="center", fontsize=6.5,
                        color="white" if x > 0.6 else (INK if x else "#aaaaaa"))
        ax.set_xticks(range(len(cats)), clab, fontsize=5.5); ax.set_yticks(range(len(vs)), [f"{LABEL[v]} ({sum(counts[v].values())})" for v in vs])
        ax.set_xticks([x - 0.5 for x in range(1, len(cats))], minor=True)
        ax.set_yticks([y - 0.5 for y in range(1, len(vs))], minor=True)
        ax.grid(which="minor", color="white", lw=1.2); ax.tick_params(which="both", length=0)
        ax.xaxis.tick_top(); ax.xaxis.set_label_position("top")
        ax.set_xlabel("Last fallback stage (% of solves)", labelpad=4)
        ax.set_ylabel("Stress variant (solves)")
        for sp in ax.spines.values():
            sp.set_visible(False)
        fig.tight_layout(pad=0.3); fig.savefig(FIG / "outcomes.png", dpi=600); plt.close(fig)
    allS = [s for r in aware.values() for s in r["solves"]]
    for c in cats:
        M["out" + c.capitalize()] = round(100 * sum(1 for s in allS if outcome(s) == c) / max(1, len(allS)))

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
    out = ["% Generated by docs/paper/analysis/analyze.py; do not edit."]
    out += [f"\\newcommand{{\\r{k}}}{{{v}}}" for k, v in M.items()]
    (HERE.parent / "latex" / "results.tex").write_text("\n".join(out + tex) + "\n")
    for k, v in M.items():
        print(f"{k:12} {v}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else HERE / "results_ab.jsonl")

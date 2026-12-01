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
BLUE, ORANGE, INK, MUTED, GRID = "#257de0", "#f47230", "#222222", "#6b6b6b", "#d9d9d9"
COL_W = 3.5  # IEEE column width in inches
plt.rcParams.update({"font.family": "serif", "font.serif": ["STIXGeneral", "DejaVu Serif"], "mathtext.fontset": "stix",
                     "font.size": 8, "axes.labelsize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
                     "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.spines.top": False, "axes.spines.right": False, "pdf.fonttype": 42})

VARIANTS = ["base", "one_vessel", "no_recv", "one_recv", "stale_matrix", "no_matrix", "tight_holds",
            "long_cleaning", "one_thaw"]
LABEL = {"base": "Base plant", "one_vessel": "One vessel", "no_recv": "No receiving vessels",
         "one_recv": "One receiving vessel", "stale_matrix": "Stale equipment matrix",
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


def diag(ax, xs, ys, color, xlabel, ylabel, log=False):
    if log:  # tardiness spans orders of magnitude (capacity-starved variants); zero shown at the floor
        lo = 10 ** int(math.floor(math.log10(max(1, min(v for v in xs + ys if v > 0)))))
        xs, ys = [max(lo, x) for x in xs], [max(lo, y) for y in ys]
        hi = max(xs + ys) * 1.5
        ax.set_xscale("log"); ax.set_yscale("log")
        ax.plot([lo, hi], [lo, hi], color=GRID, lw=1, zorder=1)
        ax.set_xlim(lo, hi); ax.set_ylim(lo, hi)
    else:
        hi = max(xs + ys) * 1.08
        ax.plot([0, hi], [0, hi], color=GRID, lw=1, zorder=1)
        ax.set_xlim(0, hi); ax.set_ylim(0, hi)
    ax.scatter(xs, ys, s=16, color=color, edgecolor="white", linewidth=0.6, zorder=3)
    ax.set_aspect("equal")
    ax.set_xlabel(xlabel); ax.set_ylabel(ylabel)
    ax.grid(color=GRID, lw=0.4, alpha=0.6); ax.set_axisbelow(True)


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
    fig, axs = plt.subplots(1, 2, figsize=(COL_W, 1.85))
    diag(axs[0], rb_t, k_t, BLUE, "Rule-based plan (h)", "KairOS (h)", log=True)
    axs[0].set_title("Total tardiness", fontsize=8, color=INK)
    diag(axs[1], rb_l, k_l, BLUE, "Rule-based plan", "KairOS")
    axs[1].set_title("Late orders", fontsize=8, color=INK)
    fig.tight_layout(pad=0.3, w_pad=1.2); fig.savefig(FIG / "baseline.png", dpi=600); plt.close(fig)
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
        fig, axs = plt.subplots(1, 2, figsize=(COL_W, 1.85))
        diag(axs[0], [b["moved"] for a, b in pairs], [a["moved"] for a, b in pairs], BLUE,
             "No stability cost", "KairOS")
        axs[0].set_title("Fills moved per re-plan", fontsize=8, color=INK)
        diag(axs[1], [b["tard_h"] for a, b in pairs], [a["tard_h"] for a, b in pairs], BLUE,
             "No stability cost (h)", "KairOS (h)", log=True)
        axs[1].set_title("Total tardiness", fontsize=8, color=INK)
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
    clab = ["Normal", "Pins\nrelaxed", "Hold\nexceeded", "Window\nextended", "No plan"]
    counts = {v: defaultdict(int) for v in VARIANTS}
    for (seed, v), r in aware.items():
        for s in r["solves"]:
            counts[v][outcome(s)] += 1
    vs = [v for v in VARIANTS if sum(counts[v].values())]
    if vs:
        data = [[counts[v][c] / sum(counts[v].values()) for c in cats] for v in vs]
        fig, ax = plt.subplots(figsize=(COL_W, 0.24 * len(vs) + 0.75))
        ax.imshow(data, cmap=matplotlib.colors.LinearSegmentedColormap.from_list("b", ["#ffffff", "#cce3fd", "#257de0", "#0e3d7e"]),
                  vmin=0, vmax=1, aspect="auto")
        for i, row in enumerate(data):
            for j, x in enumerate(row):
                if x:
                    ax.text(j, i, f"{round(100 * x)}", ha="center", va="center", fontsize=7,
                            color="white" if x > 0.5 else INK)
        ax.set_xticks(range(len(cats)), clab); ax.set_yticks(range(len(vs)), [f"{LABEL[v]} ({sum(counts[v].values())})" for v in vs])
        ax.xaxis.tick_top(); ax.tick_params(length=0)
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

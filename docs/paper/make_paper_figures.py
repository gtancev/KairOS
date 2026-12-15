"""Draws the two schematic figures of the paper: latex/figures/process.svg and latex/figures/architecture.svg.

Same drawing helpers as the user guide (docs/make_diagrams.py), but without titles, legends and user
instructions: in the paper, the caption carries the explanation.
Usage: python docs/paper/make_paper_figures.py  (then convert the SVGs to PDF)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import make_diagrams as md  # noqa: E402

OUT = HERE / "latex" / "figures"


def bare(w, h, y0=0):
    """A drawing without title or subtitle; the view starts at y0."""
    md.W, md.H = w, h
    s = md.Svg("", "")
    s.o = s.o[:3]  # svg, defs, background; drop title, subtitle and rule
    s.o[0] = s.o[0].replace(f'viewBox="0 0 {w} {h}" width="210mm" height="297mm"',
                            f'viewBox="0 {y0} {w} {h - y0}" width="{w}" height="{h - y0}"')
    s.o[2] = f'<rect y="{y0}" width="{w}" height="{h - y0}" fill="#ffffff"/>'
    return s


def process():
    s = bare(960, 276, 86)
    steps = [("Thawing", ["drug substance", "36–60 h"], "tool", False, 1), ("Dispensing", ["booth, 3 h"], "tool", False, 1),
             ("Compounding", ["mixing in the compounding vessel,", "then filtration into a storage vessel"], "tool", False, 2),
             ("Filling", ["filling line"], "core", False, 1),
             ("Freeze-drying", ["lyophilised vials", "62–130 h"], "tool", True, 1), ("Visual", ["inspection"], "tool", False, 1),
             ("Assembly", ["syringes"], "tool", True, 1), ("Packaging", ["all formats"], "tool", False, 1)]
    w, gap, x0, y = 88, 12, 40, 185
    xs, ws, x = [], [], x0
    for st in steps:
        xs.append(x); ws.append(st[4] * w + (st[4] - 1) * gap); x += ws[-1] + gap
    for x, wd, (t, sub, k, dashed, _n) in zip(xs, ws, steps):
        s.box(x, y, wd, 64, t, sub, k, dashed=dashed, tsize=11, ssize=9.5)
    for i in range(len(xs) - 1):
        s.arrow([(xs[i] + ws[i], y + 32), (xs[i + 1] - 2, y + 32)])
    xc = xs[2] + ws[2] / 2
    s.text(xs[2] + ws[2] / 4, y + 78, "mixing, 3 h", 9.5, "middle", fill="#3a4250")
    s.text(xs[2] + 3 * ws[2] / 4, y + 78, "filtration, 3 h", 9.5, "middle", fill="#3a4250")

    def bracket(xa, xb, yb, text):
        s.o.append(f'<path d="M{xa},{y-4} L{xa},{yb} L{xb},{yb} L{xb},{y-4}" fill="none" stroke="#b8423a" '
                   f'stroke-width="1.4" stroke-dasharray="4 3"/>')
        s.text((xa + xb) / 2, yb - 6, text, 10.5, "middle", "bold", "#b8423a")
    bracket(xs[0] + w - 10, xs[1] + 12, 160, "thawed ≤ 24 h")
    bracket(xs[1] + w - 10, xs[2] + 12, 136, "dispensed ≤ 12 h")
    bracket(xc - 30, xc + 30, 160, "bioburden ≤ 12 h")
    bracket(xs[2] + ws[2] - 10, xs[3] + w - 12, 112, "sterile bulk ≤ 24 h to the end of filling")
    bracket(xs[3] + w - 10, xs[4] + 12, 160, "≤ 2 h")
    # due date above the last steps, joined to packaging (keeps the figure low)
    bx, bw, by, bh = xs[6] - 100, xs[7] + w - xs[6] + 100, 96, 58
    s.box(bx, by, bw, bh, "Due date", ["packed by the end of the ERP basic finish date;", "QC and QA release follow"],
          "sap", tsize=11, ssize=9.5)
    s.o.append(f'<line x1="{xs[7] + w / 2}" y1="{by + bh}" x2="{xs[7] + w / 2}" y2="{y}" stroke="#3a4250" stroke-width="1.4"/>')
    s.save(OUT / "process.svg")


def architecture():
    s = bare(960, 430)
    # people and views
    s.box(40, 14, 880, 46, "Planners, line supervisors, shop floor, QA",
          ["schedule · line board with hold-time clocks · dispatch lists per area and shift · alerts · KPIs"], "plain",
          tsize=12, ssize=10)
    s.arrow([(480, 60), (480, 84)], both=True)
    # the system
    s.o.append('<rect x="40" y="86" width="880" height="234" rx="12" fill="#f7f8fa" stroke="#8a93a0" stroke-width="1.6"/>')
    s.text(56, 106, "KairOS", 12.5, weight="bold", fill="#3a4250")
    s.box(60, 116, 840, 38, "Access and records", ["sign-in and roles · audit trail of every change · electronic signature on publishing"],
          "plain", tsize=11.5, ssize=10)
    flow = [("Plan state", ["orders, confirmations,", "frozen zone, incidents"], "tool"),
            ("Decision core", ["CP-SAT model,", "fallback stages"], "core"),
            ("Rule check", ["independent,", "every plan"], "core"),
            ("Review, publish", ["planner pins,", "approves and signs"], "tool"),
            ("Outbox", ["changed orders", "only"], "tool")]
    bw, bg, bx, by = 150, 22.5, 60, 172
    for i, (t, sub, k) in enumerate(flow):
        s.box(bx + i * (bw + bg), by, bw, 62, t, sub, k, tsize=11.5, ssize=10)
        if i:
            s.arrow([(bx + i * (bw + bg) - bg, by + 31), (bx + i * (bw + bg) - 2, by + 31)])
    s.box(60, 252, 680, 50, "Data store", ["master data and equipment matrix · plans and published versions · "
                                            "users, sessions and append-only audit trail"], "store", tsize=11.5, ssize=10)
    # ERP
    s.box(40, 352, 300, 64, "SAP list files", ["process orders, confirmations, stock,", "with preview before import"],
          "sap", tsize=12, ssize=10)
    s.box(360, 352, 330, 64, "SAP S/4HANA (OData)", ["reads process orders and master data, writes", "changed dates and lines; tested against a simulated service"],
          "sap", tsize=12, ssize=10)
    s.box(710, 352, 210, 64, "Not yet built", ["automatic import of", "confirmations and order status"], "plain",
          dashed=True, tsize=12, ssize=10)
    s.arrow([(190, 352), (190, 304)])  # imports land in the data store
    s.arrow([(525, 352), (525, 304)])
    s.arrow([(825, 236), (825, 336), (640, 336), (640, 350)])  # changed orders go back
    s.save(OUT / "architecture.svg")


if __name__ == "__main__":
    process()
    architecture()
    print("written to", OUT)

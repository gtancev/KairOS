"""Draws docs/live-state-machine.svg and docs/architecture.svg (A4 portrait, 794 x 1123 px)."""
from pathlib import Path
from xml.sax.saxutils import escape

W, H = 794, 1123
KIND = {  # fill, stroke
    "tool": ("#e8f0fb", "#2f6fb5"), "sap": ("#fdf1dc", "#b8730f"), "exc": ("#fbe6e4", "#b8423a"),
    "plain": ("#ffffff", "#5b6472"), "core": ("#eef6ee", "#3d8a4a"), "store": ("#f1edf8", "#6a4fa3"),
    "frame": ("#f7f8fa", "#8a93a0"),
}


class Svg:
    def __init__(self, title, subtitle):
        self.o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="210mm" height="297mm" '
                  'font-family="Helvetica, Arial, sans-serif">',
                  '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                  'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#3a4250"/></marker></defs>',
                  f'<rect width="{W}" height="{H}" fill="#ffffff"/>']
        self.text(40, 52, title, 22, weight="bold")
        self.text(40, 74, subtitle, 11.5, fill="#5b6472")
        self.o.append(f'<line x1="40" y1="86" x2="{W-40}" y2="86" stroke="#c9ced6"/>')

    def text(self, x, y, s, size=11, anchor="start", weight="normal", fill="#1d2430", rotate=None, italic=False):
        tr = f' transform="rotate({rotate} {x} {y})"' if rotate is not None else ""
        st = ' font-style="italic"' if italic else ""
        self.o.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}" '
                      f'fill="{fill}"{st}{tr}>{escape(s)}</text>')

    def box(self, x, y, w, h, title, sub=(), kind="tool", dashed=False, tsize=12.5, ssize=10, align="middle", rx=9):
        f, s = KIND[kind]
        d = ' stroke-dasharray="6 4"' if dashed else ""
        self.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{"#ffffff" if dashed else f}" '
                      f'stroke="{s}" stroke-width="1.6"{d}/>')
        cx = x + w / 2 if align == "middle" else x + 10
        n = len(sub)
        top = y + h / 2 - (tsize + n * (ssize + 3)) / 2 + tsize - 2
        self.text(cx, top, title, tsize, align if align == "middle" else "start", "bold")
        for i, line in enumerate(sub):
            self.text(cx, top + (i + 1) * (ssize + 3) + 1, line, ssize, align if align == "middle" else "start",
                      fill="#3a4250")

    def label(self, x, y, s, anchor="middle", size=10, fill="#3a4250"):
        self.text(x, y, s, size, anchor, fill=fill, italic=True)

    def arrow(self, pts, dashed=False, both=False, color="#3a4250"):
        d = "M" + " L".join(f"{a},{b}" for a, b in pts)
        da = ' stroke-dasharray="5 4"' if dashed else ""
        ms = ' marker-start="url(#a)"' if both else ""
        self.o.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.4"{da}{ms} marker-end="url(#a)"/>')

    def curve(self, d, dashed=False):
        da = ' stroke-dasharray="5 4"' if dashed else ""
        self.o.append(f'<path d="{d}" fill="none" stroke="#3a4250" stroke-width="1.4"{da} marker-end="url(#a)"/>')

    def section(self, y, s):
        self.text(40, y, s, 14, weight="bold", fill="#2f3a4a")

    def legend(self, y, items):
        x = 40
        for kind, s, dashed in items:
            if kind == "arrow":
                self.arrow([(x, y - 4), (x + 34, y - 4)], dashed=dashed)
                x += 42
            else:
                f, st = KIND[kind]
                da = ' stroke-dasharray="5 3"' if dashed else ""
                self.o.append(f'<rect x="{x}" y="{y-13}" width="26" height="16" rx="4" fill="{"#fff" if dashed else f}" '
                              f'stroke="{st}" stroke-width="1.4"{da}/>')
                x += 34
            self.text(x, y, s, 10.5)
            x += 5.6 * len(s) + 22

    def footer(self, s):
        self.text(40, H - 30, s, 9.5, fill="#7a8290")

    def save(self, path):
        Path(path).write_text("\n".join(self.o + ["</svg>"]))


# ------------------------------------------------------------------ page 1: state machine
def state_machine(path):
    g = Svg("Pharma manufacturing scheduling — live operation",
            "State machines of the planning cycle and of a process order, with S/4HANA connected")
    X, Wb = (40, 302, 564), 190
    # 1 planning cycle
    g.section(116, "1  Planning cycle")
    R = (150, 270, 390)
    hb = 60
    g.box(X[0], R[0], Wb, hb, "Data in sync", ["S/4: stock, lots, BOM,", "versions, demand"], "sap")
    g.box(X[1], R[0], Wb, hb, "Tactical plan", ["24 months, batches per month", "(MILP)"])
    g.box(X[2], R[0], Wb, hb, "Draft schedule", ["month, to the minute", "(CP-SAT), planner edits"])
    g.box(X[2], R[1], Wb, hb, "Published", ["e-signed, frozen zone 72 h"])
    g.box(X[2], R[2], Wb, hb, "Orders in SAP", ["outbox: CREATE / CHANGE /", "CANCEL"], "sap")
    g.box(X[1], R[2], Wb, hb, "Executing", ["shop floor; now line moves,", "past steps are fixed"], "sap")
    g.box(X[0], R[2], Wb, hb, "Month closed", ["roll forward: stock, lots,", "next month added"])
    g.box(X[1], R[1], Wb, hb, "Disrupted", ["incident, hold, deviation —", "can't operate until solved"], "exc")
    c = lambda i: X[i] + Wb / 2
    g.arrow([(230, 180), (300, 180)]); g.label(266, 172, "plan run")
    g.arrow([(492, 180), (562, 180)]); g.label(528, 172, "schedule")
    g.curve("M620,150 C620,116 700,116 702,148"); g.label(661, 112, "pin, move, hold, reject")
    g.arrow([(c(2), 210), (c(2), 268)]); g.label(667, 243, "e-sign", "start")
    g.arrow([(c(2), 330), (c(2), 388)]); g.label(667, 363, "send (API)", "start")
    g.arrow([(564, 420), (494, 420)]); g.label(528, 412, "release")
    g.arrow([(302, 420), (232, 420)]); g.label(266, 412, "month end")
    g.arrow([(c(0), 390), (c(0), 212)]); g.label(143, 296, "roll forward", "start"); g.label(143, 309, "+ new sync", "start")
    g.arrow([(c(1), 390), (c(1), 332)]); g.label(405, 365, "incident / hold", "start")
    g.arrow([(492, 290), (588, 212)]); g.label(486, 250, "re-optimise", "start")
    g.curve("M357,450 C357,490 437,490 439,452", dashed=True)
    g.label(397, 503, "daily sync from S/4: confirmations, stock, QA decisions (to build)")

    # 2 process order
    g.section(548, "2  Process order (batch)")
    g.text(302 + Wb / 2, 570, "in the tool", 10.5, "middle", "bold", "#2f6fb5")
    g.text(564 + Wb / 2, 570, "in S/4HANA (status)", 10.5, "middle", "bold", "#b8730f")
    g.text(40 + Wb / 2, 662, "exceptions", 10.5, "middle", "bold", "#b8423a")
    R = (580, 670, 760, 850, 940)
    hb = 56
    mid = [("Proposed", ["tactical batch count / month"]), ("Scheduled", ["draft, tool order number"]),
           ("Frozen", ["inside 72 h, kept on re-solve"]), ("Published", ["e-signed, queued in outbox"]),
           ("Created · CRTD", ["SAP order number assigned"])]
    for i, (t, s) in enumerate(mid):
        g.box(X[1], R[i], Wb, hb, t, s, "sap" if i == 4 else "tool")
    right = [("Closed · TECO", ["drops out of the plan"]), ("QA released", ["usage decision on the batch"]),
             ("Confirmed · CNF", ["actual times and yield"]), ("Partly confirmed · PCNF", ["done steps fixed in plan"]),
             ("Released · REL", ["staging, shop floor"])]
    for i, (t, s) in enumerate(right):
        g.box(X[2], R[i], Wb, hb, t, s, "sap")
    g.box(X[0], R[1], Wb, hb, "On hold", ["planner hold or missing", "released material"], "exc")
    g.box(X[0], R[2], Wb, hb, "Affected", ["incident on line or unit"], "exc")
    g.box(X[0], R[3], Wb, hb, "Cancelled", ["rejected; CANCEL to SAP"], "exc")
    labs = ["operational solve", "within 72 h of now", "e-sign", "CREATE → SAP no."]
    for i, s in enumerate(labs):
        g.arrow([(c(1), R[i] + hb), (c(1), R[i + 1] - 2)]); g.label(405, (R[i] + hb + R[i + 1]) / 2 + 4, s, "start")
    g.arrow([(492, R[4] + 28), (562, R[4] + 28)]); g.label(528, R[4] + 21, "release")
    labs = ["TECO", "usage decision", "final confirm.", "1st confirm."]
    for i in range(4, 0, -1):
        g.arrow([(c(2), R[i]), (c(2), R[i - 1] + hb + 2)], dashed=True)
        g.label(667, (R[i - 1] + hb + R[i]) / 2 + 4, labs[i - 1], "start")
    g.arrow([(302, R[1] + 28), (232, R[1] + 28)], both=True); g.label(266, R[1] + 20, "hold / lifted")
    g.arrow([(302, R[2] + 28), (232, R[2] + 28)]); g.label(266, R[2] + 20, "incident")
    g.arrow([(c(0), R[2]), (c(0), R[1] + hb + 2)]); g.label(143, R[2] - 10, "until solved", "start")
    g.arrow([(302, R[3] + 28), (232, R[3] + 28)]); g.label(266, R[3] + 20, "reject")
    g.arrow([(40, R[3] + 28), (24, R[3] + 28), (24, R[0] + 28), (300, R[0] + 28)])
    g.label(34, R[0] + 20, "replacement order (new number)", "start")
    g.text(40, 1022, "Changes after publishing go back to Scheduled and leave as CHANGE; rejecting is possible in any "
           "state before REL.", 10, fill="#3a4250")
    g.legend(1052, [("tool", "tool state", False), ("sap", "S/4HANA / shop floor", False),
                    ("exc", "exception", False), ("arrow", "works today", False),
                    ("arrow", "needs SAP feedback (to build)", True)])
    g.footer("pharma-manufacturing-scheduling · docs/live-state-machine.svg · generated by docs/make_diagrams.py")
    g.save(path)


# ------------------------------------------------------------------ page 2: architecture
def architecture(path):
    g = Svg("Pharma manufacturing scheduling — architecture",
            "One Docker container today; dashed parts are needed for live operation")
    g.box(40, 104, 714, 52, "Browser — planners, data stewards, QA, administrators, viewers",
          ["Gantt, capacity heatmap, master data, SAP interface, users and audit trail"], "plain")
    g.arrow([(397, 156), (397, 184)]); g.label(405, 175, "HTTPS", "start")
    g.box(40, 186, 714, 44, "Reverse proxy · TLS · single sign-on (company identity provider)", [], "plain", dashed=True)
    g.arrow([(397, 230), (397, 266)]); g.label(405, 252, "REST /api, session cookie", "start")
    # container
    g.o.append('<rect x="40" y="268" width="714" height="562" rx="12" fill="#f7f8fa" stroke="#8a93a0" stroke-width="1.6"/>')
    g.text(54, 288, "Docker container · pharmasched (docker compose, port 8000)", 11.5, weight="bold", fill="#3a4250")
    g.box(60, 300, 674, 50, "Frontend — React + TypeScript (built with Vite, served by the API)",
          ["plan · schedule · master data · SAP interface · admin; vis-timeline Gantt with right-click actions"], "plain")
    g.arrow([(397, 350), (397, 370)])
    g.box(60, 372, 674, 62, "API — FastAPI",
          ["security middleware: login, roles (viewer / planner / data steward / admin), audit of every change,",
           "e-signature on publish; scenarios, orders, incidents, publish, import, outbox"], "plain")
    g.arrow([(397, 434), (397, 456)])
    svc = [("Files & outbox", ["CSV / Excel, SAP", "headings, preview", "diff, import log"], False),
           ("Solver jobs", ["background runs,", "progress, results"], False),
           ("Rolling plan", ["now, frozen zone,", "incidents, carry-", "over, roll forward"], False),
           ("Sync scheduler", ["daily pull of status,", "confirmations,", "stock (to build)"], True),
           ("S/4 connector", ["OData V2 client,", "CSRF, paging, value", "maps (s4_config)"], False)]
    for i, (t, s, dsh) in enumerate(svc):
        g.box(60 + i * 137.5, 458, 124, 92, t, s, "tool", dashed=dsh, tsize=11.5, ssize=9.5)
    g.arrow([(397, 550), (397, 572)])
    g.o.append('<rect x="60" y="574" width="674" height="112" rx="10" fill="#eef6ee" stroke="#3d8a4a" stroke-width="1.4"/>')
    g.text(72, 592, "Core library · pharmasched (Python, OR-Tools)", 11.5, weight="bold", fill="#2e6b39")
    core = [("Tactical", ["24-month lot sizing", "MILP (SCIP)"]), ("Operational", ["minute schedule", "CP-SAT"]),
            ("Materials", ["FIFO lot reservation,", "release check"]), ("Validation", ["independent checks", "of every plan"]),
            ("SAP mapping", ["fields, headings,", "number formats"])]
    for i, (t, s) in enumerate(core):
        g.box(72 + i * 132, 602, 118, 72, t, s, "core", tsize=11.5, ssize=9.5)
    g.arrow([(397, 686), (397, 708)])
    g.o.append('<rect x="60" y="710" width="674" height="108" rx="10" fill="#f1edf8" stroke="#6a4fa3" stroke-width="1.4"/>')
    g.text(72, 728, "Docker volume · scheduling-data", 11.5, weight="bold", fill="#553d8a")
    st = [("Scenarios", ["master data (CSV), plans,", "orders, incidents (JSON)"]),
          ("SQLite", ["users, sessions, audit trail", "(append-only)"]),
          ("Interface state", ["outbox, import log,", "column profiles, sources"])]
    for i, (t, s) in enumerate(st):
        g.box(72 + i * 222, 738, 206, 68, t, s, "store", tsize=11.5, ssize=9.5)
    # external systems
    g.box(40, 874, 260, 116, "SAP list exports", ["MB52, C223, CS12/CS13, MD63,", "IW38 — CSV or Excel,",
                                                  "English or German headings"], "sap", tsize=12, ssize=9.5)
    g.o.append('<rect x="324" y="874" width="430" height="116" rx="9" fill="#fdf1dc" stroke="#b8730f" stroke-width="1.6"/>')
    g.text(338, 894, "SAP S/4HANA · OData V2 APIs", 12, weight="bold")
    for i, s in enumerate(["read: material stock (lots, stock type), production versions, BOM,",
                           "planned independent requirements",
                           "write: process orders with operations (CREATE / CHANGE / CANCEL)"]):
        g.text(338, 912 + i * 13, s, 9.5, fill="#3a4250")
    g.o.append('<rect x="338" y="952" width="402" height="28" rx="6" fill="#fff" stroke="#b8730f" stroke-dasharray="5 3"/>')
    g.text(346, 970, "to build: order status, confirmations, master recipe, maintenance orders", 9.5, fill="#3a4250")
    # links
    g.arrow([(60, 504), (24, 504), (24, 932), (38, 932)], both=True)
    g.label(18, 720, "upload / download files", "middle"); g.o[-1] = g.o[-1].replace("<text ", '<text transform="rotate(-90 18 720)" ')
    g.arrow([(734, 504), (772, 504), (772, 932), (756, 932)], both=True)
    g.label(780, 720, "HTTPS (Cloud Connector / API gateway)", "middle")
    g.o[-1] = g.o[-1].replace("<text ", '<text transform="rotate(90 780 720)" ')
    g.text(338, 1008, "Demo and tests: a built-in mock S/4 answers the same calls (S4_MOCK=1).", 9.5, fill="#5b6472",
           italic=True)
    g.legend(1052, [("tool", "service", False), ("core", "solver core", False), ("store", "storage", False),
                    ("sap", "SAP", False), ("plain", "to build", True)])
    g.footer("pharma-manufacturing-scheduling · docs/architecture.svg · generated by docs/make_diagrams.py")
    g.save(path)


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    state_machine(here / "live-state-machine.svg")
    architecture(here / "architecture.svg")
    print("written")

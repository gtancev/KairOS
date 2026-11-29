"""Draws the diagrams of the user guide: docs/images/guide-*.svg (python docs/make_guide_diagrams.py)."""
from pathlib import Path

import make_diagrams as md

OUT = Path(__file__).resolve().parent / "images"


def page(w, h, title, subtitle):
    md.W, md.H = w, h  # the helper class reads the page size from these
    s = md.Svg(title, subtitle)
    s.o[0] = s.o[0].replace('width="210mm" height="297mm"', f'width="{w}" height="{h}"')
    return s


def cycle():
    s = page(960, 480, "The planning cycle", "What happens every hour, every day: SAP in, schedule, review, publish, SAP out")
    s.box(40, 205, 170, 100, "SAP S/4HANA", ["process orders", "confirmations", "stock and lots"], "sap")
    s.box(300, 115, 190, 80, "Schedule", ["every hour (follow real time)", "or on Re-optimise"], "core")
    s.box(560, 115, 190, 80, "Planner reviews", ["alerts · dashboard", "schedule · order details"], "tool")
    s.box(770, 225, 150, 80, "Publish", ["electronic signature", "(password + comment)"], "tool")
    s.box(560, 355, 190, 80, "Outbox", ["changed dates and lines", "(CHANGE only)"], "store")
    s.box(300, 355, 190, 80, "Shop floor", ["dispatch list per shift", "line board, hold clocks"], "plain")
    s.arrow([(210, 240), (255, 240), (255, 155), (298, 155)])
    s.label(258, 232, "data in", "start")
    s.arrow([(490, 155), (558, 155)])
    s.arrow([(750, 155), (845, 155), (845, 223)])
    s.arrow([(845, 305), (845, 395), (752, 395)])
    s.arrow([(560, 435), (560, 455), (125, 455), (125, 307)])
    s.label(340, 449, "send to SAP (or enter it there)")
    s.arrow([(770, 280), (395, 280), (395, 353)])
    s.label(590, 274, "published schedule: the version the shop floor works with")
    s.arrow([(300, 395), (170, 395), (170, 307)])
    s.label(235, 389, "confirms in SAP")
    s.arrow([(655, 115), (655, 100), (395, 100), (395, 113)], dashed=True)
    s.label(525, 95, "pins, holds, incidents, rejections → reschedule")
    s.save(OUT / "guide-cycle.svg")


def timeline():
    s = page(960, 360, "Time zones of the schedule", "From the planning time (\"now\"): what is fixed, what is protected, what may move")
    y0, y1, ax = 130, 185, 205
    x_hist, x_now, x_frz, x_win, x_end = 40, 220, 400, 760, 920
    bands = [(x_hist, x_now, "History", "frame"), (x_now, x_frz, "Frozen zone", "exc"),
             (x_frz, x_win, "Rest of the window: optimised", "core"), (x_win, x_end, "After the window", "plain")]
    for a, b, t, k in bands:
        s.box(a, y0, b - a, y1 - y0, t, (), k, dashed=(k == "plain"), tsize=12, rx=4)
    s.o.append(f'<line x1="{x_hist}" y1="{ax}" x2="{x_end}" y2="{ax}" stroke="#3a4250" stroke-width="1.4"/>')
    for x, t in [(x_hist, "up to 1 year back"), (x_now, "now"), (x_frz, "+14 days"), (x_win, "+42 days")]:
        s.o.append(f'<line x1="{x}" y1="{ax-6}" x2="{x}" y2="{ax+6}" stroke="#3a4250" stroke-width="1.4"/>')
        s.text(x, ax + 20, t, 10.5, "middle" if x > x_hist else "start", "bold" if t == "now" else "normal")
    s.o.append(f'<line x1="{x_now}" y1="{y0-14}" x2="{x_now}" y2="{ax}" stroke="#b8423a" stroke-width="2"/>')
    notes = [
        (x_hist, x_now, ["Steps that started: fixed.", "Confirmed steps show the", "SAP times; produced batches", "stay visible for a year."]),
        (x_now, x_frz, ["Published fills keep line", "and start time. Moves only", "for incidents, holds,", "unfreeze or shop delays."]),
        (x_frz, x_win, ["Re-optimised on every run for due dates, then utilisation.",
                        "Moving a published order has a cost, so only",
                        "what helps moves. Late orders may end up to",
                        "28 days after the window."]),
        (x_win, x_end, ["Firmed planned orders", "shown as a look-ahead,", "not scheduled."]),
    ]
    for a, b, lines in notes:
        for i, t in enumerate(lines):
            s.text(a + 8, 255 + i * 15, t, 10.5, fill="#3a4250")
    s.footer("Defaults: frozen zone 14 days (frozen_h), window 42 days (horizon_days), history 365 days (history_days); "
             "set under Master data → Rules.")
    s.save(OUT / "guide-timeline.svg")


def process():
    s = page(960, 420, "The process and its hold times", "Every process order runs through these steps; the scheduler never plans beyond a hold time")
    steps = [("Thaw", ["drug substance", "36–60 h"], "tool", False), ("Dispensing", ["booth, 3 h"], "tool", False),
             ("Compounding", ["vessel, 3 h"], "tool", False), ("Filling", ["filling line"], "core", False),
             ("Freeze-drying", ["lyo vials only", "62–130 h"], "tool", True), ("Visual", ["inspection"], "tool", False),
             ("Assembly", ["syringes only"], "tool", True), ("Packaging", ["all formats"], "tool", False)]
    w, gap, x0, y = 96, 16, 40, 175
    xs = [x0 + i * (w + gap) for i in range(len(steps))]
    for x, (t, sub, k, dashed) in zip(xs, steps):
        s.box(x, y, w, 64, t, sub, k, dashed=dashed, tsize=11.5, ssize=9.5)
    for i in range(len(xs) - 1):
        s.arrow([(xs[i] + w, y + 32), (xs[i + 1] - 2, y + 32)])

    def bracket(xa, xb, yb, text):
        s.o.append(f'<path d="M{xa},{y-4} L{xa},{yb} L{xb},{yb} L{xb},{y-4}" fill="none" stroke="#b8423a" '
                   f'stroke-width="1.4" stroke-dasharray="4 3"/>')
        s.text((xa + xb) / 2, yb - 6, text, 10.5, "middle", "bold", "#b8423a")
    bracket(xs[0] + w - 10, xs[1] + 12, 150, "≤ 24 h (plan 21)")
    bracket(xs[1] + w - 10, xs[2] + 12, 150, "≤ 12 h (plan 11)")
    bracket(xs[2] + w - 10, xs[3] + w - 12, 118, "bulk hold ≤ 36 h to end of fill (plan 31)")
    bracket(xs[3] + w - 10, xs[4] + 12, 150, "≤ 2 h")
    yb = y + 64
    s.o.append(f'<line x1="{xs[7] + w / 2}" y1="{yb}" x2="{xs[7] + w / 2}" y2="{yb + 34}" stroke="#3a4250" stroke-width="1.4"/>')
    s.box(xs[5] - 20, yb + 34, 2 * w + gap + 140 - 20, 46, "Due date = packed by the end of the SAP basic finish date",
          ["QA release follows (estimate: packaging + QC/QA lead time)"], "sap", tsize=11, ssize=9.5)
    notes = ["On the filling line: cleaning and sterilisation after every batch, an extended cleaning after every",
             "5th batch, and a 6 h changeover when the container size changes (also on the inspection machine).",
             "The vessel stays occupied from compounding until the fill has ended and it is cleaned.",
             "Plans keep a safety margin of 15 % below each limit (whole hours). Limits are examples: set your",
             "validated values under Master data → Rules."]
    for i, t in enumerate(notes):
        s.text(40, 300 + i * 16, t, 10.5, fill="#3a4250")
    s.legend(402, [("core", "the step the frozen zone fixes", False), ("tool", "step only for some formats", True)])
    s.save(OUT / "guide-process.svg")


def lifecycle():
    s = page(960, 440, "The life of an order", "From the supply plan to the production history; the tool changes only dates and lines")
    row1 = [("Firmed planned order", ["from the supply plan", "(Kinaxis), in SAP"], "sap"),
            ("Process order", ["planner converts in SAP", "status CRTD / REL"], "sap"),
            ("Scheduled", ["the tool sets times,", "line and equipment"], "core"),
            ("Published", ["signed; changed dates", "go to SAP"], "tool")]
    row2 = [("Production history", ["visible for one year", "with the SAP times"], "frame"),
            ("Completed", ["CNF / TECO in SAP", "leaves the schedule"], "sap"),
            ("In process", ["PCNF: confirmations", "with actual times"], "tool"),
            ("Frozen", ["fill within 14 days:", "line and start kept"], "exc")]
    w, h, gap = 180, 70, 46
    xs = [40 + i * (w + gap) for i in range(4)]
    for x, (t, sub, k) in zip(xs, row1):
        s.box(x, 112, w, h, t, sub, k, dashed=(t.startswith("Firmed")))
    for x, (t, sub, k) in zip(xs, row2):
        s.box(x, 312, w, h, t, sub, k)
    for i in range(3):
        s.arrow([(xs[i] + w, 147), (xs[i + 1] - 2, 147)])
        s.arrow([(xs[i + 1], 347), (xs[i] + w + 2, 347)])
    s.label(xs[2] + w / 2, 198, "re-optimised every hour")
    s.arrow([(xs[3] + w / 2, 182), (xs[3] + w / 2, 310)])
    s.label(xs[3] + w / 2 - 8, 250, "as now approaches", "end")
    s.text(40, 238, "Can happen to any", 10.5, fill="#3a4250")
    s.text(40, 253, "open order:", 10.5, fill="#3a4250")
    s.box(xs[1], 215, w, 58, "Hold / incident", ["the order waits; it may", "leave the frozen zone"], "exc", dashed=True, tsize=11, ssize=9.5)
    s.box(xs[2], 215, w, 58, "Rejected", ["leaves the schedule;", "cancel or replace in SAP"], "exc", dashed=True, tsize=11, ssize=9.5)
    s.legend(410, [("sap", "status kept in SAP", False), ("core", "done by the tool", False),
                   ("exc", "exception, handled by a planner", True)])
    s.save(OUT / "guide-lifecycle.svg")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    cycle()
    timeline()
    process()
    lifecycle()
    print("written to", OUT)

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
        (x_now, x_frz, ["Published fills keep line", "and start; they move only for", "incidents, holds, unfreeze or", "delays (to another line if need be)."]),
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
    s = page(960, 440, "The process and its hold times", "Every process order runs through these steps; the scheduler never plans beyond a hold time")
    steps = [("Thaw", ["drug substance", "36–60 h"], "tool", False, 1), ("Dispensing", ["booth, 3 h"], "tool", False, 1),
             ("Compounding", ["mixing in the compounding vessel,", "then filtration into a storage vessel"], "tool", False, 2),
             ("Filling", ["filling line"], "core", False, 1),
             ("Freeze-drying", ["lyo vials only", "62–130 h"], "tool", True, 1), ("Visual", ["inspection"], "tool", False, 1),
             ("Assembly", ["syringes only"], "tool", True, 1), ("Packaging", ["all formats"], "tool", False, 1)]
    w, gap, x0, y = 88, 12, 40, 185
    xs, ws, x = [], [], x0
    for st in steps:
        xs.append(x); ws.append(st[4] * w + (st[4] - 1) * gap); x += ws[-1] + gap
    for x, wd, (t, sub, k, dashed, _n) in zip(xs, ws, steps):
        s.box(x, y, wd, 64, t, sub, k, dashed=dashed, tsize=11, ssize=9.5)
    for i in range(len(xs) - 1):
        s.arrow([(xs[i] + ws[i], y + 32), (xs[i + 1] - 2, y + 32)])
    xc = xs[2] + ws[2] / 2  # mixing | filtration: both phases of the one compounding operation (SAP 0030)
    s.text(xs[2] + ws[2] / 4, y + 78, "mixing, 3 h", 9.5, "middle", fill="#3a4250")
    s.text(xs[2] + 3 * ws[2] / 4, y + 78, "filtration, 3 h", 9.5, "middle", fill="#3a4250")

    def bracket(xa, xb, yb, text):
        s.o.append(f'<path d="M{xa},{y-4} L{xa},{yb} L{xb},{yb} L{xb},{y-4}" fill="none" stroke="#b8423a" '
                   f'stroke-width="1.4" stroke-dasharray="4 3"/>')
        s.text((xa + xb) / 2, yb - 6, text, 10.5, "middle", "bold", "#b8423a")
    bracket(xs[0] + w - 10, xs[1] + 12, 160, "≤ 24 h (plan 20)")
    bracket(xs[1] + w - 10, xs[2] + 12, 136, "≤ 12 h (plan 10)")
    bracket(xc - 30, xc + 30, 160, "bioburden ≤ 12 h (plan 10)")
    bracket(xs[2] + ws[2] - 10, xs[3] + w - 12, 112, "sterile bulk ≤ 24 h to end of fill (plan 20)")
    bracket(xs[3] + w - 10, xs[4] + 12, 160, "≤ 2 h (plan 1)")
    yb = y + 64
    s.o.append(f'<line x1="{xs[7] + w / 2}" y1="{yb}" x2="{xs[7] + w / 2}" y2="{yb + 34}" stroke="#3a4250" stroke-width="1.4"/>')
    s.box(xs[4] + 20, yb + 34, xs[7] + w - xs[4] - 20, 46, "Due date = packed by the end of the SAP basic finish date",
          ["QA release follows (estimate: packaging + QC/QA lead time)"], "sap", tsize=11, ssize=9.5)
    notes = ["On the filling line: cleaning and sterilisation after every batch, an extended cleaning after every",
             "5th batch, and a 6 h changeover when the container size changes (also on the inspection machine).",
             "Filtration is the last phase of compounding (one SAP operation). Compounding vessel: free once it is cleaned;",
             "storage vessel: from filtration until the fill has ended and it is cleaned. Vessels: SAP order, else matrix.",
             "Plans keep a safety margin of 15 % below each limit (whole hours, rounded up). Limits are examples: set your",
             "validated values under Master data → Rules."]
    for i, t in enumerate(notes):
        s.text(40, 316 + i * 16, t, 10.5, fill="#3a4250")
    s.legend(424, [("core", "the step the frozen zone fixes", False), ("tool", "step only for some formats", True)])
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


def line_slots():
    s = page(960, 420, "Filling line: positional model", "Each line is a sequence of slots; the batch assigned to slot k fills at the slot start σ(l,k)")
    y, h, x0, px = 150, 46, 40, 9.2  # px per hour
    below = []

    def seg(x, hours, label, fill, stroke, dashed=False):
        w = hours * px
        d = ' stroke-dasharray="5 3"' if dashed else ""
        s.o.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{h}" fill="{fill}" stroke="{stroke}" stroke-width="1.3"{d}/>')
        if len(label) * 6.3 + 10 < w:
            s.text(x + w / 2, y + h / 2 + 4, label, 10.5, "middle", "bold")
        else:
            below.append((x + w / 2, label))
        return x + w
    x = x0
    x = seg(x, 16, "fill b1", "#e8f0fb", "#2f6fb5")
    x = seg(x, 6, "clean", "#e6e8ec", "#8a93a0")
    idle_a = x
    x += 4 * px
    k_start = x
    x = seg(x, 6, "changeover γ", "#f6e7c7", "#b8730f")
    sig = x
    x = seg(x, 18, "fill b2 (other container)", "#e8f0fb", "#2f6fb5")
    x = seg(x, 6, "clean c(l)", "#e6e8ec", "#8a93a0")
    x = seg(x, 24, "extended cleaning e(l)", "#d9dbe0", "#5b6472")
    k_end = x
    x += 3 * px
    x = seg(x, 12, "maintenance / history", "#fbe6e4", "#b8423a", dashed=True)
    for cx, label in below:
        s.text(cx, y + h + 16, label, 10, "middle", fill="#3a4250")

    def bracket(xa, xb, yy, label, up=True):
        d = -8 if up else 8
        s.o.append(f'<path d="M{xa:.1f},{yy - d} L{xa:.1f},{yy} L{xb:.1f},{yy} L{xb:.1f},{yy - d}" fill="none" stroke="#3a4250" stroke-width="1.2"/>')
        s.text((xa + xb) / 2, yy - 6 if up else yy + 15, label, 10.5, "middle", "bold")
    bracket(x0, idle_a, y - 14, "slot k−1")
    bracket(k_start, k_end, y - 14, "slot k: occupied interval")
    bracket(idle_a, k_start, y + h + 32, "idle allowed", up=False)
    s.o.append(f'<line x1="{sig:.1f}" y1="{y - 4}" x2="{sig:.1f}" y2="{y + h + 52}" stroke="#2f6fb5" stroke-width="1.6"/>')
    s.text(sig, y + h + 66, "σ(l,k) = fill start of b2", 10.5, "middle", "bold", "#2f6fb5")
    notes = ["Occupied interval of slot k:  [ σ(l,k) − γ·ch(l,k),  σ(l,k) + D(l,k) + c(l) + e(l)·[(k + o(l)) mod n = 0] ).",
             "D(l,k): fill time of the assigned batch on line l.  ch(l,k) = 1 if its container differs from slot k−1 (or from the line's last one).",
             "Slots are used in order; occupied intervals, downtime and filling history never overlap.",
             "o(l): fills since the last extended cleaning (from history), so the campaign count carries over between runs."]
    for i, t in enumerate(notes):
        s.text(40, 320 + i * 18, t, 10.5, fill="#3a4250")
    s.save(OUT / "model-line-slots.svg")

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    cycle()
    timeline()
    process()
    lifecycle()
    line_slots()
    print("written to", OUT)

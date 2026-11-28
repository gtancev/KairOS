import { useEffect, useRef, useState } from "react";
import { DataSet, Timeline } from "vis-timeline/standalone";
import { Batch, OperationalResult, ProcessOrder } from "../api";
import { fmtTime, productColor, toLocalIso } from "../util";

// bars carry the process order number (when it fits at the current zoom); colour = product
const UNLABELLED = new Set(["vessel hold", "dryer turnaround"]);
const CHAR_PX = 6.1;
const textOn = (hex: string) => {
  const n = parseInt(hex.slice(1, 7), 16);
  const lum = 0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255);
  return lum > 165 ? "#1d1d1f" : "#ffffff";
};
const BOM_STEP: Record<string, string> = {
  THAW: "thaw", DISPENSING: "dispensing", FILLING: "filling", ASSEMBLY: "assembly", PACKAGING: "packaging",
};
const LINE_TYPE: Record<string, string> = { VIAL: "VIAL", LYO: "VIAL", PFS: "SYRINGE" };
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

interface Props {
  res: OperationalResult;
  orders: Record<string, ProcessOrder>;
  selected: string | null;
  onSelect: (orderNo: string | null) => void;
  onContextMenu: (b: Batch, x: number, y: number) => void;
  onDrop: (b: Batch, lineId: string, startIso: string) => void;
}

const isConstrained = (o?: ProcessOrder) => !!o && !!(o.pin_line || o.pin_fill_start || o.not_before);

export function Gantt({ res, orders, selected, onSelect, onContextMenu, onDrop }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const tl = useRef<Timeline | null>(null);
  const itemsRef = useRef<DataSet<Record<string, unknown>> | null>(null);
  const labelsRef = useRef<Map<string, { order: string; ms: number; fill: boolean; cls: string; frozen: boolean }>>(new Map());
  const ordersRef = useRef(orders);
  ordersRef.current = orders;
  const [view, setView] = useState<"month" | "2w" | "1w">("month");
  const cb = useRef({ onSelect, onContextMenu, onDrop });
  cb.current = { onSelect, onContextMenu, onDrop };

  /** Order numbers on bars wide enough at the current zoom; pinned / constrained outlines on fills. */
  const relabel = () => {
    const t = tl.current as unknown as { getWindow: () => { start: Date; end: Date }; body: { domProps: { center: { width: number } } } } | null;
    const ds = itemsRef.current;
    if (!t || !ds) return;
    const w = t.getWindow();
    const pxPerMs = t.body.domProps.center.width / (w.end.getTime() - w.start.getTime());
    const updates: Record<string, unknown>[] = [];
    labelsRef.current.forEach((it, id) => {
      const o = ordersRef.current[it.order];
      const pin = it.fill && it.frozen ? "🔒" : it.fill && o?.pin_fill_start ? "📌" : "";
      const px = it.ms * pxPerMs - 6;
      const full = pin + it.order;
      const short = pin + it.order.slice(-4);
      const content = px >= full.length * CHAR_PX ? full : px >= short.length * CHAR_PX ? short : pin;
      const extra = it.fill && !it.frozen ? (o?.pin_fill_start ? " pinned" : isConstrained(o) ? " constrained" : "") : "";
      updates.push({ id, content, className: it.cls + extra });
    });
    ds.update(updates as never);
  };

  useEffect(() => {
    if (!ref.current) return;
    const products = Object.keys(res.products).sort();
    const byNo = Object.fromEntries(res.batches.map((b) => [b.order_no, b]));
    const lineType = Object.fromEntries(res.resources.filter((r) => r.line_type).map((r) => [r.id, r.line_type!]));
    const items: Record<string, unknown>[] = [];
    labelsRef.current = new Map();
    const nowMs = res.now ? new Date(res.now).getTime() : null;
    for (const b of res.batches) {
      const color = productColor(b.product_id, products);
      const fg = textOn(color);
      const waited = new Set(b.materials.filter((m) => m.binding).map((m) => BOM_STEP[m.step]));
      b.steps.forEach((s, i) => {
        const light = s.step === "vessel hold" || s.step === "dryer turnaround";
        const bg = s.step === "dryer turnaround" ? "#9a9aa0" : light ? `${color}55` : color;
        const fill = s.step === "filling";
        const done = nowMs !== null && new Date(s.start).getTime() < nowMs;
        const classes = [
          waited.has(s.step) ? "matbound" : "",
          fill ? "fill" : "",
          done ? "done" : "",
          fill && b.frozen ? "frozen" : "",
          b.affected ? "affected" : "",
          b.hold_until && (!res.now || b.hold_until > res.now) ? "onhold" : "",
        ].filter(Boolean).join(" ");
        const id = `${b.order_no}|${i}`;
        if (!UNLABELLED.has(s.step)) {
          labelsRef.current.set(id, {
            order: b.order_no, ms: new Date(s.end).getTime() - new Date(s.start).getTime(), fill, cls: classes, frozen: !!b.frozen,
          });
        }
        items.push({
          id,
          group: s.resource,
          start: s.start,
          end: s.end,
          content: "",
          className: classes,
          style: `background-color:${bg};border-color:${light ? "transparent" : color};color:${fg}`,
          editable: fill && !done ? { updateTime: true, updateGroup: true, remove: false } : false,
          title: esc(
            `Process order ${b.order_no} · ${b.material}\n${b.description} · ${b.container}\n${s.step} on ${s.resource}\n${fmtTime(s.start)} – ${fmtTime(s.end)}` +
              (waited.has(s.step) ? "\nwaited for material release" : "") +
              (done ? "\nstarted before now (executed)" : "") +
              (fill && b.frozen ? "\nfrozen (published, inside the frozen zone)" : "") +
              (b.affected ? "\naffected by an incident or hold: free to move" : "") +
              (b.hold_until ? `\non hold until ${fmtTime(b.hold_until)}` : "") +
              (fill ? "\n\nDrag to move · right-click for actions" : "\n\nRight-click for actions"),
          ),
        });
      });
    }
    res.line_events.forEach((e, i) => {
      if (e.kind === "fill") return;
      const color = { ext_clean: "#55555a", clean: "#b5b5b8", changeover: "#c08a1e" }[e.kind];
      const label = {
        ext_clean: "Extended cleaning (campaign end)",
        clean: "Cleaning + sterilisation",
        changeover: `Container changeover ${e.detail ?? ""}`,
      }[e.kind];
      items.push({
        id: `clean|${i}`,
        group: e.line_id,
        start: e.start,
        end: e.end,
        content: "",
        editable: false,
        style: `background-color:${color};border-color:transparent`,
        title: `${label}\n${fmtTime(e.start)} – ${fmtTime(e.end)}`,
      });
    });
    let k = 0;
    if (res.downtime_events) {
      const label: Record<string, string> = {
        MAINTENANCE: "Maintenance", MEDIA_FILL: "Media fill", SHUTDOWN: "", REQUALIFICATION: "Requalification",
        INCIDENT: "Incident", CARRY_OVER: "",
      };
      for (const [r, evs] of Object.entries(res.downtime_events)) {
        for (const d of evs) {
          items.push({
            id: `down|${k++}`,
            group: r,
            start: d.start,
            end: d.end,
            type: "background",
            className: `downtime ${d.kind.toLowerCase()}`,
            content: label[d.kind] ?? "",
            title: esc(`${d.reason}\n${fmtTime(d.start)} – ${fmtTime(d.end)}`),
          });
        }
      }
    } else {
      for (const [r, ws] of Object.entries(res.downtime)) {
        for (const [a, b] of ws) {
          items.push({ id: `down|${k++}`, group: r, start: a, end: b, type: "background", className: "downtime shutdown", title: "Downtime" });
        }
      }
    }
    let lastPool = "";
    const groups = res.resources.map((r, i) => {
      const first = r.pool !== lastPool;
      lastPool = r.pool;
      return { id: r.id, content: esc(r.label), order: i, className: first ? "pool-first" : "", title: r.title ?? r.label };
    });
    if (res.now && res.frozen_until) {
      items.push({ id: "frozenzone", start: res.now, end: res.frozen_until, type: "background", className: "frozenzone",
        title: `Frozen zone until ${fmtTime(res.frozen_until)}: published orders stay unless an incident or hold hits them` });
    }
    const end = new Date(Math.max(new Date(res.makespan).getTime(), new Date(res.month_end).getTime()) + 12 * 3600e3);
    const ds = new DataSet(items);
    itemsRef.current = ds;
    const hour = 3600e3;
    const timeline = new Timeline(ref.current, ds as never, new DataSet(groups), {
      stack: false,
      editable: { updateTime: true, updateGroup: true, add: false, remove: false, overrideItems: false },
      selectable: true,
      multiselect: true,
      itemsAlwaysDraggable: { item: true, range: true },
      orientation: { axis: "top" },
      start: res.window_start,
      end,
      min: res.window_start,
      max: new Date(end.getTime() + 20 * 86400e3),
      zoomMin: 6 * hour,
      zoomKey: "ctrlKey",
      margin: { item: { horizontal: 0, vertical: 2 } },
      groupHeightMode: "fixed",
      tooltip: { followMouse: true, overflowMethod: "cap", delay: 150 },
      tooltipOnItemUpdateTime: { template: (it: { start: Date }) => `fill start ${fmtTime(toLocalIso(it.start))}` },
      groupOrder: "order",
      snap: (date: Date) => new Date(Math.round(date.getTime() / hour) * hour),
      onMove: (item: { id: string; group: string; start: Date }, callback: (i: unknown) => void) => {
        const b = byNo[String(item.id).split("|")[0]];
        if (!b || lineType[item.group] !== LINE_TYPE[b.format]) {
          callback(null); // not a compatible filling line: snap back
          return;
        }
        callback(item);
        cb.current.onDrop(b, item.group, toLocalIso(item.start));
      },
    } as never);
    // setCustomTimeTitle exists at runtime but is missing from the bundled typings
    const t = timeline as unknown as { setCustomTimeTitle: (title: string, id: string) => void };
    timeline.addCustomTime(res.month_start, "month-start");
    t.setCustomTimeTitle(`Month start ${fmtTime(res.month_start)}`, "month-start");
    timeline.addCustomTime(res.month_end, "month-end");
    t.setCustomTimeTitle(`Month end ${fmtTime(res.month_end)}`, "month-end");
    if (res.now) {
      timeline.addCustomTime(res.now, "now-line");
      t.setCustomTimeTitle(`Now (planning time) ${fmtTime(res.now)}`, "now-line");
    }
    timeline.on("select", (p: { items: (string | number)[] }) => {
      const id = String(p.items[0] ?? "");
      cb.current.onSelect(id.includes("|") && !/^(clean|down)\|/.test(id) ? id.split("|")[0] : null);
    });
    timeline.on("contextmenu", (p: { item: string | null; event: MouseEvent }) => {
      const id = String(p.item ?? "");
      const b = id.includes("|") ? byNo[id.split("|")[0]] : undefined;
      if (!b) return;
      p.event.preventDefault();
      cb.current.onSelect(b.order_no);
      cb.current.onContextMenu(b, p.event.clientX, p.event.clientY);
    });
    tl.current = timeline;
    timeline.on("rangechanged", relabel);
    setTimeout(relabel, 0);
    return () => {
      timeline.destroy();
      tl.current = null;
      itemsRef.current = null;
    };
  }, [res]);

  // planner constraints changed: refresh pins and outlines
  useEffect(() => {
    relabel();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orders, res]);

  const zoom = (v: "month" | "2w" | "1w") => {
    setView(v);
    const t = tl.current;
    if (!t) return;
    if (v === "month") {
      const end = Math.max(new Date(res.makespan).getTime(), new Date(res.month_end).getTime()) + 12 * 3600e3;
      t.setWindow(res.window_start, new Date(end));
      return;
    }
    const days = v === "2w" ? 14 : 7;
    const cur = (t as unknown as { getWindow: () => { start: Date } }).getWindow().start;
    t.setWindow(cur, new Date(cur.getTime() + days * 86400e3));
  };

  useEffect(() => {
    const t = tl.current;
    if (!t) return;
    const b = res.batches.find((x) => x.order_no === selected);
    t.setSelection(b ? b.steps.map((_, i) => `${b.order_no}|${i}`) : []);
  }, [selected, res]);

  return (
    <>
      <div className="toolbar" style={{ marginBottom: 6 }}>
        <span className="note">View</span>
        {(
          [
            ["month", "Month"],
            ["2w", "2 weeks"],
            ["1w", "Week"],
          ] as const
        ).map(([k, label]) => (
          <button key={k} className={`chip ${view === k ? "active" : ""}`} onClick={() => zoom(k)}>
            {label}
          </button>
        ))}
        <span className="note">Bars show the process order number when it fits; zoom in to read all of them.</span>
      </div>
      <div className="gantt" ref={ref} />
    </>
  );
}

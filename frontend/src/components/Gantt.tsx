import { useEffect, useRef } from "react";
import { DataSet, Timeline } from "vis-timeline/standalone";
import { Batch, OperationalResult, ProcessOrder } from "../api";
import { fmtTime, productColor, toLocalIso } from "../util";

// only long steps get a text label; short bars stay clean and show details on hover
const LABELLED = new Set(["thaw", "lyophilisation"]);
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
  const cb = useRef({ onSelect, onContextMenu, onDrop });
  cb.current = { onSelect, onContextMenu, onDrop };

  useEffect(() => {
    if (!ref.current) return;
    const products = Object.keys(res.products).sort();
    const byNo = Object.fromEntries(res.batches.map((b) => [b.order_no, b]));
    const lineType = Object.fromEntries(res.resources.filter((r) => r.line_type).map((r) => [r.id, r.line_type!]));
    const items: Record<string, unknown>[] = [];
    for (const b of res.batches) {
      const color = productColor(b.product_id, products);
      const waited = new Set(b.materials.filter((m) => m.binding).map((m) => BOM_STEP[m.step]));
      b.steps.forEach((s, i) => {
        const light = s.step === "vessel hold" || s.step === "dryer turnaround";
        const bg = s.step === "dryer turnaround" ? "#9a9aa0" : light ? `${color}55` : color;
        const fill = s.step === "filling";
        const classes = [waited.has(s.step) ? "matbound" : "", fill ? "fill" : ""].filter(Boolean).join(" ");
        items.push({
          id: `${b.order_no}|${i}`,
          group: s.resource,
          start: s.start,
          end: s.end,
          content: LABELLED.has(s.step) ? esc(b.product_id) : "",
          className: classes,
          style: `background-color:${bg};border-color:${light ? "transparent" : color}`,
          editable: fill ? { updateTime: true, updateGroup: true, remove: false } : false,
          title: esc(
            `Process order ${b.order_no} · ${b.material}\n${b.description} · ${b.container}\n${s.step} on ${s.resource}\n${fmtTime(s.start)} – ${fmtTime(s.end)}` +
              (waited.has(s.step) ? "\nwaited for material release" : "") +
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
    for (const [r, ws] of Object.entries(res.downtime)) {
      for (const [a, b] of ws) {
        items.push({ id: `down|${k++}`, group: r, start: a, end: b, type: "background", className: "downtime", title: "Downtime" });
      }
    }
    let lastPool = "";
    const groups = res.resources.map((r, i) => {
      const first = r.pool !== lastPool;
      lastPool = r.pool;
      return { id: r.id, content: esc(r.label), order: i, className: first ? "pool-first" : "", title: r.title ?? r.label };
    });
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
    return () => {
      timeline.destroy();
      tl.current = null;
      itemsRef.current = null;
    };
  }, [res]);

  // pinned / constrained orders: outline their filling bar
  useEffect(() => {
    const ds = itemsRef.current;
    if (!ds) return;
    const updates: Record<string, unknown>[] = [];
    for (const b of res.batches) {
      const i = b.steps.findIndex((s) => s.step === "filling");
      if (i < 0) continue;
      const id = `${b.order_no}|${i}`;
      const cur = ds.get(id) as unknown as { className?: string } | null;
      if (!cur) continue;
      const base = (cur.className ?? "").replace(/\b(pinned|constrained)\b/g, "").trim();
      const o = orders[b.order_no];
      const extra = o?.pin_fill_start ? "pinned" : isConstrained(o) ? "constrained" : "";
      updates.push({ id, className: `${base} ${extra}`.trim(), content: o?.pin_fill_start ? "📌" : "" });
    }
    ds.update(updates as never);
  }, [orders, res]);

  useEffect(() => {
    const t = tl.current;
    if (!t) return;
    const b = res.batches.find((x) => x.order_no === selected);
    t.setSelection(b ? b.steps.map((_, i) => `${b.order_no}|${i}`) : []);
  }, [selected, res]);

  return <div className="gantt" ref={ref} />;
}

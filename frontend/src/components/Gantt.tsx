import { useEffect, useRef } from "react";
import { DataSet, Timeline } from "vis-timeline/standalone";
import { OperationalResult } from "../api";
import { fmtTime, productColor } from "../util";

// only long steps get a text label; short bars stay clean and show details on hover
const LABELLED = new Set(["thaw", "lyophilisation"]);
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

interface Props {
  res: OperationalResult;
  selected: string | null;
  onSelect: (batchId: string | null) => void;
}

export function Gantt({ res, selected, onSelect }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const tl = useRef<Timeline | null>(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  useEffect(() => {
    if (!ref.current) return;
    const products = Object.keys(res.products).sort();
    const items: Record<string, unknown>[] = [];
    for (const b of res.batches) {
      const color = productColor(b.product_id, products);
      b.steps.forEach((s, i) => {
        const light = s.step === "vessel hold" || s.step === "dryer turnaround";
        const bg = s.step === "dryer turnaround" ? "#9a9aa0" : light ? `${color}55` : color;
        items.push({
          id: `${b.batch_id}|${i}`,
          group: s.resource,
          start: s.start,
          end: s.end,
          content: LABELLED.has(s.step) ? esc(b.product_id) : "",
          style: `background-color:${bg};border-color:${light ? "transparent" : color}`,
          title: esc(
            `${b.batch_id} · ${b.material}\n${b.description}\n${s.step} on ${s.resource}\n${fmtTime(s.start)} – ${fmtTime(s.end)}`,
          ),
        });
      });
    }
    res.line_events.forEach((e, i) => {
      if (e.kind === "fill") return;
      const ext = e.kind === "ext_clean";
      items.push({
        id: `clean|${i}`,
        group: e.line_id,
        start: e.start,
        end: e.end,
        content: "",
        style: `background-color:${ext ? "#55555a" : "#b5b5b8"};border-color:transparent`,
        title: `${ext ? "Extended cleaning (campaign end)" : "Cleaning + sterilisation"}\n${fmtTime(e.start)} – ${fmtTime(e.end)}`,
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
    const timeline = new Timeline(ref.current, new DataSet(items as never[]), new DataSet(groups), {
      stack: false,
      editable: false,
      selectable: true,
      multiselect: true,
      orientation: { axis: "top" },
      start: res.window_start,
      end,
      min: res.window_start,
      max: new Date(end.getTime() + 20 * 86400e3),
      zoomMin: 6 * 3600e3,
      zoomKey: "ctrlKey",
      margin: { item: { horizontal: 0, vertical: 2 } },
      groupHeightMode: "fixed",
      tooltip: { followMouse: true, overflowMethod: "cap", delay: 100 },
      groupOrder: "order",
    });
    // setCustomTimeTitle exists at runtime but is missing from the bundled typings
    const t = timeline as unknown as { setCustomTimeTitle: (title: string, id: string) => void };
    timeline.addCustomTime(res.month_start, "month-start");
    t.setCustomTimeTitle(`Month start ${fmtTime(res.month_start)}`, "month-start");
    timeline.addCustomTime(res.month_end, "month-end");
    t.setCustomTimeTitle(`Month end ${fmtTime(res.month_end)}`, "month-end");
    timeline.on("select", (p: { items: (string | number)[] }) => {
      const id = String(p.items[0] ?? "");
      const batch = id.includes("|") && !/^(clean|down)\|/.test(id) ? id.split("|")[0] : null;
      onSelectRef.current(batch);
    });
    tl.current = timeline;
    return () => {
      timeline.destroy();
      tl.current = null;
    };
  }, [res]);

  useEffect(() => {
    const t = tl.current;
    if (!t) return;
    const b = res.batches.find((x) => x.batch_id === selected);
    t.setSelection(b ? b.steps.map((_, i) => `${b.batch_id}|${i}`) : []);
  }, [selected, res]);

  return <div className="gantt" ref={ref} />;
}

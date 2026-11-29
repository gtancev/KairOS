import { useEffect, useRef, useState } from "react";
import { DataSet, Timeline } from "vis-timeline/standalone";
import { Batch, HistoryOrder, OperationalResult, ProcessOrder } from "../api";
import { fmtTime, productColor, toLocalIso } from "../util";

// bars carry the process order number (when it fits at the current zoom); colour = product
const UNLABELLED = new Set(["vessel hold", "storage hold", "vessel cleaning", "dryer turnaround"]);
// Schedule tab: one row per process step (filling: one row per line); Equipment tab: thaw units and vessels
const STEP_ROWS: [string, string, string[]][] = [  // row id, label, steps drawn in it
  ["s-thaw", "Thawing", ["thaw"]], ["s-disp", "Dispensing", ["dispensing"]], ["s-comp", "Compounding", ["compounding"]],
  ["s-filt", "Filtration", ["filtration"]], ["LINES", "", ["filling"]], ["s-lyo", "Freeze-drying", ["lyophilisation", "dryer turnaround"]],
  ["s-insp", "Visual inspection", ["inspection"]], ["s-asm", "Assembly", ["assembly"]], ["s-pack", "Packaging", ["packaging"]],
];
const ROW_OF_STEP: Record<string, string> = Object.fromEntries(STEP_ROWS.flatMap(([id, , steps]) => steps.map((st) => [st, id])));
const ROW_AREA: Record<string, string> = {  // step rows -> areas of the row picker presets
  "s-thaw": "THAW", "s-disp": "DISP", "s-comp": "VESSEL", "s-filt": "RECV", "s-lyo": "LYO", "s-insp": "VI-VIAL",
  "s-asm": "ASSEMBLY", "s-pack": "PACK-VIAL",
};
const EQUIPMENT_POOLS = ["THAW", "VESSEL", "RECV"];
const POOL_OF_STEP_ROW: Record<string, string[]> = {  // downtime of these units is shown in the step row
  "s-disp": ["DISP"], "s-lyo": ["LYO"], "s-insp": ["VI-VIAL", "VI-SYRINGE"], "s-asm": ["ASSEMBLY"], "s-pack": ["PACK-VIAL", "PACK-SYRINGE"],
};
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
  history?: HistoryOrder[]; // produced batches (SAP confirmations), shown read-only before now
  orders: Record<string, ProcessOrder>;
  selected: string | null;
  onSelect: (orderNo: string | null) => void;
  onContextMenu: (b: Batch, x: number, y: number) => void;
  onDrop: (b: Batch, lineId: string, startIso: string) => void;
  layout?: "steps" | "equipment"; // Schedule tab: process steps and lines; Equipment tab: thaw units and vessels
  storageKey?: string; // remembers the rows a person hid, per chart
}

// areas for the row picker: which equipment a person wants to see
const AREAS: [string, string][] = [
  ["THAW", "Thawing"], ["DISP", "Dispensing"], ["VESSEL", "Compounding vessels"], ["RECV", "Storage vessels"], ["LINE", "Filling lines"],
  ["LYO", "Freeze dryers"], ["VI-VIAL", "Visual inspection vials"], ["VI-SYRINGE", "Visual inspection syringes"],
  ["ASSEMBLY", "Assembly"], ["PACK-VIAL", "Packaging vials"], ["PACK-SYRINGE", "Packaging syringes"],
  ["LOOK", "Look-ahead (planned orders)"],
];
const PRESETS: [string, string[]][] = [
  ["All", AREAS.map(([a]) => a)],
  ["Filling", ["VESSEL", "RECV", "LINE", "LYO"]],
  ["Upstream", ["THAW", "DISP", "VESSEL", "RECV"]],
  ["Downstream", ["LYO", "VI-VIAL", "VI-SYRINGE", "ASSEMBLY", "PACK-VIAL", "PACK-SYRINGE"]],
];
const readHidden = (key: string): Set<string> => {
  try {
    return new Set(JSON.parse(localStorage.getItem(key) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
};
const saveHidden = (key: string, h: Set<string>) => {
  try {
    localStorage.setItem(key, JSON.stringify([...h]));
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
};

const isConstrained = (o?: ProcessOrder) => !!o && !!(o.pin_line || o.pin_fill_start || o.not_before);

export function Gantt({ res, history = [], orders, selected, onSelect, onContextMenu, onDrop, layout = "steps", storageKey = "gantt.hidden" }: Props) {
  const poolOf = Object.fromEntries(res.resources.map((r) => [r.id, r.pool]));
  const lines = res.resources.filter((r) => r.pool === "LINE");
  const usedSteps = new Set(res.batches.flatMap((b) => b.steps.map((s) => s.step)));
  // rows of this chart: [id, label, area for the presets, title]
  const rowDefs: { id: string; label: string; area: string; title?: string }[] = layout === "equipment"
    ? res.resources.filter((r) => EQUIPMENT_POOLS.includes(r.pool)).map((r) => ({ id: r.id, label: r.label, area: r.pool, title: r.title }))
    : [
        ...STEP_ROWS.flatMap(([id, label, steps]) =>
          id === "LINES" ? lines.map((l) => ({ id: l.id, label: l.label, area: "LINE", title: l.title }))
            : steps.some((st) => usedSteps.has(st)) ? [{ id, label, area: ROW_AREA[id] }] : []),
        ...((res.lookahead ?? []).length ? ["VIAL", "LYO", "PFS"].map((f) => ({ id: `look-${f}`, label: `Look-ahead ${f}`, area: "LOOK" })) : []),
      ];
  const inChart = (area: string) => rowDefs.some((r) => r.area === area);
  /** Row (group) and lane (subgroup) of a bar, or null if it is not drawn on this chart. */
  const place = (step: string, resource: string): { group: string; subgroup?: string } | null => {
    if (layout === "equipment") return EQUIPMENT_POOLS.includes(poolOf[resource]) ? { group: resource } : null;
    const row = ROW_OF_STEP[step];
    if (!row) return null; // vessel holds and cleaning: Equipment tab
    return row === "LINES" ? { group: resource } : { group: row, subgroup: resource };
  };
  const ref = useRef<HTMLDivElement>(null);
  const tl = useRef<Timeline | null>(null);
  const itemsRef = useRef<DataSet<Record<string, unknown>> | null>(null);
  const labelsRef = useRef<Map<string, { order: string; ms: number; fill: boolean; cls: string; frozen: boolean }>>(new Map());
  const ordersRef = useRef(orders);
  ordersRef.current = orders;
  const [view, setView] = useState<"month" | "2w" | "1w">("month");
  const [hidden, setHidden] = useState<Set<string>>(() => readHidden(storageKey));
  const [picker, setPicker] = useState(false);
  const groupsRef = useRef<DataSet<Record<string, unknown>> | null>(null);
  const rows = rowDefs;
  const presets = PRESETS.map(([n, a]) => [n, a.filter(inChart)] as [string, string[]])
    .filter(([, a], i, all) => a.length > 0 && all.findIndex(([, b]) => b.join() === a.join()) === i);
  const changeHidden = (h: Set<string>) => {
    setHidden(h);
    saveHidden(storageKey, h);
  };
  const showAreas = (areas: string[]) => changeHidden(new Set(rows.filter((r) => !areas.includes(r.area)).map((r) => r.id)));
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
      if (!ds.get(id)) return; // bar not on this chart (row area filtered out)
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
      b.steps.forEach((s0, i) => {
        // confirmed operations are drawn with the times SAP reported
        const act = b.actual?.[s0.step];
        const s = act ? { ...s0, start: act.start, end: act.end ?? s0.end } : s0;
        const pl = place(s.step, s.resource);
        if (!pl) return;
        const cleaning = s.step === "vessel cleaning";
        const light = s.step === "vessel hold" || s.step === "storage hold" || s.step === "dryer turnaround";
        const bg = cleaning ? "#b5b5b8" : s.step === "dryer turnaround" ? "#9a9aa0" : light ? `${color}55` : color;
        const fill = s.step === "filling";
        const done = nowMs !== null && new Date(s.start).getTime() < nowMs;
        const classes = [
          waited.has(s.step) ? "matbound" : "",
          fill ? "fill" : "",
          done ? "done" : "",
          fill && b.frozen ? "frozen" : "",
          b.affected ? "affected" : "",
          b.hold_until && (!res.now || b.hold_until > res.now) ? "onhold" : "",
          b.late && i === b.steps.length - 1 ? "late" : "",
          act ? "actual" : "",
        ].filter(Boolean).join(" ");
        const id = `${b.order_no}|${i}`;
        if (!UNLABELLED.has(s.step)) {
          labelsRef.current.set(id, {
            order: b.order_no, ms: new Date(s.end).getTime() - new Date(s.start).getTime(), fill, cls: classes, frozen: !!b.frozen,
          });
        }
        items.push({
          id,
          ...pl,
          start: s.start,
          end: s.end,
          content: "",
          className: classes,
          style: `background-color:${bg};border-color:${light || cleaning ? "transparent" : color};color:${fg}`,
          editable: fill && !done ? { updateTime: true, updateGroup: true, remove: false } : false,
          title: esc(
            `Process order ${b.order_no} · ${b.material} · SAP ${b.status ?? ""}\n${b.description} · ${b.container}\n${s.step} on ${s.resource}\n${fmtTime(s.start)} – ${fmtTime(s.end)}` +
              (b.due ? `\ndue ${b.due}${b.late && b.tardiness_h ? ` · packed ${(b.tardiness_h / 24).toFixed(1)} days late` : ""}` : "") +
              (act ? `\nconfirmed in SAP: ${fmtTime(act.start)} – ${act.end ? fmtTime(act.end) : "running"}` : "") +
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
    // produced batches: what SAP reported, read-only
    for (const h of history) {
      const color = productColor(h.product_id, products);
      h.steps.forEach((st, i) => {
        if (!st.end) return;
        const pl = poolOf[st.resource] ? place(st.step, st.resource) : null;
        if (!pl) return;
        const id = `hist|${h.order_no}|${i}`;
        labelsRef.current.set(id, { order: h.order_no, ms: new Date(st.end).getTime() - new Date(st.start).getTime(),
          fill: false, cls: "history", frozen: false });
        items.push({
          id, ...pl, start: st.start, end: st.end, content: "", editable: false, className: "history",
          style: `background-color:${color};border-color:${color};color:${textOn(color)}`,
          title: esc(`Produced: process order ${h.order_no} · ${h.material}\n${h.description}\n${st.step} on ${st.resource} (${st.work_center})\n` +
            `${fmtTime(st.start)} – ${fmtTime(st.end)} (SAP confirmation)\npacked ${h.packed ? fmtTime(h.packed) : "–"} · due ${h.due}` +
            (h.late_days ? ` · ${h.late_days} days late` : " · on time")),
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
        const pool = poolOf[r];
        const stepRow = Object.entries(POOL_OF_STEP_ROW).find(([, pools]) => pools.includes(pool))?.[0];
        const at = layout === "equipment" ? (EQUIPMENT_POOLS.includes(pool) ? { group: r } : null)
          : pool === "LINE" ? { group: r } : stepRow ? { group: stepRow, subgroup: r } : null;
        if (!at) continue;
        for (const d of evs) {
          items.push({
            id: `down|${k++}`,
            ...at,
            start: d.start,
            end: d.end,
            type: "background",
            className: `downtime ${d.kind.toLowerCase()}`,
            content: label[d.kind] ?? "",
            title: esc(`${r}: ${d.reason}\n${fmtTime(d.start)} – ${fmtTime(d.end)}`),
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
    let lastArea = "";
    const groups = rowDefs.filter((r) => r.area !== "LOOK").map((r, i) => {
      const first = r.area !== lastArea;
      lastArea = r.area;
      return { id: r.id, content: esc(r.label), order: i, className: first ? "pool-first" : "", title: r.title ?? r.label };
    });
    // look-ahead: firmed planned orders after the window, one bar per format and week (not scheduled in detail)
    const FMT_LABEL: Record<string, string> = { VIAL: "liquid vials", LYO: "lyo vials", PFS: "syringes" };
    const weeks: Record<string, { fmt: string; start: Date; list: typeof res.lookahead }> = {};
    for (const p of res.lookahead ?? []) {
      const d = new Date(p.start);
      const monday = new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7));
      const key = `${p.format}|${monday.toISOString().slice(0, 10)}`;
      (weeks[key] ??= { fmt: p.format, start: monday, list: [] }).list.push(p);
    }
    Object.entries(weeks).forEach(([key, w]) => {
      items.push({
        id: `look|${key}`,
        group: `look-${w.fmt}`,
        start: w.start,
        end: new Date(w.start.getTime() + 7 * 86400e3 - 3600e3),
        content: `${w.list.length} planned`,
        editable: false,
        className: "lookahead",
        title: esc(
          `Firmed planned orders, start in this week (${FMT_LABEL[w.fmt]}):\n` +
            w.list.map((p) => `${p.planned_order} · ${p.material} · ${p.description} · due ${p.due}`).join("\n") +
            "\n\nNot scheduled yet: converted into process orders when they enter the opening period",
        ),
      });
    });
    if ((res.lookahead ?? []).length && inChart("LOOK")) {
      ["VIAL", "LYO", "PFS"].forEach((f, i) =>
        groups.push({ id: `look-${f}`, content: esc(`Look-ahead ${FMT_LABEL[f]}`), order: 1000 + i,
          className: i === 0 ? "pool-first lookahead-group" : "lookahead-group", title: "Firmed planned orders (from the supply plan)" }),
      );
    }
    if (res.now && res.frozen_until) {
      items.push({ id: "frozenzone", start: res.now, end: res.frozen_until, type: "background", className: "frozenzone",
        title: `Frozen zone until ${fmtTime(res.frozen_until)}: published orders stay unless an incident or hold hits them` });
    }
    const end = new Date(Math.max(new Date(res.makespan).getTime(), new Date(res.month_end).getTime()) + 12 * 3600e3);
    const lookEnd = Math.max(end.getTime(), ...Object.values(weeks).map((w) => w.start.getTime() + 7 * 86400e3));
    const shown = new Set(groups.map((g) => String(g.id)));
    const ds = new DataSet(items.filter((it) => !it.group || shown.has(String(it.group))));
    itemsRef.current = ds;
    const hour = 3600e3;
    const gds = new DataSet(groups.map((g) => ({ ...g, visible: !hidden.has(String(g.id)) })) as Record<string, unknown>[]);
    groupsRef.current = gds;
    const timeline = new Timeline(ref.current, ds as never, gds as never, {
      stack: false,
      editable: { updateTime: true, updateGroup: true, add: false, remove: false, overrideItems: false },
      selectable: true,
      multiselect: true,
      itemsAlwaysDraggable: { item: true, range: true },
      orientation: { axis: "top" },
      start: res.window_start,
      end,
      min: history.length ? history.reduce((a, h) => (h.start < a ? h.start : a), res.window_start) : res.window_start,
      max: new Date(lookEnd + 7 * 86400e3),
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
        if (!b || String(item.id).startsWith("look|") || lineType[item.group] !== LINE_TYPE[b.format]) {
          callback(null); // not a compatible filling line: snap back
          return;
        }
        callback(item);
        cb.current.onDrop(b, item.group, toLocalIso(item.start));
      },
    } as never);
    // setCustomTimeTitle exists at runtime but is missing from the bundled typings
    const t = timeline as unknown as { setCustomTimeTitle: (title: string, id: string) => void };
    timeline.addCustomTime(res.month_end, "month-end");
    t.setCustomTimeTitle(`End of the scheduling window (opening period) ${fmtTime(res.month_end)}`, "month-end");
    if (res.now) {
      timeline.addCustomTime(res.now, "now-line");
      t.setCustomTimeTitle(`Now (planning time) ${fmtTime(res.now)}`, "now-line");
    }
    timeline.on("select", (p: { items: (string | number)[] }) => {
      const id = String(p.items[0] ?? "");
      cb.current.onSelect(id.includes("|") && !/^(clean|down|look|hist)\|/.test(id) ? id.split("|")[0] : null);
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
  }, [res, history]);

  // rows the person chose to see
  useEffect(() => {
    const g = groupsRef.current;
    if (!g) return;
    g.update(g.getIds().map((id) => ({ id, visible: !hidden.has(String(id)) })));
  }, [hidden]);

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
    const ds = itemsRef.current;
    t.setSelection(b ? b.steps.map((_, i) => `${b.order_no}|${i}`).filter((id) => !ds || ds.get(id)) : []);
  }, [selected, res]);

  return (
    <>
      <div className="toolbar" style={{ marginBottom: 6 }}>
        <span className="note">View</span>
        {(
          [
            ["month", "Window"],
            ["2w", "2 weeks"],
            ["1w", "Week"],
          ] as const
        ).map(([k, label]) => (
          <button key={k} className={`chip ${view === k ? "active" : ""}`} onClick={() => zoom(k)}>
            {label}
          </button>
        ))}
        <span className="sep" style={{ width: 1, alignSelf: "stretch", background: "var(--line)", margin: "0 4px" }} />
        <div className="rowpick">
          <button className={`chip ${hidden.size ? "active" : ""}`} onClick={() => setPicker(!picker)} aria-expanded={picker}>
            Show: {rows.filter((r) => !hidden.has(r.id)).length} of {rows.length} rows ▾
          </button>
          {picker && (
            <div className="rowpick-menu" onMouseLeave={() => setPicker(false)}>
              <div className="rowpick-presets">
                {presets.length > 1 && presets.map(([name, areas]) => (
                  <button key={name} className="btn small" onClick={() => showAreas(areas)}>
                    {name}
                  </button>
                ))}
              </div>
              {AREAS.filter(([a]) => rows.some((r) => r.area === a)).map(([a, poolLabel]) => {
                const label = layout === "steps" && a !== "LINE" && a !== "LOOK" ? rows.find((r) => r.area === a)!.label : poolLabel;
                const ids = rows.filter((r) => r.area === a).map((r) => r.id);
                const shown = ids.filter((id) => !hidden.has(id)).length;
                const toggleArea = () => {
                  const h = new Set(hidden);
                  ids.forEach((id) => (shown === ids.length ? h.add(id) : h.delete(id)));
                  changeHidden(h);
                };
                return (
                  <div key={a} className="rowpick-area">
                    <label className="inline">
                      <input type="checkbox" checked={shown === ids.length}
                        ref={(el) => { if (el) el.indeterminate = shown > 0 && shown < ids.length; }} onChange={toggleArea} />
                      <b>{label}</b>
                    </label>
                    {ids.length > 1 && (
                      <div className="rowpick-units">
                        {rows.filter((r) => r.area === a).map((r) => (
                          <label key={r.id} className="inline">
                            <input type="checkbox" checked={!hidden.has(r.id)} onChange={() => {
                              const h = new Set(hidden);
                              if (h.has(r.id)) h.delete(r.id); else h.add(r.id);
                              changeHidden(h);
                            }} />
                            {r.id}
                          </label>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
        <span className="note">Bars show the process order number when it fits; zoom in to read all of them.</span>
      </div>
      <div className="gantt" ref={ref} />
    </>
  );
}

import { useEffect, useRef, useState } from "react";
import { DataSet, Timeline } from "vis-timeline/standalone";
import { Batch, HistoryOrder, OperationalResult, ProcessOrder } from "../api";
import { fmtTime, productColor, toLocalIso } from "../util";

// bars carry the process order number (when it fits at the current zoom); colour = product
const UNLABELLED = new Set(["vessel hold", "storage hold", "vessel cleaning", "unit cleaning", "dryer turnaround"]);
// Schedule tab: a bracket per filling line with the steps of its batches, then inspection, assembly, packaging;
// Equipment tab: a bracket per equipment type with its units
const UPSTREAM: Record<string, string> = {  // steps drawn inside the bracket of the batch's filling line
  thaw: "thaw", dispensing: "disp", compounding: "comp", lyophilisation: "lyo", "dryer turnaround": "lyo",
};
const STEP_LABEL: [string, string][] = [["thaw", "Thawing"], ["disp", "Dispensing"], ["comp", "Compounding"]];
const DOWNSTREAM: [string, string, string[]][] = [
  ["b-vi", "Visual inspection", ["VI-VIAL", "VI-SYRINGE", "VI-LYO"]], ["b-asm", "Assembly", ["ASSEMBLY"]],
  ["b-pack", "Packaging", ["PACK-VIAL", "PACK-SYRINGE"]],
];
const EQ_BRACKETS: [string, string, string[]][] = [
  ["eq-thaw", "Thaw units", ["THAW"]], ["eq-disp", "Dispensing", ["DISP"]], ["eq-vessel", "Compounding vessels", ["VESSEL"]],
  ["eq-recv", "Storage vessels", ["RECV"]], ["eq-line", "Filling lines", ["LINE"]], ["eq-lyo", "Freeze dryers", ["LYO"]],
  ["eq-vi", "Visual inspection", ["VI-VIAL", "VI-SYRINGE", "VI-LYO"]], ["eq-asm", "Assembly", ["ASSEMBLY"]],
  ["eq-pack", "Packaging", ["PACK-VIAL", "PACK-SYRINGE"]],
];
type Bracket = { id: string; label: string; title?: string; rows: { id: string; label: string; title?: string }[] };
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
  const nameOf = (id: string) => res.resources.find((r) => r.id === id)?.label ?? id;
  const lines = res.resources.filter((r) => r.pool === "LINE");
  const usedSteps = new Set(res.batches.flatMap((b) => b.steps.map((s) => s.step)));
  const unitsIn = (pools: string[]) => res.resources.filter((r) => pools.includes(r.pool));
  const pctOf = (pools: string[]) => {
    const v = pools.map((p) => res.pool_utilization[p]).filter((x) => x != null) as number[];
    return v.length ? ` · ${Math.round((v.reduce((a, b) => a + b, 0) / v.length) * 100)} %` : "";
  };
  const brackets: Bracket[] = layout === "equipment"
    ? EQ_BRACKETS.map(([id, label, pools]) => ({ id, label: label + pctOf(pools), title: `${label}: utilisation in the window`,
        rows: unitsIn(pools).map((r) => ({ id: r.id, label: r.label, title: r.title })) }))
    : [
        ...lines.map((l) => ({
          id: `b-${l.id}`, label: l.title ?? l.label, title: `${l.title ?? l.label}: the steps of the batches filled on this line`,
          rows: [
            ...STEP_LABEL.map(([k, label]) => ({ id: `${l.id}|${k}`, label })),
            { id: l.id, label: "Filling", title: l.title },
            ...(l.line_type === "VIAL" && usedSteps.has("lyophilisation") ? [{ id: `${l.id}|lyo`, label: "Freeze-drying" }] : []),
          ],
        })),
        ...DOWNSTREAM.map(([id, label, pools]) => ({ id, label, rows: unitsIn(pools).map((r) => ({ id: r.id, label: r.label, title: r.title })) })),
        ...((res.lookahead ?? []).length
          ? [{ id: "b-look", label: "Look-ahead (firmed planned orders)", rows: ["VIAL", "LYO", "PFS"].map((f) => ({ id: `look-${f}`, label: { VIAL: "Liquid vials", LYO: "Lyo vials", PFS: "Syringes" }[f]! })) }]
          : []),
      ];
  const shownBrackets = brackets.filter((b) => b.rows.length > 0);
  const rowIds = new Set(shownBrackets.flatMap((b) => b.rows.map((r) => r.id)));
  /** Row (group) and lane (subgroup) of a bar, or null if it is not drawn on this chart. */
  const place = (step: string, resource: string, line: string | null): { group: string; subgroup?: string } | null => {
    if (layout === "equipment") return rowIds.has(resource) ? { group: resource } : null;
    const k = UPSTREAM[step];
    if (k) return line && rowIds.has(`${line}|${k}`) ? { group: `${line}|${k}`, subgroup: resource } : null;
    if (["filling", "inspection", "assembly", "packaging"].includes(step)) return rowIds.has(resource) ? { group: resource } : null;
    return null; // vessel holds and cleaning: Equipment tab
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
  const selectedIds = useRef<string[]>([]); // re-applied after bars are rewritten (zoom relabels them)
  const collapsedKey = `${storageKey}.collapsed`;
  const changeHidden = (h: Set<string>) => {
    setHidden(h);
    saveHidden(storageKey, h);
  };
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
    if (selectedIds.current.length) (t as unknown as Timeline).setSelection(selectedIds.current);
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
      const eqWait = Object.fromEntries((b.waits ?? []).map((w) => [w.index, w]));
      b.steps.forEach((s0, i) => {
        // confirmed operations are drawn with the times SAP reported
        const act = b.actual?.[s0.step];
        const s = act ? { ...s0, start: act.start, end: act.end ?? s0.end } : s0;
        const pl = place(s.step, s.resource, b.line_id);
        if (!pl) return;
        const cleaning = s.step.endsWith("cleaning");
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
          eqWait[i] ? "eqwait" : "",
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
            `Process order ${b.order_no} · ${b.material} · SAP ${b.status ?? ""}\n${b.description} · ${b.container}\n${s.step} on ${nameOf(s.resource)}\n${fmtTime(s.start)} – ${fmtTime(s.end)}` +
              (s.phases ? `\nmixing until ${fmtTime(s.phases.mixing_end)} · filtration into the storage vessel from ${fmtTime(s.phases.filtration_start)}` : "") +
              (s.step === "storage hold" ? "\nreceives the filtered bulk, holds it until the fill has ended" : "") +
              (b.due ? `\ndue ${b.due}${b.late && b.tardiness_h ? ` · packed ${(b.tardiness_h / 24).toFixed(1)} days late` : ""}` : "") +
              (act ? `\nconfirmed in SAP: ${fmtTime(act.start)} – ${act.end ? fmtTime(act.end) : "running"}` : "") +
              (waited.has(s.step) ? "\nwaited for material release" : "") +
              (eqWait[i] ? `\nwaited ${eqWait[i].h} h for ${eqWait[i].unit} (${eqWait[i].what}${eqWait[i].by ? ` of ${eqWait[i].by}` : ""})` : "") +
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
        const pl = poolOf[st.resource] ? place(st.step, st.resource, h.line_id) : null;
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
        const at = rowIds.has(r) ? { group: r } : null;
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
    const collapsed = readHidden(collapsedKey);
    const groups: Record<string, unknown>[] = [];
    let order = 0;
    for (const b of shownBrackets) {
      groups.push({ id: b.id, content: esc(b.label), title: b.title ?? b.label, order: order++, className: "bracket",
        nestedGroups: b.rows.map((r) => r.id), showNested: !collapsed.has(b.id) });
      for (const r of b.rows) groups.push({ id: r.id, content: esc(r.label), title: r.title ?? r.label, order: order++,
        className: r.id.startsWith("look-") ? "lookahead-group" : "" });
    }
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
    if (res.now && res.frozen_until) {
      items.push({ id: "frozenzone", start: res.now, end: res.frozen_until, type: "background", className: "frozenzone",
        title: `Frozen zone until ${fmtTime(res.frozen_until)}: published orders stay unless an incident or hold hits them` });
    }
    const end = new Date(Math.max(new Date(res.makespan).getTime(), new Date(res.month_end).getTime()) + 12 * 3600e3);
    const lookEnd = Math.max(end.getTime(), ...Object.values(weeks).map((w) => w.start.getTime() + 7 * 86400e3));
    // step rows inside a line bracket: pack the bars into as few lanes as possible (a new lane only where bars overlap)
    const laneEnd: Record<string, number[]> = {};
    for (const it of items.filter((x) => x.subgroup !== undefined).sort((a, b) => String(a.start).localeCompare(String(b.start)))) {
      const ends = (laneEnd[String(it.group)] ??= []);
      const a = new Date(String(it.start)).getTime();
      let lane = ends.findIndex((e) => e <= a);
      if (lane < 0) lane = ends.push(0) - 1;
      ends[lane] = new Date(String(it.end)).getTime();
      it.subgroup = `lane${lane}`;
    }
    const shown = new Set(groups.map((g) => String(g.id)));
    const ds = new DataSet(items.filter((it) => !it.group || shown.has(String(it.group))));
    itemsRef.current = ds;
    const hour = 3600e3;
    const parentOf: Record<string, string> = Object.fromEntries(shownBrackets.flatMap((b) => b.rows.map((r) => [r.id, b.id])));
    const gds = new DataSet(groups.map((g) => ({ ...g, visible: !hidden.has(parentOf[String(g.id)] ?? String(g.id)) })) as Record<string, unknown>[]);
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
    // brackets fold open and closed with a click on their label; remember the choice per person
    timeline.on("click", (p: { what?: string; group?: string }) => {
      if (p.what !== "group-label" || !p.group || !String(p.group).match(/^(b|eq)-/)) return;
      // vis folds the bracket itself; mirror the toggle in the remembered set
      if (collapsed.has(String(p.group))) collapsed.delete(String(p.group));
      else collapsed.add(String(p.group));
      saveHidden(collapsedKey, collapsed);
    });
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
    const parentOf: Record<string, string> = Object.fromEntries(shownBrackets.flatMap((b) => b.rows.map((r) => [r.id, b.id])));
    g.update(g.getIds().map((id) => ({ id, visible: !hidden.has(parentOf[String(id)] ?? String(id)) })));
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
    selectedIds.current = b ? b.steps.map((_, i) => `${b.order_no}|${i}`).filter((id) => !ds || ds.get(id)) : [];
    t.setSelection(selectedIds.current);
    // the selected batch stands out: its bars stay, everything else fades
    ref.current?.classList.toggle("has-selection", !!b);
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
            Show: {shownBrackets.filter((b) => !hidden.has(b.id)).length} of {shownBrackets.length} groups ▾
          </button>
          {picker && (
            <div className="rowpick-menu" onMouseLeave={() => setPicker(false)}>
              <div className="rowpick-presets">
                <button className="btn small" onClick={() => changeHidden(new Set())}>All</button>
                {layout === "steps" && (
                  <>
                    <button className="btn small" onClick={() => changeHidden(new Set(shownBrackets.filter((b) => !b.id.startsWith("b-L") && !lines.some((l) => b.id === `b-${l.id}`)).map((b) => b.id)))}>
                      Filling lines only
                    </button>
                    <button className="btn small" onClick={() => changeHidden(new Set(shownBrackets.filter((b) => !DOWNSTREAM.some(([id]) => id === b.id)).map((b) => b.id)))}>
                      Downstream only
                    </button>
                  </>
                )}
              </div>
              {shownBrackets.map((b) => (
                <div key={b.id} className="rowpick-area">
                  <label className="inline">
                    <input type="checkbox" checked={!hidden.has(b.id)} onChange={() => {
                      const h = new Set(hidden);
                      if (h.has(b.id)) h.delete(b.id); else h.add(b.id);
                      changeHidden(h);
                    }} />
                    <b>{b.label}</b> <span className="note">{b.rows.length} row{b.rows.length > 1 ? "s" : ""}</span>
                  </label>
                </div>
              ))}
              <p className="note" style={{ marginTop: 8 }}>Click a group's name in the chart to fold it in or out.</p>
            </div>
          )}
        </div>
        <span className="note">Bars show the process order number when it fits; zoom in to read all of them.</span>
      </div>
      <div className="gantt" ref={ref} />
    </>
  );
}

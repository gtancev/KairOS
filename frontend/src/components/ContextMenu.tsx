import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Batch, OperationalResult, OrderChange, ProcessOrder } from "../api";
import { addHours, fmtTime } from "../util";

const LINE_TYPE: Record<string, string> = { VIAL: "VIAL", LYO: "VIAL", PFS: "SYRINGE" };

interface Props {
  batch: Batch;
  order?: ProcessOrder;
  res: OperationalResult;
  x: number;
  y: number;
  busy: boolean;
  onClose: () => void;
  onChange: (change: OrderChange) => void;
  onDetails: () => void;
  onReoptimise: () => void;
  onReject: (reason: string) => void;
  now?: string; // current planning time
}

export function ContextMenu({ batch, order, res, x, y, busy, onClose, onChange, onDetails, onReoptimise, onReject, now }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ x, y });
  const [nb, setNb] = useState(order?.not_before ?? batch.fill_start);
  const [hold, setHold] = useState(order?.hold_until ?? addHours(now ?? res.now ?? batch.fill_start, 48));
  const [holdReason, setHoldReason] = useState(order?.hold_reason ?? "");

  useEffect(() => {
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) onClose();
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    window.addEventListener("scroll", onClose, true);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", close);
      window.removeEventListener("scroll", onClose, true);
    };
  }, [onClose]);

  // keep the menu inside the viewport
  useLayoutEffect(() => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    setPos({ x: Math.min(x, window.innerWidth - r.width - 8), y: Math.min(y, window.innerHeight - r.height - 8) });
  }, [x, y]);

  const act = (change: OrderChange) => {
    onChange(change);
    onClose();
  };
  const lines = Object.entries(res.lines).filter(([id, l]) => l.line_type === LINE_TYPE[batch.format] && id !== batch.line_id);
  const pinned = !!order?.pin_fill_start;
  const constrained = !!(order?.pin_line || order?.pin_fill_start || order?.not_before);

  return (
    <div className="ctxmenu" ref={ref} style={{ left: pos.x, top: pos.y }} onContextMenu={(e) => e.preventDefault()}>
      <div className="head">
        <b>Process order {batch.order_no}</b>
        <span>
          {batch.material} · {batch.description}
          <br />
          {batch.line_id} · fill {fmtTime(batch.fill_start)}
          {batch.frozen && " · 🔒 frozen"}
          {batch.affected && " · affected by incident/hold"}
        </span>
      </div>
      <button className="mi" onClick={() => (onDetails(), onClose())}>
        Show order, steps and linked materials
      </button>
      <div className="sep" />
      {pinned ? (
        <button className="mi" onClick={() => act({ pin_fill_start: null, pin_line: null })}>
          Unpin
        </button>
      ) : (
        <button className="mi" onClick={() => act({ pin_line: batch.line_id, pin_fill_start: batch.fill_start })}>
          📌 Pin here ({batch.line_id}, {fmtTime(batch.fill_start)})
        </button>
      )}
      {lines.map(([id, l]) => (
        <button key={id} className="mi" onClick={() => act({ pin_line: id })}>
          Move to {l.name || id}
        </button>
      ))}
      {order?.pin_line && !pinned && (
        <button className="mi" onClick={() => act({ pin_line: null })}>
          Let the scheduler choose the line
        </button>
      )}
      <div className="sep" />
      <div className="sub">Fill not before</div>
      <button className="mi" onClick={() => act({ not_before: addHours(batch.fill_start, 24), pin_fill_start: null })}>
        Push later by 1 day
      </button>
      <button className="mi" onClick={() => act({ not_before: addHours(batch.fill_start, 7 * 24), pin_fill_start: null })}>
        Push later by 1 week
      </button>
      <div className="row">
        <input type="datetime-local" value={nb.slice(0, 16)} onChange={(e) => setNb(e.target.value)} />
        <button className="btn small" disabled={!nb} onClick={() => act({ not_before: nb, pin_fill_start: null })}>
          Set
        </button>
      </div>
      <div className="sep" />
      <div className="sub">Disruption</div>
      {order?.hold_until ? (
        <button className="mi" onClick={() => act({ hold_until: null, hold_reason: null })}>
          ▶ Release hold (on hold until {fmtTime(order.hold_until)})
        </button>
      ) : (
        <>
          <div className="row">
            <input type="datetime-local" value={hold.slice(0, 16)} onChange={(e) => setHold(e.target.value)} title="On hold until" />
          </div>
          <div className="row">
            <input type="text" placeholder="Reason, e.g. deviation DV-123" value={holdReason} onChange={(e) => setHoldReason(e.target.value)} />
            <button className="btn small" disabled={!hold} onClick={() => act({ hold_until: hold, hold_reason: holdReason || "hold" })}>
              ⏸ Hold
            </button>
          </div>
        </>
      )}
      <button
        className="mi"
        onClick={() => {
          const reason = window.prompt(`Reject batch ${batch.order_no}? It leaves the schedule and is flagged for the planner, who cancels or replaces it in SAP.\nReason:`, "");
          if (reason) {
            onReject(reason);
            onClose();
          }
        }}
      >
        ✕ Reject batch (flag for SAP)…
      </button>
      {batch.frozen && (
        <button className="mi" onClick={() => act({ unfrozen: true })}>
          🔓 Unfreeze: let the scheduler move it
        </button>
      )}
      {order?.unfrozen && (
        <button className="mi" onClick={() => act({ unfrozen: false })}>
          🔒 Freeze again
        </button>
      )}
      {constrained && (
        <>
          <div className="sep" />
          <button className="mi" onClick={() => act({ pin_line: null, pin_fill_start: null, not_before: null })}>
            Clear all planner constraints
          </button>
        </>
      )}
      <div className="sep" />
      <button className="mi" disabled={busy} onClick={() => (onReoptimise(), onClose())}>
        ⟳ Re-optimise around planner constraints
      </button>
    </div>
  );
}

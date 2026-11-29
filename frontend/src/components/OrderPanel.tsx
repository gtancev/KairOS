import { useState } from "react";
import { Batch, OrderChange, ProcessOrder } from "../api";
import { fmtTime } from "../util";

const STEP_LABEL: Record<string, string> = {
  THAW: "Thaw", DISPENSING: "Dispensing", FILLING: "Filling", ASSEMBLY: "Assembly", PACKAGING: "Packaging",
};

interface Props {
  batch: Batch | null;
  order?: ProcessOrder;
  onChange: (change: OrderChange) => void;
}

export function OrderPanel({ batch, order, onChange }: Props) {
  const [tab, setTab] = useState<"steps" | "materials">("materials");
  if (!batch)
    return (
      <div className="panel">
        <h3>Process order</h3>
        <p className="note">Click a bar in the chart or a row in the table. Right-click a bar for actions.</p>
      </div>
    );
  const waits = batch.materials.filter((m) => m.binding);
  const pending = batch.materials.filter((m) => !m.released);
  return (
    <div className="panel">
      <h3>Process order {batch.order_no}</h3>
      <p className="note" style={{ marginTop: -4 }}>
        {batch.material} · {batch.description}
      </p>
      <dl className="kv" style={{ marginBottom: 10 }}>
        <dt>SAP</dt>
        <dd>
          {batch.status || "–"} · due {batch.due ? `${batch.due.slice(8, 10)}.${batch.due.slice(5, 7)}.${batch.due.slice(0, 4)}` : "–"}
          {batch.qty ? ` · ${batch.qty.toLocaleString()} pcs` : ""}
          {batch.planned_order ? <span className="note"> · from planned order {batch.planned_order}</span> : null}
          {batch.late && batch.tardiness_h ? (
            <span className="pill warn" style={{ marginLeft: 6 }}>
              {(batch.tardiness_h / 24).toFixed(1)} days late
            </span>
          ) : null}
        </dd>
        <dt>Container</dt>
        <dd>{batch.container}</dd>
        <dt>Filling</dt>
        <dd>
          {batch.line_id} · {fmtTime(batch.fill_start)}
          {batch.planned_line && batch.line_id !== batch.planned_line && (
            <span className="note"> (SAP version: {batch.planned_line}, changed on publish)</span>
          )}
        </dd>
        <dt>Packed</dt>
        <dd>{fmtTime(batch.packed)}</dd>
        <dt>QA release</dt>
        <dd>
          {fmtTime(batch.qa_release)} <span className="note">earliest</span>
        </dd>
        <dt>Materials</dt>
        <dd>
          {pending.length === 0 ? (
            <span className="lotchip">all released</span>
          ) : (
            <span className="lotchip qc">{pending.length} component(s) still in QC</span>
          )}
          {waits.length > 0 && <span className="note"> · waited for {waits.map((w) => w.component).join(", ")}</span>}
        </dd>
        <dt>Equipment</dt>
        <dd>
          {(batch.waits ?? []).length === 0 ? (
            <span className="note">no wait for equipment</span>
          ) : (
            (batch.waits ?? []).map((w) => (
              <div key={w.index}>
                <span className="lotchip qc">{w.step}</span> waited {w.h} h for {w.unit}{" "}
                <span className="note">({w.what}{w.by ? ` of ${w.by}` : ""})</span>
              </div>
            ))
          )}
        </dd>
        {order && (order.pin_line || order.pin_fill_start || order.not_before) && (
          <>
            <dt>Planner</dt>
            <dd className="chipline">
              {order.pin_fill_start && <span className="pill pin">📌 fill {fmtTime(order.pin_fill_start)}</span>}
              {order.pin_line && <span className="pill pin">line {order.pin_line}</span>}
              {order.not_before && <span className="pill pin">not before {fmtTime(order.not_before)}</span>}
              <button className="btn small" onClick={() => onChange({ pin_line: null, pin_fill_start: null, not_before: null })}>
                clear
              </button>
            </dd>
          </>
        )}
      </dl>
      <div className="subtabs" style={{ marginBottom: 8 }}>
        <button className={`chip ${tab === "materials" ? "active" : ""}`} onClick={() => setTab("materials")}>
          Linked materials ({batch.materials.length})
        </button>
        <button className={`chip ${tab === "steps" ? "active" : ""}`} onClick={() => setTab("steps")}>
          Steps
        </button>
      </div>
      {tab === "steps" ? (
        <table className="grid" style={{ width: "100%" }}>
          <tbody>
            {batch.steps.map((s) => {
              const act = batch.actual?.[s.step];
              return (
                <tr key={s.step}>
                  <td>
                    {s.step}
                    {act && (
                      <span className={`status ${act.end ? "ok" : "warn"}`} style={{ marginLeft: 6 }}>
                        {act.end ? "✓ confirmed" : "▶ running"}
                      </span>
                    )}
                  </td>
                  <td>
                    {s.unit_name ?? s.resource}
                    {s.sap_unit && (
                      <span className="cell-sub" title="Named in the SAP process order (master recipe): the scheduler keeps it">
                        per SAP order
                      </span>
                    )}
                  </td>
                  <td className="num">
                    {fmtTime(act ? act.start : s.start)}
                    <span className="cell-sub">
                      → {fmtTime(act?.end ?? s.end)}
                      {act ? " · actual" : ""}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <div className="table-wrap" style={{ maxHeight: 420 }}>
          <table className="grid" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th>Component</th>
                <th className="num">Qty</th>
                <th>Reserved lots</th>
              </tr>
            </thead>
            <tbody>
              {batch.materials.map((m) => (
                <tr key={m.component} className={m.binding ? "binding" : ""} title={m.binding ? "This step waited for the lot release" : ""}>
                  <td style={{ whiteSpace: "normal" }}>
                    <b>{m.component}</b> <span className="pill">{STEP_LABEL[m.step] ?? m.step}</span>
                    <div className="note">{m.description}</div>
                  </td>
                  <td className="num">
                    {m.qty.toLocaleString()} {m.uom}
                  </td>
                  <td style={{ whiteSpace: "normal" }}>
                    <div className="chipline" style={{ flexDirection: "column", alignItems: "flex-start" }}>
                      {m.lots.map((l) => (
                        <span key={l.lot} className={`lotchip ${l.released ? "" : "qc"}`} title={`${l.qty.toLocaleString()} ${m.uom}`}>
                          {l.lot} ·{" "}
                          {l.released
                            ? "released"
                            : l.status === "PLANNED"
                              ? `planned receipt, release → ${fmtTime(l.release_date)}`
                              : `in QC → ${fmtTime(l.release_date)}`}
                        </span>
                      ))}
                      {m.shortage > 0 && <span className="lotchip qc">short {m.shortage.toLocaleString()}</span>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

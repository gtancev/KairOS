import { useEffect, useState } from "react";
import { api, Board, Scenario } from "../api";
import { fmtTime, productColor } from "../util";

interface Props {
  scenario: Scenario;
  refresh: number;
  onOpenOrder: (orderNo: string) => void;
  onError: (msg: string) => void;
}

const STATE: Record<string, string> = {
  filling: "Filling", idle: "Idle", clean: "Cleaning", ext_clean: "Extended cleaning", changeover: "Changeover",
  maintenance: "Maintenance", shutdown: "Shutdown", incident: "Incident", media_fill: "Media fill",
  requalification: "Requalification", carry_over: "Busy", busy: "Busy",
};
const STEP: Record<string, string> = { "vessel hold": "vessel hold", "storage hold": "storage hold", "vessel cleaning": "cleaning (CIP/SIP)", "unit cleaning": "cleaning", "dryer turnaround": "dryer turnaround" };
const day = (d?: string | null) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}.` : "–");

/** Lines and equipment at the planning time, campaign and media-fill status, hold-time clocks, WIP. */
export function BoardView({ scenario, refresh, onOpenOrder, onError }: Props) {
  const [b, setB] = useState<Board | null>(null);
  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .board(scenario.id)
        .then((x) => alive && setB(x))
        .catch((e) => onError(String(e)));
    load();
    const t = setInterval(load, 60000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [scenario.id, refresh, scenario.now, onError]);
  if (!b) return <div className="empty">Loading…</div>;
  if (!b.scheduled) return <div className="empty">No schedule yet.</div>;
  const products = Object.keys(b.products ?? {}).sort();
  const dot = (pid: string | null) =>
    pid ? <i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 2, marginRight: 4, background: productColor(pid, products) }} /> : null;

  return (
    <>
      <div className="toolbar">
        <h2>Line board</h2>
        <span className="note">
          at {fmtTime(b.now)} ({b.follow_real_time ? "real time" : "planning time"}) ·{" "}
          {b.live ? "schedule updated with the SAP confirmations" : "from the schedule: no SAP confirmations for open orders yet"}
          {" "}· refreshes every minute
        </span>
      </div>
      <div className="board-lines">
        {b.lines.map((l) => {
          const mfLate = l.media_fill.days_since != null && l.media_fill.days_since > l.media_fill.limit_days - 14;
          return (
            <div key={l.line_id} className={`line-card ${l.state}`}>
              <h4>
                {l.line_id} · {l.name}
              </h4>
              <span className="note">{l.line_type === "VIAL" ? "vials" : "syringes"}</span>
              <div className="state">
                {STATE[l.state] ?? l.state}
                {l.until && <span className="note" style={{ fontSize: 12, fontWeight: 400 }}> until {fmtTime(l.until)}</span>}
              </div>
              <div className={l.batch ? "clickrow" : ""} onClick={() => l.batch && onOpenOrder(l.batch)}>
                {dot(l.product_id)}
                {l.detail || <span className="note">no batch on the line</span>}
              </div>
              <dl>
                <dt>Next fill</dt>
                <dd className={l.next ? "clickrow" : ""} onClick={() => l.next && onOpenOrder(l.next.order_no)}>
                  {l.next ? `${fmtTime(l.next.start)} · ${l.next.order_no} ${l.next.description}` : "–"}
                </dd>
                <dt>Campaign</dt>
                <dd>
                  <span className="campaign" aria-label={`${l.campaign.count} of ${l.campaign.size} batches since the extended cleaning`}>
                    {Array.from({ length: l.campaign.size }, (_, i) => (
                      <i key={i} className={i < l.campaign.count ? "on" : ""} />
                    ))}
                  </span>{" "}
                  {l.campaign.count}/{l.campaign.size} · ext. cleaning {l.campaign.next_ext_clean ? fmtTime(l.campaign.next_ext_clean) : "–"}
                </dd>
                <dt>Media fill</dt>
                <dd>
                  {l.media_fill.last ? (
                    <span className={`status ${mfLate ? "warn" : "ok"}`}>
                      last {day(l.media_fill.last)}, {l.media_fill.days_since} d ago
                    </span>
                  ) : (
                    <span className="note">last before the data horizon</span>
                  )}{" "}
                  next {day(l.media_fill.next)}
                </dd>
                <dt>Maintenance</dt>
                <dd>{l.next_maintenance ? `${day(l.next_maintenance.start)} – ${day(l.next_maintenance.end)}` : "–"}</dd>
                <dt>Next 24 h</dt>
                <dd>{l.fills_next_24h} fill(s)</dd>
              </dl>
            </div>
          );
        })}
      </div>

      <div className="cols-2">
        <div className="panel">
          <h3>Hold-time clocks</h3>
          <p className="note" style={{ marginTop: -4 }}>
            Batches inside a hold-time window now, and tight ones starting in the next 72 h. Dark bar: elapsed; light bar:
            planned wait; full width = the limit.
          </p>
          {b.holds.length === 0 && <p className="note">No batch in a hold-time window.</p>}
          {b.holds.map((h, i) => (
            <div key={i} className="incident-row clickrow" style={{ display: "grid", gridTemplateColumns: "150px 1fr 120px", alignItems: "center" }}
              onClick={() => onOpenOrder(h.order_no)}>
              <div>
                {dot(h.product_id)}
                <b>{h.order_no}</b>
                <div className="note">{h.hold}</div>
              </div>
              <div className="clock">
                <div className={`clockbar ${h.level}`} role="img"
                  aria-label={`${h.elapsed_h} of ${h.limit_h} hours elapsed, ${h.planned_h} h planned`}>
                  <span className="planned" style={{ width: `${Math.min(100, (h.planned_h / h.limit_h) * 100)}%` }} />
                  <span className="elapsed" style={{ width: `${Math.min(100, (h.elapsed_h / h.limit_h) * 100)}%` }} />
                </div>
                <span className="note">
                  {h.active ? `${h.elapsed_h} h of ${h.limit_h} h` : `starts ${fmtTime(h.start)}`} · planned {h.planned_h} h
                </span>
              </div>
              <div style={{ textAlign: "right" }}>
                {h.active ? (
                  <span className={`status ${h.remaining_h < 4 ? "bad" : h.level === "ok" ? "ok" : "warn"}`}>{h.remaining_h} h left</span>
                ) : (
                  <span className={`status ${h.level === "over" ? "bad" : "warn"}`}>{h.level === "over" ? "over limit" : "tight"}</span>
                )}
              </div>
            </div>
          ))}
        </div>
        <div className="panel">
          <h3>Work in progress</h3>
          <div className="table-wrap">
          <table className="grid" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th>Order</th>
                <th>Now → next</th>
                <th>Packed</th>
              </tr>
            </thead>
            <tbody>
              {b.wip.map((w) => (
                <tr key={w.order_no} className="clickrow" onClick={() => onOpenOrder(w.order_no)}>
                  <td title={w.description}>
                    {dot(w.product_id)}
                    {w.order_no}
                    <span className="cell-sub">{w.status}</span>
                  </td>
                  <td>
                    {w.current.length ? w.current.map((c) => `${STEP[c.step] ?? c.step} (${c.resource})`).join(", ") : <span className="note">waiting</span>}
                    {w.next && <span className="cell-sub">→ {w.next.step} {fmtTime(w.next.start)}</span>}
                  </td>
                  <td style={{ color: w.late ? "var(--danger)" : undefined }}>
                    {fmtTime(w.packed)}
                    {w.due ? <span className="cell-sub">due {day(w.due)}</span> : null}
                  </td>
                </tr>
              ))}
              {!b.wip.length && (
                <tr>
                  <td colSpan={3} className="note">
                    No batch in process.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          </div>
        </div>
      </div>

      <div className="group-title">Equipment</div>
      <div className="board-lines">
        {b.equipment.flatMap((g) =>
          g.units.map((u) => (
            <div key={u.unit} className={`line-card unit-card ${u.state === "busy" ? "filling" : u.state === "idle" ? "" : "maintenance"}`}>
              <div className="note">{g.label}</div>
              <h4>
                {u.name ?? u.unit}{" "}
                <span className={`status ${u.state === "busy" ? "ok" : u.state === "idle" ? "neutral" : "bad"}`}>{STATE[u.state] ?? u.state}</span>
              </h4>
              <div className={u.order_no ? "clickrow" : ""} onClick={() => u.order_no && onOpenOrder(u.order_no)} style={{ marginTop: 6 }}>
                {u.order_no ? (
                  <>
                    {dot(u.product_id)}
                    {u.order_no} {u.step} · until {fmtTime(u.until!)}
                  </>
                ) : u.reason ? (
                  <span className="note">{u.reason}</span>
                ) : (
                  <span className="note">free</span>
                )}
              </div>
              <div className="note" style={{ marginTop: 2 }}>next: {u.next ? `${u.next.order_no} ${u.next.step} ${fmtTime(u.next.start)}` : "–"}</div>
            </div>
          )),
        )}
      </div>
    </>
  );
}

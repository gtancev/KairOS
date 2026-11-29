import { useEffect, useState } from "react";
import { api, Dashboard, Scenario } from "../api";
import { ago, fmtTime, heat, pct } from "../util";

interface Props {
  scenario: Scenario;
  refresh: number;
  onOpenOrder: (orderNo: string) => void;
  onError: (msg: string) => void;
}

const day = (d?: string | null) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}.` : "–");

/** Where the shop floor cannot deliver what the supply plan expects. Read-only. */
export function DashboardView({ scenario, refresh, onOpenOrder, onError }: Props) {
  const [d, setD] = useState<Dashboard | null>(null);
  useEffect(() => {
    let alive = true;
    api
      .dashboard(scenario.id)
      .then((x) => alive && setD(x))
      .catch((e) => onError(String(e)));
    return () => {
      alive = false;
    };
  }, [scenario.id, refresh, scenario.now, scenario.data_version, onError]);

  if (!d) return <div className="empty">Loading…</div>;
  if (!d.scheduled) return <div className="empty">No schedule yet. Schedule the open process orders on the “Schedule” tab.</div>;
  const k = d.kpis;
  const lines = Object.entries(k.line_utilization ?? {});

  return (
    <>
      <div className="toolbar">
        <h2>Dashboard</h2>
        <span className="note">
          as of {fmtTime(d.now)} · schedule {d.solved_at ? ago(d.solved_at) : "–"}
          {d.published_at ? ` · published ${ago(d.published_at)}` : " · not published"}
        </span>
        {d.stale && <span className="badge">SAP data changed since the schedule – reschedule</span>}
      </div>
      <div className="kpis">
        <div className={`kpi ${k.late_orders ? "bad" : "good"}`}>
          <b>{k.on_time_share != null ? pct(k.on_time_share) : "–"}</b>
          <span>on time ({k.scheduled} orders scheduled)</span>
        </div>
        <div className={`kpi ${k.late_orders ? "bad" : "good"}`}>
          <b>{k.late_orders}</b>
          <span>late, together {k.late_days} days</span>
        </div>
        <div className={`kpi ${k.unscheduled ? "bad" : "good"}`}>
          <b>{k.unscheduled}</b>
          <span>cannot be scheduled</span>
        </div>
        <div className={`kpi ${d.materials.some((m) => m.critical) ? "bad" : ""}`}>
          <b>{d.materials.filter((m) => m.critical).length}</b>
          <span>critical material releases</span>
        </div>
        <div className={`kpi ${d.disruptions.incidents.length ? "bad" : ""}`}>
          <b>{d.disruptions.incidents.length}</b>
          <span>open incidents</span>
        </div>
        <div className="kpi">
          <b>{k.moved_since_publish ?? "–"}</b>
          <span>moved since publish{k.new_since_publish ? ` · ${k.new_since_publish} new` : ""}</span>
        </div>
        <div className="kpi">
          <b>{k.changeovers}</b>
          <span>container changeovers</span>
        </div>
        <div className="kpi compact">
          <b>{lines.map(([l, u]) => `${l} ${pct(u)}`).join(" · ")}</b>
          <span>line utilisation in the window</span>
        </div>
      </div>

      <div className="panel">
        <h3>Orders at risk</h3>
        <p className="note" style={{ marginTop: -4 }}>
          Packed after the SAP due date (basic finish date), or not schedulable. Click a row to open the order in the schedule.
        </p>
        {d.at_risk.length === 0 ? (
          <p className="note">All orders in the window are packed on time.</p>
        ) : (
          <div className="table-wrap">
            <table className="grid" style={{ width: "100%" }}>
              <thead>
                <tr>
                  <th>Order</th>
                  <th>SAP</th>
                  <th>Material</th>
                  <th>Description</th>
                  <th>Due</th>
                  <th>Packed</th>
                  <th className="num">Late</th>
                  <th>Why</th>
                </tr>
              </thead>
              <tbody>
                {d.at_risk.map((r) => (
                  <tr key={r.order_no} className="clickrow" onClick={() => r.packed && onOpenOrder(r.order_no)}>
                    <td>{r.order_no}</td>
                    <td>
                      <span className="pill">{r.status ?? "–"}</span>
                    </td>
                    <td>{r.material}</td>
                    <td>{r.description}</td>
                    <td>{day(r.due)}</td>
                    <td>{r.packed ? fmtTime(r.packed) : "–"}</td>
                    <td className="num" style={{ color: "var(--danger)" }}>
                      {r.late_h != null ? `${(r.late_h / 24).toFixed(1)} d` : "n/a"}
                    </td>
                    <td>
                      <ul className="reasons">
                        {r.reasons.map((x) => (
                          <li key={x}>{x}</li>
                        ))}
                      </ul>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="panel">
        <h3>Capacity per week</h3>
        <p className="note" style={{ marginTop: -4 }}>
          Booked share of the available hours (maintenance, shutdowns and incidents excluded) in the scheduling window.
          Firmed planned orders after the window, per week of their start:
          {d.lookahead.length
            ? " " + d.lookahead.map((w) => `${day(w.week)} ${w.total} (${w.VIAL} vial, ${w.LYO} lyo, ${w.PFS} PFS)`).join(" · ")
            : " none"}
          .
        </p>
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th>Resource</th>
                {d.capacity.weeks.map((w) => (
                  <th key={w} className="loadcell">
                    wk {day(w)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {d.capacity.rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.label} {r.kind === "group" && <span className="note">group</span>}
                  </td>
                  {r.weeks.map((w, i) => {
                    const c = w.load == null ? { bg: "transparent", fg: "var(--muted)" } : heat(w.load, 0.9);
                    return (
                      <td key={i} className="loadcell" style={{ background: c.bg, color: c.fg }}
                        title={`${w.busy_h} h booked of ${w.avail_h} h available`}>
                        {w.load == null ? "down" : pct(w.load)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="dash-grid">
        <div className="panel">
          <h3>Material readiness</h3>
          <p className="note" style={{ marginTop: -4 }}>Components of scheduled orders that are not released yet. Critical: short, or released less than 24 h before use.</p>
          {d.materials.length === 0 ? (
            <p className="note">Every component is released.</p>
          ) : (
            <div className="table-wrap" style={{ maxHeight: 420 }}>
              <table className="grid" style={{ width: "100%" }}>
                <thead>
                  <tr>
                    <th>Order</th>
                    <th>Component</th>
                    <th>Lot / status</th>
                    <th>Released</th>
                    <th>Needed</th>
                    <th className="num">Slack</th>
                  </tr>
                </thead>
                <tbody>
                  {d.materials.map((m, i) => (
                    <tr key={i} className="clickrow" onClick={() => onOpenOrder(m.order_no)}>
                      <td>{m.order_no}</td>
                      <td title={m.description}>
                        {m.component} <span className="note">{m.step.toLowerCase()}</span>
                      </td>
                      <td>
                        {m.shortage ? <span className="pill warn">short {m.shortage}</span> : m.lots.map((l) => `${l.lot} ${l.status}`).join(", ")}
                      </td>
                      <td>{m.ready ? fmtTime(m.ready) : "–"}</td>
                      <td>{m.needed ? fmtTime(m.needed) : "–"}</td>
                      <td className="num" style={{ color: m.critical ? "var(--danger)" : undefined }}>
                        {m.slack_h != null ? `${m.slack_h} h` : "–"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div>
        <div className="panel">
          <h3>Disruptions</h3>
          {d.disruptions.incidents.length + d.disruptions.holds.length + d.disruptions.rejected.length === 0 && (
            <p className="note">No open incidents, holds or rejected batches.</p>
          )}
          {d.disruptions.incidents.map((i) => (
            <div key={i.id} className="incident-row">
              <span className="pill warn">incident</span>
              <b>{i.resource}</b>
              <span>{i.reason}</span>
              <span className="note">
                open {i.open_h} h · expected until {fmtTime(i.end)}
              </span>
            </div>
          ))}
          {d.disruptions.affected && d.disruptions.affected.length > 0 && (
            <p className="note">Affected orders: {d.disruptions.affected.join(", ")}</p>
          )}
          {d.disruptions.holds.map((h) => (
            <div key={h.order_no} className="incident-row clickrow" onClick={() => onOpenOrder(h.order_no)}>
              <span className="pill warn">hold</span>
              <b>{h.order_no}</b>
              <span>{h.reason ?? ""}</span>
              <span className="note">until {fmtTime(h.until)}</span>
            </div>
          ))}
          {d.disruptions.rejected.map((r) => (
            <div key={r.order_no} className="incident-row">
              <span className="pill warn">rejected</span>
              <b>{r.order_no}</b>
              <span>{r.reason ?? ""}</span>
              <span className="note">decide in SAP: cancel or a new order</span>
            </div>
          ))}
        </div>

        <div className="panel">
          <h3>Plan vs. actual</h3>
          {!d.adherence?.available ? (
            <p className="note">{d.adherence?.note}</p>
          ) : (
            <>
              <p className="note">
                SAP confirmations against the published plan; on schedule = started within ±{d.adherence.tolerance_h} h.
              </p>
              <div className="chipline" style={{ marginBottom: 10 }}>
                <span className={`status ${d.adherence.share != null && d.adherence.share < 0.9 ? "warn" : "ok"}`}>
                  {d.adherence.share != null ? `${Math.round(d.adherence.share * 100)}% on schedule` : "–"}
                </span>
                <span className="status neutral">{d.adherence.confirmed} operations confirmed</span>
                <span className="status neutral">
                  average start delay {d.adherence.start_delay_h != null ? `${d.adherence.start_delay_h.toFixed(1)} h` : "–"}
                </span>
              </div>
              {d.adherence.overdue.map((o) => (
                <div key={o.order_no + o.step} className="incident-row clickrow" onClick={() => onOpenOrder(o.order_no)}>
                  <span className="status bad">not started</span>
                  <b>{o.order_no}</b> {o.step}
                  <span className="note">planned {fmtTime(o.planned)} · {o.overdue_h} h overdue</span>
                </div>
              ))}
              {d.adherence.late.map((o) => (
                <div key={o.order_no + o.step} className="incident-row clickrow" onClick={() => onOpenOrder(o.order_no)}>
                  <span className="status warn">+{o.delay_h} h</span>
                  <b>{o.order_no}</b> {o.step}
                  <span className="note">
                    planned {fmtTime(o.planned)}, started {fmtTime(o.actual)}
                  </span>
                </div>
              ))}
              {!d.adherence.overdue.length && !d.adherence.late.length && <p className="note">Everything started on schedule.</p>}
            </>
          )}
        </div>
        </div>
      </div>

      {d.overdue && (
        <div className="panel">
          <h3>Overdue orders</h3>
          <p className="note" style={{ marginTop: -4 }}>
            Open process orders whose SAP due date (basic finish date) has already passed. Agree a new date with supply
            planning and update it in SAP, or confirm the order in SAP if it is done.
          </p>
          {d.overdue.count === 0 ? (
            <p className="note">No open order is past its due date.</p>
          ) : (
            <>
              <div className="chipline" style={{ marginBottom: 10 }}>
                <span className="status bad">{d.overdue.count} overdue</span>
                <span className="status neutral">{d.overdue.not_started} not started</span>
                <span className="status neutral">{d.overdue.in_process} in process</span>
                {d.overdue.unconfirmed > 0 && (
                  <span className="status warn">{d.overdue.unconfirmed} packed per plan, SAP confirmation missing</span>
                )}
                <span className="status neutral">oldest {d.overdue.oldest_days} days</span>
              </div>
              <div className="table-wrap" style={{ maxHeight: 420 }}>
                <table className="grid" style={{ width: "100%" }}>
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>SAP</th>
                      <th>Material</th>
                      <th>Description</th>
                      <th>Due</th>
                      <th className="num">Overdue</th>
                      <th>Progress</th>
                      <th>Packed (plan)</th>
                      <th>Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.overdue.orders.map((o) => (
                      <tr key={o.order_no} className="clickrow" onClick={() => o.packed && onOpenOrder(o.order_no)}>
                        <td>{o.order_no}</td>
                        <td>
                          <span className="pill">{o.status ?? "–"}</span>
                        </td>
                        <td>{o.material}</td>
                        <td>{o.description}</td>
                        <td>{day(o.due)}</td>
                        <td className="num" style={{ color: "var(--danger)" }}>
                          {o.overdue_days.toFixed(1)} d
                        </td>
                        <td>
                          {o.progress ?? "–"}
                          {o.steps > 0 && <span className="cell-sub">{o.steps_done} of {o.steps} steps done</span>}
                        </td>
                        <td>{o.packed ? fmtTime(o.packed) : "–"}</td>
                        <td>{o.note ?? ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}
    </>
  );
}

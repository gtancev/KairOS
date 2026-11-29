import { useEffect, useMemo, useState } from "react";
import { api, HistoryReport, Scenario } from "../api";
import { fmtTime, pct, productColor } from "../util";

interface Props {
  scenario: Scenario;
  refresh: number;
  onError: (msg: string) => void;
}

const day = (d?: string | null) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}.${d.slice(2, 4)}` : "–");
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Produced batches of the last 12 months with the times SAP reported. */
export function HistoryView({ scenario, refresh, onError }: Props) {
  const [r, setR] = useState<HistoryReport | null>(null);
  const [product, setProduct] = useState("");
  const [onlyLate, setOnlyLate] = useState(false);
  const [q, setQ] = useState("");
  useEffect(() => {
    let alive = true;
    api
      .history(scenario.id)
      .then((x) => alive && setR(x))
      .catch((e) => onError(String(e)));
    return () => {
      alive = false;
    };
  }, [scenario.id, refresh, scenario.now, scenario.data_version, onError]);
  const products = useMemo(() => [...new Set((r?.orders ?? []).map((o) => o.product_id))].sort(), [r]);
  if (!r) return <div className="empty">Loading…</div>;
  if (!r.orders.length) return <div className="empty">No produced batches yet. They appear once SAP reports completed orders.</div>;
  const rows = r.orders.filter(
    (o) => (!product || o.product_id === product) && (!onlyLate || !o.on_time) &&
      (!q || o.order_no.includes(q) || o.material.includes(q) || o.description.toLowerCase().includes(q.toLowerCase())),
  );
  const s = r.summary;
  const maxN = Math.max(...r.months.map((m) => m.produced), 1);

  return (
    <>
      <div className="toolbar">
        <h2>Production history</h2>
        <span className="note">
          completed process orders since {day(r.since)} with the times SAP reported (confirmations)
        </span>
      </div>
      <div className="kpis">
        <div className="kpi">
          <b>{s.produced}</b>
          <span>batches produced in 12 months</span>
        </div>
        <div className={`kpi ${s.on_time_share != null && s.on_time_share < 0.9 ? "bad" : "good"}`}>
          <b>{s.on_time_share != null ? pct(s.on_time_share) : "–"}</b>
          <span>packed by the due date (12 months)</span>
        </div>
        <div className={`kpi ${s.on_time_30d != null && s.on_time_30d < 0.9 ? "bad" : "good"}`}>
          <b>{s.on_time_30d != null ? pct(s.on_time_30d) : "–"}</b>
          <span>on time, last 30 days ({s.produced_30d} batches)</span>
        </div>
        <div className="kpi">
          <b>{s.throughput_days != null ? `${s.throughput_days} d` : "–"}</b>
          <span>average throughput, thaw start → packed</span>
        </div>
      </div>
      <div className="split">
        <div className="panel">
          <h3>Batches</h3>
          <div className="toolbar" style={{ marginBottom: 12 }}>
            <input type="search" placeholder="Order, material or product" value={q} onChange={(e) => setQ(e.target.value)} style={{ minWidth: 220 }} />
            <select value={product} onChange={(e) => setProduct(e.target.value)}>
              <option value="">All products</option>
              {products.map((p) => (
                <option key={p} value={p}>
                  {r.orders.find((o) => o.product_id === p)?.description.split(",")[0]}
                </option>
              ))}
            </select>
            <label className="inline">
              <input type="checkbox" checked={onlyLate} onChange={(e) => setOnlyLate(e.target.checked)} />
              late only
            </label>
            <span className="note">{rows.length} shown</span>
          </div>
          <div className="table-wrap" style={{ maxHeight: 620 }}>
            <table className="grid">
              <thead>
                <tr>
                  <th>Order</th>
                  <th>Material</th>
                  <th>Line</th>
                  <th>Start</th>
                  <th>Packed</th>
                  <th>Due</th>
                  <th className="num">Delivery</th>
                  <th className="num">Throughput</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((o) => (
                  <tr key={o.order_no} title={o.steps.map((st) => `${st.step} ${st.resource} ${fmtTime(st.start)}–${st.end ? fmtTime(st.end) : ""}`).join("\n")}>
                    <td>
                      <i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 2, marginRight: 5,
                        background: productColor(o.product_id, products) }} />
                      {o.order_no}
                      <span className="cell-sub">{o.status}</span>
                    </td>
                    <td>
                      {o.material}
                      <span className="cell-sub">{o.description}</span>
                    </td>
                    <td>{o.line_id ?? "–"}</td>
                    <td>{fmtTime(o.start)}</td>
                    <td>{o.packed ? fmtTime(o.packed) : "–"}</td>
                    <td>{day(o.due)}</td>
                    <td className="num">
                      {o.on_time ? <span className="status ok">on time</span> : <span className="status bad">+{o.late_days} d</span>}
                    </td>
                    <td className="num">{o.throughput_days != null ? `${o.throughput_days} d` : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="panel">
          <h3>By month</h3>
          <p className="note">Batches packed per month and the share packed by the due date.</p>
          <table className="grid" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th>Month</th>
                <th>Produced</th>
                <th className="num">On time</th>
                <th className="num">Throughput</th>
              </tr>
            </thead>
            <tbody>
              {[...r.months].reverse().map((m) => (
                <tr key={m.month}>
                  <td>
                    {MONTH[+m.month.slice(5) - 1]} {m.month.slice(0, 4)}
                  </td>
                  <td>
                    <span className="hbar" style={{ width: `${(m.produced / maxN) * 70}%` }} />
                    <span className="note"> {m.produced}</span>
                  </td>
                  <td className="num">
                    <span className={`status ${m.on_time_share >= 0.9 ? "ok" : m.on_time_share >= 0.7 ? "warn" : "bad"}`}>{pct(m.on_time_share)}</span>
                  </td>
                  <td className="num">{m.throughput_days} d</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

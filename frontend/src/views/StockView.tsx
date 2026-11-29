import { useEffect, useMemo, useState } from "react";
import { api, Scenario, StockReport, StockRow } from "../api";
import { Spark } from "../components/Spark";
import { fmtTime } from "../util";

interface Props {
  scenario: Scenario;
  refresh: number;
  onOpenOrder: (orderNo: string) => void;
  onError: (msg: string) => void;
}

const STATUS: Record<StockRow["status"], [string, string]> = {
  short: ["bad", "✕ short"],
  qc: ["warn", "! needs QC release"],
  lookahead_short: ["warn", "! short in look-ahead"],
  ok: ["ok", "✓ covered"],
};
const KIND: Record<string, string> = {
  DRUG_SUBSTANCE: "drug substance", EXCIPIENT: "excipient", PRIMARY_PACKAGING: "primary packaging",
  SECONDARY_PACKAGING: "secondary packaging", DEVICE: "device",
};
const num = (v: number) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : String(Math.round(v * 100) / 100));
const day = (d?: string | null) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}.` : "–");

/** Component stock against the scheduled orders (firm) and the planned orders after the window (estimate). */
export function StockView({ scenario, refresh, onOpenOrder, onError }: Props) {
  const [r, setR] = useState<StockReport | null>(null);
  const [kind, setKind] = useState("");
  const [onlyIssues, setOnlyIssues] = useState(true);
  useEffect(() => {
    let alive = true;
    api
      .stock(scenario.id)
      .then((x) => alive && setR(x))
      .catch((e) => onError(String(e)));
    return () => {
      alive = false;
    };
  }, [scenario.id, refresh, scenario.now, scenario.data_version, onError]);
  const rows = useMemo(
    () => (r?.components ?? []).filter((c) => (!kind || c.kind === kind) && (!onlyIssues || c.status !== "ok")),
    [r, kind, onlyIssues],
  );
  if (!r) return <div className="empty">Loading…</div>;
  const dayLabels = (n: number) => {
    const start = new Date(r.now.slice(0, 10) + "T00:00");
    return Array.from({ length: n }, (_, i) => {
      const d = new Date(start.getTime() + i * 86400e3);
      return `${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}.`;
    });
  };
  const s = r.summary;

  return (
    <>
      <div className="toolbar">
        <h2>Component stock</h2>
        <span className="note">
          as of {fmtTime(r.now)} · scheduled orders until {day(r.window_end)} (firm), planned orders until {day(r.horizon_end)} (estimate)
        </span>
      </div>
      {!r.scheduled && <div className="banner">No schedule yet: the demand of the scheduled orders is missing.</div>}
      <div className="kpis">
        <div className={`kpi ${s.short ? "bad" : "good"}`}>
          <b>{s.short}</b>
          <span>components short for scheduled orders</span>
        </div>
        <div className={`kpi ${s.qc_dependent ? "bad" : "good"}`}>
          <b>{s.qc_dependent}</b>
          <span>depend on lots still in QC</span>
        </div>
        <div className={`kpi ${s.late_releases ? "bad" : "good"}`}>
          <b>{s.late_releases}</b>
          <span>lot releases less than 24 h before use</span>
        </div>
        <div className={`kpi ${s.expiring_before_use ? "bad" : "good"}`}>
          <b>{s.expiring_before_use}</b>
          <span>lots expiring before their planned use</span>
        </div>
        <div className={`kpi ${s.lookahead_short ? "bad" : ""}`}>
          <b>{s.lookahead_short}</b>
          <span>short in the look-ahead</span>
        </div>
        <div className="kpi">
          <b>{s.blocked_lots}</b>
          <span>blocked lots</span>
        </div>
      </div>

      <div className="panel">
        <h3>Projected balance per component</h3>
        <p className="note" style={{ marginTop: -4 }}>
          Released stock + lots in QC and planned receipts at their expected release − consumption at the start of the step
          that uses it. The line shows the balance per day; below the dashed line the component is short.
        </p>
        <div className="toolbar">
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">All kinds</option>
            {Object.entries(KIND).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
          <label className="inline">
            <input type="checkbox" checked={onlyIssues} onChange={(e) => setOnlyIssues(e.target.checked)} />
            only components that need attention
          </label>
          <span className="note">{rows.length} shown</span>
        </div>
        <div className="table-wrap" style={{ maxHeight: 520 }}>
          <table className="grid" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th>Component</th>
                <th>Status</th>
                <th className="num">Released</th>
                <th className="num">In QC</th>
                <th className="num">Planned</th>
                <th className="num">Need (window)</th>
                <th className="num">Coverage</th>
                <th>Needs QC from</th>
                <th>Short from</th>
                <th>Balance</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.component}>
                  <td title={c.description}>
                    <b>{c.component}</b>
                    <span className="cell-sub">{c.description}</span>
                  </td>
                  <td>
                    <span className={`status ${STATUS[c.status][0]}`}>{STATUS[c.status][1]}</span>
                  </td>
                  <td className="num">
                    {num(c.unrestricted)} <span className="note">{c.uom}</span>
                  </td>
                  <td className="num">{c.quality ? num(c.quality) : "–"}</td>
                  <td className="num">{c.planned ? num(c.planned) : "–"}</td>
                  <td className="num">{c.need_window ? num(c.need_window) : "–"}</td>
                  <td className="num">{c.coverage_days != null ? `${c.coverage_days} d` : "–"}</td>
                  <td>{c.needs_qc_from ? fmtTime(c.needs_qc_from) : "–"}</td>
                  <td style={{ color: c.first_shortage ? "var(--danger)" : undefined }}>{c.first_shortage ? fmtTime(c.first_shortage) : "–"}</td>
                  <td>
                    <Spark values={c.series} labels={dayLabels(c.series.length).map((d) => `${d} · ${c.uom}`)} format={num}
                      width={160} height={32} zero ariaLabel={`Projected balance of ${c.component}`} />
                  </td>
                </tr>
              ))}
              {!rows.length && (
                <tr>
                  <td colSpan={10} className="note">
                    Nothing to show with these filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="split">
        <div className="panel">
          <h3>QC pipeline</h3>
          <p className="note" style={{ marginTop: -4 }}>Lots in quality inspection or still to be received, and when the schedule first needs them.</p>
          <div className="table-wrap" style={{ maxHeight: 380 }}>
            <table className="grid" style={{ width: "100%" }}>
              <thead>
                <tr>
                  <th>Lot</th>
                  <th>Status</th>
                  <th>Expected release</th>
                  <th>First need</th>
                  <th className="num">Slack</th>
                </tr>
              </thead>
              <tbody>
                {r.pipeline.map((p) => (
                  <tr key={p.component + p.lot} className={p.first_order ? "clickrow" : ""} onClick={() => p.first_order && onOpenOrder(p.first_order)}>
                    <td title={p.description}>
                      {p.component} / {p.lot}
                    </td>
                    <td>
                      <span className="status neutral">{p.status === "QUALITY" ? "in QC" : "planned receipt"}</span>
                    </td>
                    <td style={{ color: p.overdue ? "var(--danger)" : undefined }}>
                      {fmtTime(p.release_date)}
                      {p.overdue ? " (overdue)" : ""}
                    </td>
                    <td>{p.first_need ? `${fmtTime(p.first_need)} · ${p.first_order}${p.orders > 1 ? ` +${p.orders - 1}` : ""}` : "–"}</td>
                    <td className="num">
                      {p.slack_h == null ? (
                        "–"
                      ) : (
                        <span className={`status ${p.slack_h < 24 ? "bad" : p.slack_h < 72 ? "warn" : "ok"}`}>{p.slack_h} h</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div>
          <div className="panel">
            <h3>Expiry</h3>
            <p className="note" style={{ marginTop: -4 }}>Lots expiring before their planned use, or within 90 days.</p>
            {r.expiry.length === 0 ? (
              <p className="note">No lot expires within 90 days or before its planned use.</p>
            ) : (
              <div className="table-wrap">
              <table className="grid" style={{ width: "100%" }}>
                <thead>
                  <tr>
                    <th>Lot</th>
                    <th>Expires</th>
                    <th>Planned use after expiry</th>
                  </tr>
                </thead>
                <tbody>
                  {r.expiry.map((e) => (
                    <tr key={e.component + e.lot}>
                      <td>
                        {e.component} / {e.lot} <span className="note">{num(e.qty)}</span>
                      </td>
                      <td>
                        {day(e.expiry)} <span className="note">({e.expired ? "expired" : `${e.days_left} d`})</span>
                      </td>
                      <td>
                        {e.used_after_expiry.length ? (
                          <span className="status bad">✕ {e.used_after_expiry.join(", ")}</span>
                        ) : (
                          <span className="status ok">✓ none</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}
          </div>
</div>
      </div>
      <div className="dash-grid">
          <div className="panel">
            <h3>Drug substance (frozen)</h3>
            <div className="table-wrap">
            <table className="grid" style={{ width: "100%" }}>
              <thead>
                <tr>
                  <th>Product</th>
                  <th className="num">Released</th>
                  <th className="num">In QC</th>
                  <th className="num">Need (window)</th>
                  <th className="num">Coverage</th>
                  <th className="num">Thaws booked</th>
                  <th>Next release</th>
                </tr>
              </thead>
              <tbody>
                {r.drug_substance.map((d) => (
                  <tr key={d.component}>
                    <td title={d.description}>{d.product}</td>
                    <td className="num">
                      {num(d.unrestricted)} <span className="note">{d.uom}</span>
                    </td>
                    <td className="num">{d.quality ? num(d.quality) : "–"}</td>
                    <td className="num">{num(d.need_window)}</td>
                    <td className="num">{d.coverage_days != null ? `${d.coverage_days} d` : "–"}</td>
                    <td className="num">{d.thaws_booked}</td>
                    <td>{d.next_release ? day(d.next_release) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
          <div className="panel">
            <h3>Blocked lots</h3>
            {r.blocked.length === 0 ? (
              <p className="note">None.</p>
            ) : (
              <ul className="reasons">
                {r.blocked.map((b) => (
                  <li key={b.component + b.lot}>
                    {b.component} / {b.lot}: {num(b.qty)} {b.uom}
                  </li>
                ))}
              </ul>
            )}
          </div>
              </div>
    </>
  );
}

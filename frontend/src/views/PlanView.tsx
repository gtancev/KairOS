import { useEffect, useMemo, useState } from "react";
import { api, ApiError, Job, Scenario, TacticalResult } from "../api";
import { ago, FORMAT_COLORS, heat, monthLabel, pct } from "../util";

interface Props {
  scenario: Scenario;
  jobs: Job[];
  refresh: number;
  onJob: (j: Job) => void;
  onOpenMonth: (m: string) => void;
  onError: (msg: string) => void;
  onScenario: () => void;
}

export function PlanView({ scenario, jobs, refresh, onJob, onOpenMonth, onError, onScenario }: Props) {
  const [res, setRes] = useState<TacticalResult | null>(null);
  const [missing, setMissing] = useState(false);
  const [timeLimit, setTimeLimit] = useState(60);
  const [sel, setSel] = useState<string | null>(null);
  const [desc, setDesc] = useState<Record<string, string>>({});

  useEffect(() => {
    let alive = true;
    api
      .tactical(scenario.id)
      .then((r) => alive && (setRes(r), setMissing(false)))
      .catch((e) => {
        if (!alive) return;
        setRes(null);
        if (e instanceof ApiError && e.status === 404) setMissing(true);
        else onError(String(e));
      });
    api.table(scenario.id, "materials").then((t) => {
      if (alive) setDesc(Object.fromEntries(t.rows.map((r) => [r.material, r.description])));
    });
    return () => {
      alive = false;
    };
  }, [scenario.id, refresh, onError]);

  const tacJobs = jobs.filter((j) => j.kind === "tactical");
  const running = tacJobs.some((j) => j.status === "queued" || j.status === "running");
  const lastFailed = tacJobs[0]?.status === "failed" ? tacJobs[0] : null;
  const stale = res && res.data_version < scenario.data_version;

  const solve = async () => {
    try {
      onJob(await api.solveTactical(scenario.id, timeLimit));
    } catch (e) {
      onError(String(e));
    }
  };

  const view = useMemo(() => {
    if (!res) return null;
    const u: Record<string, Record<string, number>> = {};
    for (const r of res.utilization) (u[r.resource] ??= {})[r.month] = r.utilization;
    const ev: Record<string, Record<string, string>> = {};
    for (const r of res.utilization) if (r.events) (ev[r.resource] ??= {})[r.month] = r.events;
    const byFmt: Record<string, Record<string, number>> = {};
    const total: Record<string, number> = {};
    for (const p of res.plan) {
      (byFmt[p.format] ??= {})[p.month] = (byFmt[p.format][p.month] ?? 0) + p.batches;
      total[p.month] = (total[p.month] ?? 0) + p.batches;
    }
    const peak = (r: string) => Math.max(0, ...Object.values(u[r] ?? {}));
    const avg = (r: string) => {
      const v = Object.values(u[r] ?? {});
      return v.length ? v.reduce((a, b) => a + b, 0) / v.length : 0;
    };
    const sum = Object.values(total).reduce((a, b) => a + b, 0);
    const backlog = res.per_month.reduce((a, m) => a + m.backlog_batches, 0);
    const ss = res.per_month.reduce((a, m) => a + m.ss_shortfall_batches, 0);
    return { u, ev, byFmt, total, peak, avg, sum, backlog, ss };
  }, [res]);

  return (
    <>
      <div className="toolbar">
        <h2>Tactical plan</h2>
        {res && (
          <span className="note">
            {res.months[0]} – {res.months[res.months.length - 1]}
            {scenario.history?.length ? ` · ${scenario.history.length} month(s) closed` : ""}
          </span>
        )}
        {res && (stale ? <span className="badge">data changed since this plan – re-plan</span> : <span className="badge ok">solved {ago(res.solved_at)}</span>)}
        <div className="spacer" />
        <label className="inline">
          Solver time
          <select value={timeLimit} onChange={(e) => setTimeLimit(+e.target.value)}>
            {[30, 60, 120, 300].map((t) => (
              <option key={t} value={t}>
                {t}s
              </option>
            ))}
          </select>
        </label>
        {res && (
          <button
            className="btn"
            disabled={running}
            title="Close the first month and move the 24-month window forward"
            onClick={async () => {
              const first = res.months[0];
              if (
                !window.confirm(
                  `Advance the planning window: close ${first}?\n\n` +
                    `• its batches count as produced and go into stock\n` +
                    `• the components they used are taken off the lots\n` +
                    `• ${first} leaves the horizon and a new last month is added (demand: same month a year earlier +3 %)\n` +
                    `• the plan is recomputed; the next month follows its process orders (frozen), the two after change reluctantly`,
                )
              )
                return;
              try {
                const r = await api.roll(scenario.id);
                onJob(r.job);
                onScenario();
              } catch (e) {
                onError(String(e));
              }
            }}
          >
            Advance to next month ›
          </button>
        )}
        <button className="btn primary" onClick={solve} disabled={running}>
          {running ? "Planning…" : `Plan ${res?.months.length ?? 24} months`}
        </button>
      </div>
      {lastFailed && <div className="banner error">Last planning run failed: {lastFailed.error}</div>}
      {res?.warnings && res.warnings.length > 0 && (
        <div className="banner">
          <b>Media fill (APS) interval</b>
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
            {res.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {missing && !running && <div className="empty">No tactical plan for this scenario yet. Start one with the button above.</div>}
      {missing && running && <div className="empty">Planning the next {24} months… this takes up to {timeLimit} seconds.</div>}
      {res && view && (
        <>
          <div className="kpis">
            <div className="kpi">
              <b>{view.sum}</b>
              <span>
                batches over {res.months.length} months ({(view.sum / res.months.length).toFixed(1)}/month)
              </span>
            </div>
            <div className={`kpi ${view.backlog > 0.05 ? "bad" : "good"}`}>
              <b>{view.backlog.toFixed(1)}</b>
              <span>batch-months of backlog</span>
            </div>
            <div className={`kpi ${view.ss > 0.05 ? "bad" : ""}`}>
              <b>{view.ss.toFixed(1)}</b>
              <span>batch-months below safety stock</span>
            </div>
            <div className="kpi">
              <b>
                {pct(view.avg("LYO"))} / {pct(view.peak("LYO"))}
              </b>
              <span>freeze dryers avg / peak</span>
            </div>
            <div className="kpi">
              <b>
                {pct(view.avg("THAW"))} / {pct(view.peak("THAW"))}
              </b>
              <span>thaw units avg / peak</span>
            </div>
            <div className="kpi">
              <b>{res.status === "OPTIMAL" ? "Optimal" : "Good"}</b>
              <span>{res.status === "OPTIMAL" ? "proven optimal plan" : "best plan found in time limit"}</span>
            </div>
          </div>

          <div className="split">
            <div>
              <div className="panel">
                <h3>Capacity utilisation per resource and month</h3>
                <p className="note">
                  A corner mark ◤ means maintenance or a media fill reduces capacity that month (details on hover).
                  Load ÷ available hours after maintenance and shutdowns. Orange cells are near the planning limit of
                  the resource (shown on hover). Click a month to see its batches.
                </p>
                <div className="scroll">
                  <table className="grid heat">
                    <thead>
                      <tr>
                        <th></th>
                        {res.months.map((m) => (
                          <th key={m} className={`month ${sel === m ? "sel" : ""}`} onClick={() => setSel(m)}>
                            {monthLabel(m)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {res.resources.map((r) => (
                        <tr key={r.id}>
                          <td className="label">{r.label}</td>
                          {res.months.map((m) => {
                            const v = view.u[r.id]?.[m] ?? 0;
                            const ev = view.ev;
                            const c = heat(v, r.limit);
                            return (
                              <td
                                key={m}
                                className={`${sel === m ? "sel" : ""} ${/maintenance|media fill/.test(ev[r.id]?.[m] ?? "") ? "has-event" : ""}`}
                                style={{ background: c.bg, color: c.fg, cursor: "pointer" }}
                                title={`${r.label} ${m}: ${pct(v, 1)} (planning limit ${pct(r.limit)})${ev[r.id]?.[m] ? `\nCapacity reduced by: ${ev[r.id][m]}` : ""}`}
                                onClick={() => setSel(m)}
                              >
                                {Math.round(v * 100)}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                      {(["VIAL", "LYO", "PFS"] as const).map((f) => (
                        <tr key={f}>
                          <td className="label">
                            <span className="legend" style={{ margin: 0, display: "inline" }}>
                              <i style={{ background: FORMAT_COLORS[f] }} />
                            </span>
                            Batches {f}
                          </td>
                          {res.months.map((m) => (
                            <td key={m}>{view.byFmt[f]?.[m] ?? 0}</td>
                          ))}
                        </tr>
                      ))}
                      <tr>
                        <td className="label">
                          <b>Batches total</b>
                        </td>
                        {res.months.map((m) => (
                          <td key={m}>
                            <b>{view.total[m] ?? 0}</b>
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="label">Backlog (batches)</td>
                        {res.per_month.map((m) => (
                          <td key={m.month} style={{ color: m.backlog_batches > 0.05 ? "var(--danger)" : "var(--muted)" }}>
                            {m.backlog_batches > 0.05 ? m.backlog_batches.toFixed(1) : "–"}
                          </td>
                        ))}
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
              <div className="panel">
                <h3>Batches per month by format</h3>
                <div className="legend">
                  {Object.entries(FORMAT_COLORS).map(([f, c]) => (
                    <span key={f}>
                      <i style={{ background: c }} />
                      {f}
                    </span>
                  ))}
                </div>
                <Bars months={res.months} byFmt={view.byFmt} onPick={setSel} />
              </div>
            </div>
            <MonthDetail res={res} month={sel} desc={desc} onOpen={onOpenMonth} done={scenario.results.operational} />
          </div>
        </>
      )}
    </>
  );
}

function Bars({ months, byFmt, onPick }: { months: string[]; byFmt: Record<string, Record<string, number>>; onPick: (m: string) => void }) {
  const W = 1000,
    H = 200,
    left = 30,
    bottom = 22;
  const totals = months.map((m) => ["VIAL", "LYO", "PFS"].reduce((a, f) => a + (byFmt[f]?.[m] ?? 0), 0));
  const vmax = Math.max(10, ...totals);
  const sc = (H - bottom - 8) / vmax;
  const bw = (W - left) / months.length;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Batches per month by format">
      {Array.from({ length: Math.floor(vmax / 10) + 1 }, (_, i) => i * 10).map((g) => (
        <g key={g}>
          <line x1={left} x2={W} y1={H - bottom - g * sc} y2={H - bottom - g * sc} stroke="var(--grid)" />
          <text x={left - 6} y={H - bottom - g * sc + 4} textAnchor="end" fontSize="10" fill="var(--muted)">
            {g}
          </text>
        </g>
      ))}
      {months.map((m, i) => {
        let y = H - bottom;
        return (
          <g key={m} onClick={() => onPick(m)} style={{ cursor: "pointer" }}>
            {(["VIAL", "LYO", "PFS"] as const).map((f) => {
              const n = byFmt[f]?.[m] ?? 0;
              const h = n * sc;
              y -= h;
              return n ? (
                <rect key={f} x={left + i * bw + 3} y={y} width={bw - 6} height={h} fill={FORMAT_COLORS[f]}>
                  <title>{`${m} ${f}: ${n}`}</title>
                </rect>
              ) : null;
            })}
            <text x={left + i * bw + bw / 2} y={H - 6} textAnchor="middle" fontSize="10" fill="var(--muted)">
              {monthLabel(m)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function MonthDetail({
  res,
  month,
  desc,
  onOpen,
  done,
}: {
  res: TacticalResult;
  month: string | null;
  desc: Record<string, string>;
  onOpen: (m: string) => void;
  done: string[];
}) {
  if (!month)
    return (
      <div className="panel">
        <h3>Month detail</h3>
        <p className="note">Click a month in the heatmap or chart to see its batches by line.</p>
      </div>
    );
  const rows = res.plan.filter((p) => p.month === month);
  const lines = [...new Set(rows.map((r) => r.line_id))].sort();
  const pm = res.per_month.find((p) => p.month === month);
  return (
    <div className="panel">
      <h3>{month}</h3>
      <dl className="kv" style={{ marginBottom: 12 }}>
        <dt>Batches</dt>
        <dd>{rows.reduce((a, r) => a + r.batches, 0)}</dd>
        <dt>Demand</dt>
        <dd>{pm?.demand_batches.toFixed(1)} batch-equivalents</dd>
        <dt>Stock at month end</dt>
        <dd>{pm?.inventory_batches.toFixed(1)} batch-equivalents</dd>
      </dl>
      {(() => {
        const lim = (res.binding_materials ?? []).filter((x) => x.month === month);
        const ev = res.utilization.filter((u) => u.month === month && u.events && /maintenance|media fill|requalification/.test(u.events));
        return (
          <>
            {lim.length > 0 && (
              <div className="banner" style={{ fontSize: 12 }}>
                Limited by component supply: {lim.map((x) => x.component).join(", ")}
              </div>
            )}
            {ev.length > 0 && (
              <div className="note" style={{ marginBottom: 10 }}>
                {ev.map((u) => (
                  <div key={u.resource}>
                    <b>{u.resource}</b>: {u.events}
                  </div>
                ))}
              </div>
            )}
          </>
        );
      })()}
      <button className="btn primary" style={{ width: "100%", marginBottom: 12 }} onClick={() => onOpen(month)}>
        {done.includes(month) ? "Open schedule" : "Schedule this month"} →
      </button>
      {lines.map((l) => (
        <div key={l} style={{ marginBottom: 10 }}>
          <div className="note" style={{ fontWeight: 600 }}>
            Line {l} · {rows.filter((r) => r.line_id === l).reduce((a, r) => a + r.batches, 0)} batches
          </div>
          <table className="grid" style={{ width: "100%" }}>
            <tbody>
              {rows
                .filter((r) => r.line_id === l)
                .map((r) => (
                  <tr key={r.material}>
                    <td>
                      <span className="legend" style={{ margin: 0, display: "inline" }}>
                        <i style={{ background: FORMAT_COLORS[r.format] }} />
                      </span>
                      {r.material}
                    </td>
                    <td style={{ whiteSpace: "normal" }}>{desc[r.material] ?? r.product_id}</td>
                    <td className="num">{r.batches}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

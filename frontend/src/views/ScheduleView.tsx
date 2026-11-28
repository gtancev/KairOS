import { useEffect, useState } from "react";
import { api, ApiError, Job, OperationalResult, Scenario, TacticalResult } from "../api";
import { Gantt } from "../components/Gantt";
import { ago, fmtTime, heat, monthLabel, pct, productColor } from "../util";

interface Props {
  scenario: Scenario;
  jobs: Job[];
  refresh: number;
  month: string | null;
  setMonth: (m: string) => void;
  onJob: (j: Job) => void;
  onError: (msg: string) => void;
}

export function ScheduleView({ scenario, jobs, refresh, month, setMonth, onJob, onError }: Props) {
  const [tac, setTac] = useState<TacticalResult | null>(null);
  const [res, setRes] = useState<OperationalResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [timeLimit, setTimeLimit] = useState(30);
  const [fixLines, setFixLines] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    api
      .tactical(scenario.id)
      .then(setTac)
      .catch(() => setTac(null));
  }, [scenario.id, refresh]);

  const months = tac?.months ?? [];
  const m = month && months.includes(month) ? month : months[0] ?? null;

  useEffect(() => {
    if (!m) return;
    let alive = true;
    setLoading(true);
    api
      .operational(scenario.id, m)
      .then((r) => alive && setRes(r))
      .catch((e) => {
        if (!alive) return;
        setRes(null);
        if (!(e instanceof ApiError && e.status === 404)) onError(String(e));
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [scenario.id, m, refresh, onError]);

  useEffect(() => setSelected(null), [res]);

  const opJobs = jobs.filter((j) => j.kind === "operational" && j.params.month === m);
  const running = opJobs.some((j) => j.status === "queued" || j.status === "running");
  const lastFailed = opJobs[0]?.status === "failed" ? opJobs[0] : null;
  const planned = tac && m ? tac.plan.filter((p) => p.month === m).reduce((a, p) => a + p.batches, 0) : 0;
  const stale = res && (res.data_version < scenario.data_version || (tac && res.solved_at < tac.solved_at));

  const solve = async () => {
    if (!m) return;
    try {
      onJob(await api.solveOperational(scenario.id, m, timeLimit, fixLines));
    } catch (e) {
      onError(String(e));
    }
  };

  if (!tac)
    return <div className="empty">No tactical plan yet. Create one on the “Tactical plan” tab: the schedule takes its batches from it.</div>;

  const products = res ? Object.keys(res.products).sort() : [];
  const late = res ? res.batches.filter((b) => b.late).length : 0;
  const sel = res?.batches.find((b) => b.batch_id === selected) ?? null;

  return (
    <>
      <div className="toolbar">
        <h2>Schedule</h2>
        <select value={m ?? ""} onChange={(e) => setMonth(e.target.value)}>
          {months.map((x) => (
            <option key={x} value={x}>
              {x} {scenario.results.operational.includes(x) ? "✓" : ""}
            </option>
          ))}
        </select>
        <span className="note">{planned} batches planned</span>
        {res && (stale ? <span className="badge">plan or data changed – reschedule</span> : <span className="badge ok">solved {ago(res.solved_at)}</span>)}
        <div className="spacer" />
        <label className="inline" title="Keep the line chosen by the tactical plan instead of letting the scheduler pick">
          <input type="checkbox" checked={fixLines} onChange={(e) => setFixLines(e.target.checked)} />
          keep tactical lines
        </label>
        <label className="inline">
          Solver time
          <select value={timeLimit} onChange={(e) => setTimeLimit(+e.target.value)}>
            {[15, 30, 60, 120, 300].map((t) => (
              <option key={t} value={t}>
                {t}s
              </option>
            ))}
          </select>
        </label>
        <button className="btn primary" onClick={solve} disabled={running || !planned}>
          {running ? "Scheduling…" : `Schedule ${m ? monthLabel(m) : ""}`}
        </button>
      </div>
      {lastFailed && <div className="banner error">Last scheduling run failed: {lastFailed.error}</div>}
      {!res && !loading && (
        <div className="empty">
          {running ? `Scheduling ${planned} batches… up to ${timeLimit} seconds.` : `No schedule for ${m} yet. Start one with the button above.`}
        </div>
      )}
      {res && (
        <>
          <div className="kpis">
            <div className="kpi">
              <b>{res.batches.length}</b>
              <span>batches in {res.month}</span>
            </div>
            <div className="kpi">
              <b>{res.makespan_days.toFixed(1)} d</b>
              <span>month start → last inspection ({fmtTime(res.makespan)})</span>
            </div>
            <div className="kpi">
              <b>{pct(res.pool_utilization.LYO ?? 0)}</b>
              <span>freeze dryer utilisation</span>
            </div>
            <div className="kpi">
              <b>{pct(res.pool_utilization.THAW ?? 0)}</b>
              <span>thaw unit utilisation</span>
            </div>
            <div className="kpi">
              <b>{pct(res.pool_utilization.LINE ?? 0)}</b>
              <span>filling line occupancy</span>
            </div>
            <div className={`kpi ${late ? "bad" : "good"}`}>
              <b>{late}</b>
              <span>batches filled after month end</span>
            </div>
            <div className={`kpi ${res.violations.length ? "bad" : "good"}`}>
              <b>{res.violations.length ? res.violations.length : "OK"}</b>
              <span>independent rule check</span>
            </div>
          </div>
          {res.violations.length > 0 && (
            <div className="panel">
              <h3>Rule violations</h3>
              <ul className="violations">
                {res.violations.map((v) => (
                  <li key={v}>{v}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="panel">
            <div className="legend">
              {products.map((p) => (
                <span key={p}>
                  <i style={{ background: productColor(p, products) }} />
                  {p} {res.products[p]}
                </span>
              ))}
              <span>
                <i style={{ background: "#b5b5b8" }} />
                cleaning + sterilisation
              </span>
              <span>
                <i style={{ background: "#55555a" }} />
                extended cleaning
              </span>
              <span>
                <i style={{ background: "rgba(225,87,89,.3)" }} />
                downtime
              </span>
              <span>
                <i style={{ background: "var(--danger)", width: 2 }} />
                month end
              </span>
            </div>
            <p className="note">
              Drag to pan, Ctrl + scroll to zoom, click a bar to highlight the whole batch. Light bars on vessels: vessel
              held until the fill ends and it is cleaned.
            </p>
            <Gantt res={res} selected={selected} onSelect={setSelected} />
          </div>
          <div className="split">
            <div className="panel">
              <h3>Batches</h3>
              <div className="table-wrap">
                <table className="grid" style={{ width: "100%" }}>
                  <thead>
                    <tr>
                      <th>Batch</th>
                      <th>Material</th>
                      <th>Description</th>
                      <th>Line</th>
                      <th>Fill end</th>
                      <th>Inspected</th>
                    </tr>
                  </thead>
                  <tbody>
                    {res.batches.map((b) => (
                      <tr
                        key={b.batch_id}
                        onClick={() => setSelected(b.batch_id)}
                        style={{ cursor: "pointer", background: b.batch_id === selected ? "var(--hover)" : undefined }}
                      >
                        <td>
                          <span className="legend" style={{ margin: 0, display: "inline" }}>
                            <i style={{ background: productColor(b.product_id, products) }} />
                          </span>
                          {b.batch_id}
                        </td>
                        <td>{b.material}</td>
                        <td>{b.description}</td>
                        <td>
                          {b.line_id}
                          {b.line_id !== b.planned_line && <span className="note"> (plan: {b.planned_line})</span>}
                        </td>
                        <td style={{ color: b.late ? "var(--danger)" : undefined }}>{fmtTime(b.fill_end)}</td>
                        <td>{fmtTime(b.done)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div>
              <div className="panel">
                <h3>{sel ? `Batch ${sel.batch_id}` : "Batch detail"}</h3>
                {sel ? (
                  <>
                    <p className="note" style={{ marginTop: 0 }}>
                      {sel.material} · {sel.description}
                    </p>
                    <table className="grid" style={{ width: "100%" }}>
                      <tbody>
                        {sel.steps.map((s) => (
                          <tr key={s.step}>
                            <td>{s.step}</td>
                            <td>{s.resource}</td>
                            <td className="num">{fmtTime(s.start)}</td>
                            <td className="num">{fmtTime(s.end)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </>
                ) : (
                  <p className="note">Click a bar in the chart or a row in the table.</p>
                )}
              </div>
              <div className="panel">
                <h3>Utilisation (month start → last inspection)</h3>
                <table className="grid" style={{ width: "100%" }}>
                  <thead>
                    <tr>
                      <th>Resource</th>
                      <th className="num">Busy h</th>
                      <th className="num">Avail. h</th>
                      <th className="num">Util.</th>
                    </tr>
                  </thead>
                  <tbody>
                    {res.utilization.map((u) => {
                      const c = heat(u.utilization, 0.9);
                      return (
                        <tr key={u.resource}>
                          <td>
                            {u.resource} <span className="note">{u.pool}</span>
                          </td>
                          <td className="num">{u.busy_h}</td>
                          <td className="num">{u.avail_h}</td>
                          <td className="num" style={{ background: c.bg, color: c.fg }}>
                            {pct(u.utilization)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <p className="note">Solver: {res.status === "OPTIMAL" ? "proven optimal" : "best found"} in {res.solve_time_s.toFixed(0)}s.</p>
              </div>
            </div>
          </div>
        </>
      )}
    </>
  );
}

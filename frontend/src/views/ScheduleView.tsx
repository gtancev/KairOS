import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, Batch, Incident, Job, OperationalResult, OrderChange, OrdersDoc, Scenario, TacticalResult } from "../api";
import { RollBar } from "../components/RollBar";
import { ContextMenu } from "../components/ContextMenu";
import { Gantt } from "../components/Gantt";
import { OrderPanel } from "../components/OrderPanel";
import { ago, fmtTime, heat, monthLabel, pct, productColor } from "../util";

interface Props {
  scenario: Scenario;
  jobs: Job[];
  refresh: number;
  month: string | null;
  setMonth: (m: string) => void;
  onJob: (j: Job) => void;
  onError: (msg: string) => void;
  onScenario: () => void;
}

export function ScheduleView({ scenario, jobs, refresh, month, setMonth, onJob, onError, onScenario }: Props) {
  const [tac, setTac] = useState<TacticalResult | null>(null);
  const [res, setRes] = useState<OperationalResult | null>(null);
  const [doc, setDoc] = useState<OrdersDoc | null>(null);
  const [loading, setLoading] = useState(false);
  const [timeLimit, setTimeLimit] = useState(30);
  const [fixLines, setFixLines] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [menu, setMenu] = useState<{ b: Batch; x: number; y: number } | null>(null);
  const [published, setPublished] = useState<OperationalResult | null>(null);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [pubTick, setPubTick] = useState(0);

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
    const quiet404 = (e: unknown) => {
      if (!(e instanceof ApiError && e.status === 404)) onError(String(e));
      return null;
    };
    Promise.all([
      api.operational(scenario.id, m).catch(quiet404),
      api.orders(scenario.id, m).catch(quiet404),
      api.published(scenario.id, m).catch(quiet404),
      api.incidents(scenario.id).catch(() => [] as Incident[]),
    ])
      .then(([r, d, p, inc]) => {
        if (!alive) return;
        setRes(r);
        setDoc(d);
        setPublished(p);
        setIncidents(inc);
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [scenario.id, m, refresh, onError, pubTick]);

  useEffect(() => setMenu(null), [res]);

  const opJobs = jobs.filter((j) => j.kind === "operational" && j.params.month === m);
  const running = opJobs.some((j) => j.status === "queued" || j.status === "running");
  const lastFailed = opJobs[0]?.status === "failed" ? opJobs[0] : null;
  const planned = tac && m ? tac.plan.filter((p) => p.month === m).reduce((a, p) => a + p.batches, 0) : 0;
  const stale = res && (res.data_version < scenario.data_version || (tac && res.solved_at < tac.solved_at && !doc));
  const orders = useMemo(() => Object.fromEntries((doc?.orders ?? []).map((o) => [o.order_no, o])), [doc]);
  const constrainedCount = (doc?.orders ?? []).filter((o) => o.pin_line || o.pin_fill_start || o.not_before).length;

  const solve = async (warm: boolean) => {
    if (!m) return;
    try {
      onJob(await api.solveOperational(scenario.id, m, timeLimit, fixLines, warm));
    } catch (e) {
      onError(String(e));
    }
  };
  const change = useCallback(
    async (orderNo: string, c: OrderChange) => {
      if (!m) return;
      try {
        setDoc(await api.changeOrder(scenario.id, m, orderNo, c));
      } catch (e) {
        onError(String(e));
      }
    },
    [scenario.id, m, onError],
  );
  const recreate = async () => {
    if (!m || !window.confirm(`Recreate the process orders of ${m} from the tactical plan? Planner constraints on the current orders are lost.`)) return;
    try {
      setDoc(await api.recreateOrders(scenario.id, m));
    } catch (e) {
      onError(String(e));
    }
  };

  if (!tac)
    return <div className="empty">No tactical plan yet. Create one on the “Tactical plan” tab: the schedule takes its batches from it.</div>;

  const products = res ? Object.keys(res.products).sort() : [];
  const late = res ? res.batches.filter((b) => b.late).length : 0;
  const matBound = res ? res.batches.filter((b) => b.material_bound).length : 0;
  const sel = res?.batches.find((b) => b.order_no === selected) ?? null;
  const lastPacked = res ? res.batches.reduce((a, b) => (b.packed > a ? b.packed : a), "") : "";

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
        <span className="note">
          {doc ? `${doc.orders.length} process orders` : `${planned} batches planned`}
          {doc && doc.orders.length !== planned && (
            <>
              {" "}
              (plan now: {planned}){" "}
              <button className="btn small" onClick={recreate}>
                Recreate from plan
              </button>
            </>
          )}
        </span>
        {res && (stale ? <span className="badge">data changed – reschedule</span> : <span className="badge ok">solved {ago(res.solved_at)}</span>)}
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
        {res && (
          <button className="btn" onClick={() => solve(false)} disabled={running} title="Ignore the current schedule and start from scratch">
            From scratch
          </button>
        )}
        <button className="btn primary" onClick={() => solve(true)} disabled={running || !planned}>
          {running ? "Scheduling…" : res ? "Re-optimise" : `Schedule ${m ? monthLabel(m) : ""}`}
        </button>
      </div>
      {lastFailed && <div className="banner error">Last scheduling run failed: {lastFailed.error}</div>}
      {m && (
        <RollBar
          scenario={scenario}
          month={m}
          res={res}
          published={published}
          incidents={incidents}
          onScenario={onScenario}
          onIncidents={setIncidents}
          onPublished={() => setPubTick((t) => t + 1)}
          onError={onError}
        />
      )}
      {res && !running && !doc?.changed && (res.now ?? null) !== (scenario.now ?? null) && (
        <div className="banner">
          Planning time changed to {fmtTime(scenario.now ?? "")}: steps before it are executed.{" "}
          <button className="btn small primary" onClick={() => solve(true)}>
            Re-optimise now
          </button>
        </div>
      )}
      {res && !running && JSON.stringify((res.incidents ?? []).map((i) => [i.id, i.end])) !== JSON.stringify(incidents.map((i) => [i.id, i.end])) && (
        <div className="banner">
          Incidents changed since the last schedule.{" "}
          <button className="btn small primary" onClick={() => solve(true)}>
            Repair the plan now
          </button>
        </div>
      )}
      {res && doc?.changed && !running && (
        <div className="banner">
          Planner changes not applied yet{constrainedCount ? ` · ${constrainedCount} order(s) with constraints` : ""}.{" "}
          <button className="btn small primary" onClick={() => solve(true)}>
            Re-optimise now
          </button>
        </div>
      )}
      {res && res.notes.some((n) => n.startsWith("⚠")) && (
        <div className="banner error">
          {res.notes
            .filter((n) => n.startsWith("⚠"))
            .map((n) => (
              <div key={n}>{n}</div>
            ))}
        </div>
      )}
      {res && res.pins_missed.length > 0 && (
        <div className="banner">
          Not every pin could be met: {res.pins_missed.map((p) => `${p.order_no} wanted ${fmtTime(p.wanted)}, got ${fmtTime(p.got)}`).join("; ")}
        </div>
      )}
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
              <span>process orders scheduled</span>
            </div>
            <div className="kpi">
              <b>{fmtTime(lastPacked).slice(0, 6)}</b>
              <span>last order packed ({res.makespan_days.toFixed(1)} days)</span>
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
              <b>{res.changeovers}</b>
              <span>
                container changeovers ({res.changeover_h.filling} h line / {res.changeover_h.inspection} h inspection)
              </span>
            </div>
            <div className={`kpi ${matBound ? "bad" : ""}`}>
              <b>{matBound}</b>
              <span>orders waiting for material release</span>
            </div>
            <div className={`kpi ${late ? "bad" : "good"}`}>
              <b>{late}</b>
              <span>filled after month end</span>
            </div>
            <div className={`kpi ${res.violations.length || res.unscheduled.length ? "bad" : "good"}`}>
              <b>{res.violations.length || res.unscheduled.length ? res.violations.length + res.unscheduled.length : "OK"}</b>
              <span>rule check{res.unscheduled.length ? " / unscheduled" : ""}</span>
            </div>
          </div>
          {res.unscheduled.length > 0 && (
            <div className="panel">
              <h3>Orders that cannot be scheduled</h3>
              <ul className="violations">
                {res.unscheduled.map((u) => (
                  <li key={u.order_no}>
                    {u.order_no} ({u.material}): {u.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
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
              <span style={{ color: "var(--fg)" }}>Product (colour):</span>
              {products.map((p) => (
                <span key={p}>
                  <i style={{ background: productColor(p, products) }} />
                  {res.products[p]}
                </span>
              ))}
              <span>
                <i style={{ background: "#b5b5b8" }} />
                cleaning
              </span>
              <span>
                <i style={{ background: "#55555a" }} />
                extended cleaning
              </span>
              <span>
                <i style={{ background: "#c08a1e" }} />
                container changeover
              </span>
              <span>
                <i style={{ background: "rgba(225,87,89,.3)" }} />
                shutdown
              </span>
              <span>
                <i style={{ background: "rgba(120,120,128,.35)" }} />
                maintenance
              </span>
              <span>
                <i style={{ background: "rgba(124,77,191,.45)" }} />
                media fill (APS)
              </span>
              <span>
                <i style={{ background: "#e8862a", width: 3 }} />
                waited for material
              </span>
              <span>📌 pinned</span>
            </div>
            <p className="note">
              <b>Drag</b> a filling bar to another time or line to pin it · <b>right-click</b> any bar for actions · then{" "}
              <b>Re-optimise</b>: the rest of the plan is rebuilt around your decisions. Ctrl + scroll zooms.
            </p>
            <Gantt
              res={res}
              orders={orders}
              selected={selected}
              onSelect={setSelected}
              onContextMenu={(b, x, y) => setMenu({ b, x, y })}
              onDrop={(b, line, start) => change(b.order_no, { pin_line: line, pin_fill_start: start, not_before: null })}
            />
          </div>
          <div className="split">
            <div className="panel">
              <h3>Process orders</h3>
              {(doc?.orders ?? []).some((o) => o.status === "cancelled") && (
                <p className="note" style={{ marginTop: -4 }}>
                  Cancelled:{" "}
                  {(doc?.orders ?? [])
                    .filter((o) => o.status === "cancelled")
                    .map((o) => {
                      const rep = doc?.orders.find((x) => x.replaces === o.order_no);
                      return `${o.order_no} (${o.reject_reason ?? "rejected"})${rep ? ` → replaced by ${rep.order_no}` : ""}`;
                    })
                    .join(" · ")}
                </p>
              )}
              <div className="table-wrap">
                <table className="grid" style={{ width: "100%" }}>
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>Material</th>
                      <th>Description</th>
                      <th>Container</th>
                      <th>Line</th>
                      <th>Fill start</th>
                      <th>Packed</th>
                      <th>QA release</th>
                      <th>Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {res.batches.map((b) => {
                      const o = orders[b.order_no];
                      return (
                        <tr
                          key={b.order_no}
                          onClick={() => setSelected(b.order_no)}
                          onContextMenu={(e) => {
                            e.preventDefault();
                            setSelected(b.order_no);
                            setMenu({ b, x: e.clientX, y: e.clientY });
                          }}
                          style={{ cursor: "pointer", background: b.order_no === selected ? "var(--hover)" : undefined }}
                        >
                          <td>
                            <span className="legend" style={{ margin: 0, display: "inline" }}>
                              <i style={{ background: productColor(b.product_id, products) }} />
                            </span>
                            {b.order_no}
                          </td>
                          <td>{b.material}</td>
                          <td>{b.description}</td>
                          <td>{b.container}</td>
                          <td>{b.line_id}</td>
                          <td style={{ color: b.late ? "var(--danger)" : undefined }}>{fmtTime(b.fill_start)}</td>
                          <td>{fmtTime(b.packed)}</td>
                          <td>{fmtTime(b.qa_release)}</td>
                          <td className="chipline">
                            {o?.pin_fill_start && <span className="pill pin">📌</span>}
                            {o?.pin_line && !o.pin_fill_start && <span className="pill pin">{o.pin_line}</span>}
                            {o?.not_before && <span className="pill pin">≥ {fmtTime(o.not_before).slice(0, 6)}</span>}
                            {b.material_bound && <span className="pill warn">material</span>}
                            {b.frozen && <span className="pill" title="frozen zone">🔒</span>}
                            {b.affected && <span className="pill warn" title="hit by an incident or hold">affected</span>}
                            {b.hold_until && b.hold_until > (res.now ?? "") && (
                              <span className="pill warn">hold ≥ {fmtTime(b.hold_until).slice(0, 6)}</span>
                            )}
                            {b.executed ? <span className="pill" title="steps started before now">{b.executed} done</span> : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
            <div>
              <OrderPanel batch={sel} order={sel ? orders[sel.order_no] : undefined} onChange={(c) => sel && change(sel.order_no, c)} />
              <div className="panel">
                <h3>Utilisation (month start → last packed)</h3>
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
                <p className="note">
                  Solver: {res.status === "OPTIMAL" ? "proven optimal" : "best found"} in {res.solve_time_s.toFixed(0)}s
                  {res.notes.length ? ` · ${res.notes.join(" · ")}` : ""}. Material policy: {res.material_policy}.
                </p>
              </div>
            </div>
          </div>
          {menu && (
            <ContextMenu
              batch={menu.b}
              order={orders[menu.b.order_no]}
              res={res}
              x={menu.x}
              y={menu.y}
              busy={running}
              onClose={() => setMenu(null)}
              onChange={(c) => change(menu.b.order_no, c)}
              onDetails={() => {
                setSelected(menu.b.order_no);
                document.querySelector(".split")?.scrollIntoView({ behavior: "smooth" });
              }}
              onReoptimise={() => solve(true)}
              now={scenario.now}
              onReject={async (reason) => {
                if (!m) return;
                try {
                  setDoc(await api.rejectOrder(scenario.id, m, menu.b.order_no, reason));
                } catch (e) {
                  onError(String(e));
                }
              }}
            />
          )}
        </>
      )}
    </>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, Batch, HistoryOrder, Incident, Job, OperationalResult, OrderChange, OrdersDoc, Scenario } from "../api";
import { RollBar } from "../components/RollBar";
import { ContextMenu } from "../components/ContextMenu";
import { Gantt } from "../components/Gantt";
import { OrderPanel } from "../components/OrderPanel";
import { ago, fmtTime, heat, pct, productColor } from "../util";

const fmtDay = (d?: string | null) => (d ? `${d.slice(8, 10)}.${d.slice(5, 7)}.` : "–");

interface Props {
  scenario: Scenario;
  jobs: Job[];
  refresh: number;
  focus: string | null; // order to select (from the dashboard)
  onJob: (j: Job) => void;
  onError: (msg: string) => void;
  onScenario: () => void;
  mode?: "lines" | "equipment"; // Schedule tab: filling lines; Equipment tab: all other units
  onFocus?: (orderNo: string | null) => void; // selection shared between the Schedule and Equipment tabs
}

export function ScheduleView({ scenario, jobs, refresh, focus, onJob, onError, onScenario, mode = "lines", onFocus }: Props) {
  const eq = mode === "equipment";
  const [res, setRes] = useState<OperationalResult | null>(null);
  const [doc, setDoc] = useState<OrdersDoc | null>(null);
  const [loading, setLoading] = useState(false);
  const [timeLimit, setTimeLimit] = useState(60);
  const [fixLines, setFixLines] = useState(false);
  const [selected, setSelectedLocal] = useState<string | null>(focus);
  const setSelected = (o: string | null) => {
    setSelectedLocal(o);
    onFocus?.(o);
  };
  const [menu, setMenu] = useState<{ b: Batch; x: number; y: number } | null>(null);
  const [published, setPublished] = useState<OperationalResult | null>(null);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [pubTick, setPubTick] = useState(0);
  const [history, setHistory] = useState<HistoryOrder[]>([]);
  const [showHistory, setShowHistory] = useState(true);
  useEffect(() => {
    api.history(scenario.id).then((h) => setHistory(h.orders)).catch(() => setHistory([]));
  }, [scenario.id, refresh, scenario.now, scenario.data_version]);

  useEffect(() => {
    if (focus) setSelectedLocal(focus);
  }, [focus]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    const quiet404 = (e: unknown) => {
      if (!(e instanceof ApiError && e.status === 404)) onError(String(e));
      return null;
    };
    Promise.all([
      api.operational(scenario.id).catch(quiet404),
      api.orders(scenario.id).catch(quiet404),
      api.published(scenario.id).catch(quiet404),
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
  }, [scenario.id, refresh, onError, pubTick, scenario.now]);

  useEffect(() => setMenu(null), [res]);

  const opJobs = jobs.filter((j) => j.kind === "operational");
  const running = opJobs.some((j) => j.status === "queued" || j.status === "running");
  const lastFailed = opJobs[0]?.status === "failed" ? opJobs[0] : null;
  const openOrders = (doc?.orders ?? []).filter((o) => !o.rejected);
  const rejected = (doc?.orders ?? []).filter((o) => o.rejected);
  const stale = res && res.data_version < scenario.data_version;
  const orders = useMemo(() => Object.fromEntries((doc?.orders ?? []).map((o) => [o.order_no, o])), [doc]);
  const constrainedCount = (doc?.orders ?? []).filter((o) => o.pin_line || o.pin_fill_start || o.not_before).length;

  const solve = async (warm: boolean) => {
    try {
      onJob(await api.solveOperational(scenario.id, timeLimit, fixLines, warm));
    } catch (e) {
      onError(String(e));
    }
  };
  const change = useCallback(
    async (orderNo: string, c: OrderChange) => {
      try {
        setDoc(await api.changeOrder(scenario.id, orderNo, c));
      } catch (e) {
        onError(String(e));
      }
    },
    [scenario.id, onError],
  );

  const products = res ? Object.keys(res.products).sort() : [];
  const late = res ? res.batches.filter((b) => b.late).length : 0;
  const matBound = res ? res.batches.filter((b) => b.material_bound).length : 0;
  const sel = res?.batches.find((b) => b.order_no === selected) ?? null;

  return (
    <>
      <div className="toolbar">
        <h2>{eq ? "Equipment" : "Schedule"}</h2>
        <span className="note">
          {res ? `window ${fmtDay(res.month_start.slice(0, 10))} – ${fmtDay(res.month_end.slice(0, 10))} (${res.horizon_days} days) · ` : ""}
          {openOrders.length} open process orders from SAP
          {rejected.length ? ` · ${rejected.length} rejected` : ""}
        </span>
        {res && (stale ? <span className="badge">data changed – reschedule</span> : <span className="badge ok">solved {ago(res.solved_at)}</span>)}
        <div className="spacer" />
        {!eq && (<>
        <label className="inline" title="Keep the line of the production version set in SAP instead of letting the scheduler pick">
          <input type="checkbox" checked={fixLines} onChange={(e) => setFixLines(e.target.checked)} />
          keep SAP lines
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
        </>)}
        <button className="btn primary" onClick={() => solve(true)} disabled={running || !openOrders.length}>
          {running ? "Scheduling…" : res ? "Re-optimise" : "Schedule"}
        </button>
      </div>
      {lastFailed && <div className="banner error">Last scheduling run failed: {lastFailed.error}</div>}
      {!eq && (
        <RollBar
          scenario={scenario}
          res={res}
          published={published}
          incidents={incidents}
          onScenario={onScenario}
          onIncidents={setIncidents}
          onPublished={() => setPubTick((t) => t + 1)}
          onError={onError}
          onJob={onJob}
          busy={running}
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
      {!eq && res && res.pins_missed.length > 0 && (
        <div className="banner">
          Not every pin could be met: {res.pins_missed.map((p) => `${p.order_no} wanted ${fmtTime(p.wanted)}${p.wanted_line ? ` on ${res.lines[p.wanted_line]?.name ?? p.wanted_line}` : ""}, got ${fmtTime(p.got)}${p.got_line ? ` on ${res.lines[p.got_line]?.name ?? p.got_line}` : ""}`).join("; ")}
        </div>
      )}
      {!res && !loading && (
        <div className="empty">
          {running ? `Scheduling ${openOrders.length} process orders… up to ${timeLimit} seconds.` : "No schedule yet. Start one with the button above."}
        </div>
      )}
      {res && (
        <>
          {eq ? (
            <div className="kpis">
              {([["THAW", "thaw units"], ["VESSEL", "compounding vessels"], ["RECV", "storage vessels"]] as const)
                .filter(([p]) => res.pool_utilization[p] != null)
                .map(([p, label]) => (
                  <div key={p} className="kpi">
                    <b>{pct(res.pool_utilization[p] ?? 0)}</b>
                    <span>{label} utilisation</span>
                  </div>
                ))}
            </div>
          ) : (
          <div className="kpis">
            <div className="kpi">
              <b>{res.batches.length}</b>
              <span>process orders scheduled</span>
            </div>
            <div className={`kpi ${late ? "bad" : "good"}`}>
              <b>{late}</b>
              <span>packed after the SAP due date</span>
            </div>
            <div className="kpi">
              <b>{pct(res.pool_utilization.LYO ?? 0)}</b>
              <span>freeze dryer utilisation</span>
            </div>
            <div className="kpi">
              <b>{pct(res.pool_utilization.LINE ?? 0)}</b>
              <span>filling line utilisation</span>
            </div>
            <div className={`kpi ${matBound ? "bad" : ""}`}>
              <b>{matBound}</b>
              <span>orders waiting for material release</span>
            </div>
            <div className={`kpi ${res.violations.length || res.unscheduled.length ? "bad" : "good"}`}>
              <b>{res.violations.length || res.unscheduled.length ? res.violations.length + res.unscheduled.length : "OK"}</b>
              <span>rule check{res.unscheduled.length ? " / unscheduled" : ""}</span>
            </div>
          </div>
          )}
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
              <span>
                <i style={{ background: "#d6336c", width: 3 }} />
                waited for equipment
              </span>
              <span>
                <i style={{ background: "#7b8794", boxShadow: "inset 0 -3px 0 rgba(0,0,0,.35)" }} />
                confirmed in SAP (actual times)
              </span>
              <span>
                <i style={{ background: "#7b8794", opacity: 0.45 }} />
                produced (history)
              </span>
              <span>📌 pinned</span>
            </div>
            {eq ? (
              <p className="note">
                Which thaw unit and which vessels each order uses. Compounding vessel: compounding, which ends with the microbial
                filtration into a storage vessel; storage vessel: receives the filtered bulk and holds it until the fill has
                ended (lighter bar). After each use a vessel is cleaned (grey, CIP/SIP) and cannot be used before. Click a bar to
                see the order; <b>right-click</b> for actions. Ctrl + scroll zooms.
              </p>
            ) : (
            <p className="note">
              <b>Drag</b> a filling bar to another time or line to pin it · <b>right-click</b> any bar for actions · then{" "}
              <b>Re-optimise</b>: the rest of the plan is rebuilt around your decisions. Ctrl + scroll zooms.
            </p>
            )}
            <label className="inline" style={{ marginBottom: 8 }}>
              <input type="checkbox" checked={showHistory} onChange={(e) => setShowHistory(e.target.checked)} />
              show produced batches ({history.length} in the last 12 months; scroll left or zoom out)
            </label>
            <Gantt
              res={res}
              history={showHistory ? history : []}
              orders={orders}
              selected={selected}
              onSelect={setSelected}
              onContextMenu={(b, x, y) => setMenu({ b, x, y })}
              onDrop={(b, line, start) => change(b.order_no, { pin_line: line, pin_fill_start: start, not_before: null })}
              layout={eq ? "equipment" : "steps"}
              storageKey={eq ? "gantt.hidden.equipment" : "gantt.hidden.lines"}
            />
          </div>
          <div className="split">
            {eq ? (
              <OrderPanel batch={sel} order={sel ? orders[sel.order_no] : undefined} onChange={(c) => sel && change(sel.order_no, c)} />
            ) : (
            <div className="panel">
              <h3>Process orders</h3>
              {rejected.length > 0 && (
                <div className="banner" style={{ marginTop: -4 }}>
                  Rejected, not scheduled; decide in SAP (cancel, or a new order):{" "}
                  {rejected.map((o) => (
                    <span key={o.order_no} className="chipline" style={{ marginRight: 10 }}>
                      <b>{o.order_no}</b> ({o.reject_reason ?? "rejected"}){" "}
                      <button className="btn small" onClick={() => change(o.order_no, { rejected: false })}>
                        Undo
                      </button>
                    </span>
                  ))}
                </div>
              )}
              <div className="table-wrap">
                <table className="grid" style={{ width: "100%" }}>
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>SAP</th>
                      <th>Material</th>
                      <th>Description</th>
                      <th>Line</th>
                      <th>Fill start</th>
                      <th>Packed</th>
                      <th>Due</th>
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
                          <td>
                            <span className="pill">{b.status || "–"}</span>
                          </td>
                          <td>{b.material}</td>
                          <td>{b.description}</td>
                          <td>{b.line_id}</td>
                          <td>{fmtTime(b.fill_start)}</td>
                          <td style={{ color: b.late ? "var(--danger)" : undefined }}>{fmtTime(b.packed)}</td>
                          <td>
                            {fmtDay(b.due)}
                            {b.late && b.tardiness_h ? (
                              <span className="pill warn" title="packed after the due date">
                                +{(b.tardiness_h / 24).toFixed(1)} d
                              </span>
                            ) : null}
                          </td>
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
            )}
            <div>
              {!eq && <OrderPanel batch={sel} order={sel ? orders[sel.order_no] : undefined} onChange={(c) => sel && change(sel.order_no, c)} />}
              <div className="panel">
                <h3>Utilisation (scheduling window)</h3>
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
                    {res.utilization
                      .filter((u) => ["THAW", "VESSEL", "RECV"].includes(u.pool) === eq)
                      .sort((a, b) => (eq ? ["THAW", "VESSEL", "RECV"].indexOf(a.pool) - ["THAW", "VESSEL", "RECV"].indexOf(b.pool) : 0))
                      .map((u) => {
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
                  {res.changeovers} container changeovers ({res.changeover_h.filling} h line / {res.changeover_h.inspection} h
                  inspection). Solver: {res.status === "OPTIMAL" ? "proven optimal" : "best found"} in {res.solve_time_s.toFixed(0)}s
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
                try {
                  setDoc(await api.rejectOrder(scenario.id, menu.b.order_no, reason));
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

import { useEffect, useMemo, useState } from "react";
import { api, Scenario, Table } from "../api";
import { monthLabel } from "../util";

const TABS: [string, string, string][] = [
  ["process_orders", "Process orders", "Process orders from SAP (converted from the planned orders of the supply plan): material, quantity, production version, due date (basic finish date: packed by the end of that day) and SAP status. Orders with status CNF or TECO are done and no longer scheduled. The scheduler only decides when and on which line they run."],
  ["planned_orders", "Planned orders", "Firmed planned orders from SAP (created by the supply planning system). Shown as a look-ahead after the scheduling window; they become process orders when the planner converts them."],
  ["demand", "Demand", "Supply plan per ERP material and month, for the optional capacity check only (the process orders come from SAP)."],
  ["inventory", "Stock", "On-hand stock and safety stock per material, in units."],
  ["materials", "Materials", "ERP material numbers: product, format (VIAL, LYO, PFS), container (vial / syringe size), batch size in units, visual inspection, assembly (0 = none) and packaging hours, freeze-drying cycle hours (LYO only; larger fill volumes dry longer)."],
  ["containers", "Containers", "Vial and syringe sizes. The fill speed factor scales the line's fill rate. A change of container between consecutive batches costs a changeover on the filling line and on visual inspection (hours under Rules)."],
  ["bom", "Bill of materials", "Components per batch of each material and the step that consumes them: THAW (drug substance), DISPENSING (excipients), FILLING (primary packaging), ASSEMBLY (devices), PACKAGING (cartons, leaflets, labels)."],
  ["production_versions", "Production versions", "Which filling line may make which material (SAP production versions). Materials without a version can use every suitable line."],
  ["components", "Components", "Raw and packaging materials: kind and unit of measure."],
  ["lots", "Component lots", "Lots (SAP batches) with quantity, QC release date and status: UNRESTRICTED (released), QUALITY (in inspection, date = expected release), PLANNED (expected receipt), BLOCKED (never used). Process orders reserve lots first-in-first-out by release date."],
  ["products", "Products", "Per product (brand): thaw hours, compounding hours, base freeze-drying cycle hours for a 5 mL fill, substance."],
  ["lines", "Filling lines", "Line type (VIAL or SYRINGE), set-up, cleaning after each batch, extended cleaning per campaign, fill rate in units/hour per format. Preference cost > 0 makes the plan avoid a line."],
  ["units", "Equipment", "Equipment units and their pool: THAW, DISP, VESSEL (compounding vessels), RECV (storage vessels after filtration), LYO, VI-VIAL, VI-SYRINGE, VI-LYO (optional: machine or manual booths for lyophilised vials; without it they use VI-VIAL), ASSEMBLY, PACK-VIAL, PACK-SYRINGE. The name is what the screens show. Add a unit to add capacity."],
  ["equipment_matrix", "Equipment matrix", "Which compounding and storage vessels each material number may use, from the manufacturing instructions. A vessel named in the SAP process order takes precedence. The matrix can also be imported from Excel on the SAP interface page (one row per material and vessel)."],
  ["downtime", "Downtime", "Maintenance, requalification and shutdowns; kind = SHUTDOWN, MAINTENANCE, REQUALIFICATION or MEDIA_FILL. Resource is a line, a unit, or SITE (blocks everything). Times as YYYY-MM-DDTHH:MM:SS. A media fill (APS) is added automatically after every MAINTENANCE of a filling line (Rules: duration, on/off, max. interval); add MEDIA_FILL rows for extra ones."],
  ["params", "Rules", "Hold times, campaign size, material release policy, planning limits and cost weights."],
];

interface Props {
  scenario: Scenario;
  onSaved: () => void;
  onError: (msg: string) => void;
  onGoInterfaces?: () => void;
}

export function DataView({ scenario, onSaved, onError, onGoInterfaces }: Props) {
  const [tab, setTab] = useState("demand");
  const [sources, setSources] = useState<Record<string, string>>({});
  useEffect(() => {
    api
      .ioTables(scenario.id)
      .then((t) => setSources(Object.fromEntries(t.map((x) => [x.table, x.source]))))
      .catch(() => setSources({}));
  }, [scenario.id]);
  const info = TABS.find((t) => t[0] === tab)!;
  const src = sources[tab] ?? "local";
  const readOnly = src === "sap";
  return (
    <>
      <div className="toolbar">
        <h2>Master data</h2>
        <span className="note">Changes are saved per scenario. Duplicate the scenario first to compare a what-if against the baseline.</span>
      </div>
      <div className="subtabs">
        {TABS.map(([k, label]) => (
          <button key={k} className={`chip ${tab === k ? "active" : ""}`} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>
      <p className="note">{info[2]}</p>
      {readOnly && (
        <div className="banner">
          Maintained in SAP: read-only here. Import an extract on the{" "}
          <a href="#" onClick={(e) => (e.preventDefault(), onGoInterfaces?.())}>SAP interface</a> tab, or switch the table to
          “local override” there for a what-if.
        </div>
      )}
      {src === "override" && <div className="banner">Local override of SAP data: changes stay in this scenario and are never written back.</div>}
      {tab === "demand" ? (
        <DemandEditor key={`${scenario.id}-${readOnly}`} scenario={scenario} onSaved={onSaved} onError={onError} readOnly={readOnly} />
      ) : tab === "params" ? (
        <ParamsEditor key={scenario.id} scenario={scenario} onSaved={onSaved} onError={onError} />
      ) : tab === "equipment_matrix" ? (
        <MatrixEditor key={`${scenario.id}-${readOnly}`} scenario={scenario} onSaved={onSaved} onError={onError} readOnly={readOnly} />
      ) : (
        <TableEditor key={`${scenario.id}-${tab}-${readOnly}`} scenario={scenario} table={tab} onSaved={onSaved} onError={onError} readOnly={readOnly} />
      )}
    </>
  );
}

const MATRIX_POOLS: [string, string][] = [["VESSEL", "Compounding vessels"], ["RECV", "Storage vessels"]];

/** Equipment matrix as a grid: materials x vessels, a tick = the material may use the vessel. */
function MatrixEditor({ scenario, onSaved, onError, readOnly }: { scenario: Scenario; readOnly?: boolean } & Omit<Props, "scenario">) {
  const [mats, setMats] = useState<{ material: string; description: string; format: string }[]>([]);
  const [units, setUnits] = useState<{ unit: string; pool: string }[]>([]);
  const [orig, setOrig] = useState<Set<string> | null>(null);
  const [cells, setCells] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const key = (m: string, u: string) => `${m}|${u}`;
  const load = () =>
    Promise.all([api.table(scenario.id, "materials"), api.table(scenario.id, "units"), api.table(scenario.id, "equipment_matrix")])
      .then(([m, u, x]) => {
        setMats(m.rows.map((r) => ({ material: String(r.material), description: String(r.description ?? ""), format: String(r.format ?? "") })));
        setUnits(u.rows.filter((r) => MATRIX_POOLS.some(([p]) => p === r.pool)).map((r) => ({ unit: String(r.unit_id), pool: String(r.pool) })));
        const set = new Set(x.rows.map((r) => key(String(r.material), String(r.unit))));
        setOrig(set);
        setCells(new Set(set));
      })
      .catch((e) => onError(String(e)));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenario.id]);
  if (!orig) return <div className="empty">Loading…</div>;
  const dirty = cells.size !== orig.size || [...cells].some((c) => !orig.has(c));
  const toggle = (m: string, u: string) => {
    if (readOnly) return;
    const n = new Set(cells);
    if (n.has(key(m, u))) n.delete(key(m, u));
    else n.add(key(m, u));
    setCells(n);
    setMsg(null);
  };
  const shown = mats.filter((m) => !filter || `${m.material} ${m.description}`.toLowerCase().includes(filter.toLowerCase()));
  const toggleColumn = (u: string) => {
    if (readOnly) return;
    const all = shown.every((m) => cells.has(key(m.material, u)));
    const n = new Set(cells);
    shown.forEach((m) => (all ? n.delete(key(m.material, u)) : n.add(key(m.material, u))));
    setCells(n);
  };
  const save = async () => {
    setSaving(true);
    try {
      const rows = [...cells].sort().map((c) => {
        const [material, unit] = c.split("|");
        return { material, unit };
      });
      await api.saveTable(scenario.id, "equipment_matrix", { columns: ["material", "unit"], rows });
      setOrig(new Set(cells));
      setMsg("Saved. Re-optimise the schedule to use the new matrix.");
      onSaved();
    } catch (e) {
      onError(String(e));
    } finally {
      setSaving(false);
    }
  };
  const pools = MATRIX_POOLS.filter(([p]) => units.some((u) => u.pool === p));
  return (
    <div className="panel">
      {pools.length === 0 ? (
        <p className="note">No compounding or storage vessels in the equipment list (Equipment table, pools VESSEL and RECV).</p>
      ) : (
        <>
          <div className="toolbar" style={{ marginBottom: 10 }}>
            <input placeholder="Filter material or description" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: 280 }} />
            <span className="note">
              Tick the vessels each material may use. A material without any tick for a vessel type may use every vessel of
              that type. Click a column heading to tick or clear it for the materials shown.
            </span>
          </div>
          <div className="table-wrap" style={{ maxHeight: 560 }}>
            <table className="grid matrix">
              <thead>
                <tr>
                  <th rowSpan={2}>Material</th>
                  <th rowSpan={2}>Description</th>
                  {pools.map(([p, label]) => (
                    <th key={p} colSpan={units.filter((u) => u.pool === p).length} className="center">
                      {label}
                    </th>
                  ))}
                </tr>
                <tr>
                  {pools.flatMap(([p]) =>
                    units.filter((u) => u.pool === p).map((u) => (
                      <th key={u.unit} className="center clickrow" onClick={() => toggleColumn(u.unit)} title="Tick or clear for all materials shown">
                        {u.unit}
                      </th>
                    )),
                  )}
                </tr>
              </thead>
              <tbody>
                {shown.map((m) => (
                  <tr key={m.material}>
                    <td>{m.material}</td>
                    <td>
                      {m.description} <span className="note">{m.format}</span>
                    </td>
                    {pools.flatMap(([p]) => {
                      const ofPool = units.filter((u) => u.pool === p);
                      const none = !ofPool.some((u) => cells.has(key(m.material, u.unit)));
                      return ofPool.map((u) => (
                        <td key={u.unit} className="center" title={none ? "no tick: every vessel of this type is allowed" : ""}>
                          <input type="checkbox" checked={cells.has(key(m.material, u.unit))} disabled={readOnly}
                            onChange={() => toggle(m.material, u.unit)} style={{ opacity: none ? 0.5 : 1 }} />
                        </td>
                      ));
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!readOnly && (
            <SaveBar dirty={dirty} saving={saving} onSave={save} onRevert={() => (setCells(new Set(orig)), setMsg(null))} msg={msg} />
          )}
        </>
      )}
    </div>
  );
}

function SaveBar({ dirty, saving, onSave, onRevert, msg }: { dirty: boolean; saving: boolean; onSave: () => void; onRevert: () => void; msg: string | null }) {
  return (
    <div className="toolbar" style={{ marginTop: 10 }}>
      <button className="btn primary" disabled={!dirty || saving} onClick={onSave}>
        {saving ? "Saving…" : "Save changes"}
      </button>
      <button className="btn" disabled={!dirty || saving} onClick={onRevert}>
        Revert
      </button>
      {msg && <span className="note">{msg}</span>}
    </div>
  );
}

function TableEditor({ scenario, table, onSaved, onError, readOnly }: { scenario: Scenario; table: string; readOnly?: boolean } & Omit<Props, "scenario">) {
  const [orig, setOrig] = useState<Table | null>(null);
  const [rows, setRows] = useState<Record<string, string>[]>([]);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [filter, setFilter] = useState("");

  const load = () =>
    api
      .table(scenario.id, table)
      .then((t) => {
        setOrig(t);
        setRows(t.rows.map((r) => ({ ...r })));
      })
      .catch((e) => onError(String(e)));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenario.id, table]);

  if (!orig) return <div className="empty">Loading…</div>;
  const dirty = JSON.stringify(rows) !== JSON.stringify(orig.rows);
  const save = async () => {
    setSaving(true);
    setErr(null);
    try {
      await api.saveTable(scenario.id, table, { columns: orig.columns, rows });
      setMsg("Saved. Re-plan to use the new data.");
      await load();
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };
  const q = filter.trim().toLowerCase();
  const visible = rows.map((r, i) => [r, i] as const).filter(([r]) => !q || Object.values(r).some((v) => String(v).toLowerCase().includes(q)));
  const shown = visible.slice(0, 500);
  return (
    <div className="panel">
      {err && <div className="banner error">Not saved: {err}</div>}
      <div className="toolbar" style={{ marginBottom: 8 }}>
        <input type="text" placeholder="Filter rows…" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: 260 }} />
        <span className="note">
          {visible.length === rows.length ? `${rows.length} rows` : `${visible.length} of ${rows.length} rows`}
          {visible.length > shown.length && ` · showing first ${shown.length}, filter to narrow down`}
        </span>
      </div>
      <div className="table-wrap">
        <table className="grid edit" style={{ width: "100%" }}>
          <thead>
            <tr>
              {orig.columns.map((c) => (
                <th key={c}>{c}</th>
              ))}
              <th></th>
            </tr>
          </thead>
          <tbody>
            {shown.map(([r, i]) => (
              <tr key={i}>
                {orig.columns.map((c) => (
                  <td key={c}>
                    <input
                      value={r[c] ?? ""}
                      readOnly={readOnly}
                      className={orig.rows[i]?.[c] !== r[c] ? "changed" : ""}
                      onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, [c]: e.target.value } : x)))}
                    />
                  </td>
                ))}
                <td>
                  <button className="btn small danger" title="Delete row" disabled={readOnly} onClick={() => setRows(rows.filter((_, j) => j !== i))}>
                    ✕
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="toolbar" style={{ marginTop: 8, marginBottom: 0 }}>
        <button
          className="btn small"
          disabled={readOnly}
          onClick={() => setRows([...rows, Object.fromEntries(orig.columns.map((c) => [c, rows.length ? rows[rows.length - 1][c] : ""]))])}
        >
          + Add row (copy of last)
        </button>
      </div>
      <SaveBar dirty={dirty} saving={saving} onSave={save} onRevert={() => (setRows(orig.rows.map((r) => ({ ...r }))), setErr(null))} msg={msg} />
    </div>
  );
}

function DemandEditor({ scenario, onSaved, onError, readOnly }: Omit<Props, "scenario"> & { scenario: Scenario; readOnly?: boolean }) {
  const [orig, setOrig] = useState<Record<string, number> | null>(null);
  const [vals, setVals] = useState<Record<string, number>>({});
  const [mats, setMats] = useState<{ material: string; format: string; description: string; batch_units: number }[]>([]);
  const [fmt, setFmt] = useState("ALL");
  const [factor, setFactor] = useState(10);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [inBatches, setInBatches] = useState(false);

  const load = async () => {
    try {
      const [d, m] = await Promise.all([api.table(scenario.id, "demand"), api.table(scenario.id, "materials")]);
      const o: Record<string, number> = {};
      for (const r of d.rows) o[`${r.material}|${r.month}`] = +r.demand_units;
      setOrig(o);
      setVals({ ...o });
      setMats(m.rows.map((r) => ({ material: r.material, format: r.format, description: r.description, batch_units: +r.batch_units })));
    } catch (e) {
      onError(String(e));
    }
  };
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenario.id]);

  const months = useMemo(() => [...new Set(Object.keys(orig ?? {}).map((k) => k.split("|")[1]))].sort(), [orig]);
  useEffect(() => {
    if (months.length) {
      setFrom((f) => f || months[0]);
      setTo((t) => t || months[months.length - 1]);
    }
  }, [months]);

  if (!orig) return <div className="empty">Loading…</div>;
  const shown = mats.filter((m) => fmt === "ALL" || m.format === fmt);
  const dirty = Object.keys(vals).some((k) => vals[k] !== orig[k]);
  const scale = () => {
    const f = 1 + factor / 100;
    const next = { ...vals };
    for (const m of shown) for (const mo of months) if (mo >= from && mo <= to) {
      const k = `${m.material}|${mo}`;
      if (k in next) next[k] = Math.round(next[k] * f);
    }
    setVals(next);
  };
  const save = async () => {
    setSaving(true);
    setErr(null);
    try {
      const rows = Object.entries(vals).map(([k, v]) => {
        const [material, month] = k.split("|");
        return { material, month, demand_units: String(Math.max(0, Math.round(v))) };
      });
      await api.saveTable(scenario.id, "demand", { columns: ["material", "month", "demand_units"], rows });
      setMsg("Saved. Re-plan to use the new demand.");
      await load();
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };
  const totalBatches = (mo: string) =>
    shown.reduce((a, m) => a + (vals[`${m.material}|${mo}`] ?? 0) / m.batch_units, 0);

  return (
    <div className="panel">
      {err && <div className="banner error">Not saved: {err}</div>}
      <div className="toolbar">
        <label className="inline">
          Format
          <select value={fmt} onChange={(e) => setFmt(e.target.value)}>
            {["ALL", "VIAL", "LYO", "PFS"].map((f) => (
              <option key={f}>{f}</option>
            ))}
          </select>
        </label>
        <label className="inline">
          <input type="checkbox" checked={inBatches} onChange={(e) => setInBatches(e.target.checked)} />
          show in batches
        </label>
        <span className="spacer" />
        <span className="note">What-if:</span>
        <label className="inline">
          change shown materials by
          <input type="number" value={factor} onChange={(e) => setFactor(+e.target.value)} style={{ width: 70 }} />%
        </label>
        <label className="inline">
          from
          <select value={from} onChange={(e) => setFrom(e.target.value)}>
            {months.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
        <label className="inline">
          to
          <select value={to} onChange={(e) => setTo(e.target.value)}>
            {months.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
        <button className="btn" onClick={scale} disabled={readOnly}>
          Apply
        </button>
      </div>
      <div className="table-wrap">
        <table className="grid edit">
          <thead>
            <tr>
              <th>Material</th>
              <th>Description</th>
              {months.map((m) => (
                <th key={m} className="num">
                  {monthLabel(m)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((m) => (
              <tr key={m.material}>
                <td>{m.material}</td>
                <td>{m.description}</td>
                {months.map((mo) => {
                  const k = `${m.material}|${mo}`;
                  const v = vals[k] ?? 0;
                  return (
                    <td key={mo}>
                      {inBatches ? (
                        <span style={{ padding: "0 5px", color: v !== orig[k] ? "var(--accent)" : undefined }}>
                          {(v / m.batch_units).toFixed(1)}
                        </span>
                      ) : (
                        <input
                          type="number"
                          min={0}
                          readOnly={readOnly}
                          value={v}
                          className={v !== orig[k] ? "changed" : ""}
                          style={{ minWidth: 76, textAlign: "right" }}
                          onChange={(e) => setVals({ ...vals, [k]: +e.target.value })}
                        />
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
            <tr>
              <td colSpan={2}>
                <b>Total (batch equivalents)</b>
              </td>
              {months.map((mo) => (
                <td key={mo} className="num">
                  <b>{totalBatches(mo).toFixed(1)}</b>
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <SaveBar dirty={dirty} saving={saving} onSave={save} onRevert={() => (setVals({ ...orig }), setErr(null))} msg={msg} />
    </div>
  );
}

const PARAM_HELP: Record<string, string> = {
  dispensing_h: "Dispensing duration (h)",
  lyo_turnaround_h: "Freeze dryer unload + defrost + CIP/SIP (h)",
  max_thaw_to_dispense_h: "Max. hold: thaw end → dispensing (h)",
  max_dispense_to_compound_h: "Max. hold: dispensing → compounding (h)",
  max_compound_to_filter_h: "Max. bioburden hold: compounding end → filtration start (h)",
  max_filter_to_fill_end_h: "Max. sterile bulk hold: filtration end → fill end (h)",
  filtration_h: "Microbial filtration incl. filter integrity tests (h)",
  thaw_clean_h: "Cleaning of a thaw unit after each thaw (h; 0 = free again right away)",
  vessel_clean_h: "Cleaning (CIP/SIP) of a compounding or storage vessel once it is empty (h)",
  max_fill_to_lyo_h: "Max. hold: fill end → freeze dryer (h)",
  max_fill_to_inspect_h: "Max. hold: fill or freeze-drying end → visual inspection (h; 0 = no limit)",
  max_inspect_to_pack_h: "Max. hold: visual inspection end → packaging, including assembly (h; 0 = no limit)",
  hold_margin_pct: "Safety margin on every hold time (% of the limit, whole hours rounded up; plans avoid it)",
  hold_margin_weight: "Cost weight per hour a plan runs into a safety margin (lateness costs 500)",
  fill_changeover_h: "Changeover on a filling line when the container changes (h)",
  media_fill_h: "Media fill (APS) on a filling line incl. set-up and cleaning (h)",
  media_fill_max_interval_days: "Max. days between media fills on a line (warning)",
  inspection_changeover_h: "Changeover on visual inspection when the container changes (h)",
  campaign_size: "Batches per campaign before extended cleaning",
  pre_thaw_h: "Thawing may start this many hours before the month",
  qa_release_days: "QC testing + QA review after packaging (days)",
  cost_backlog_per_batch: "Cost weight: backlog per batch-month",
  cost_ss_shortfall_per_batch: "Cost weight: below safety stock per batch-month",
  cost_holding_per_batch_month: "Cost weight: stock holding per batch-month",
};

function ParamsEditor({ scenario, onSaved, onError }: Omit<Props, "scenario"> & { scenario: Scenario }) {
  const [orig, setOrig] = useState<Record<string, unknown> | null>(null);
  const [vals, setVals] = useState<Record<string, unknown>>({});
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () =>
    api
      .params(scenario.id)
      .then((p) => {
        setOrig(p);
        setVals(JSON.parse(JSON.stringify(p)));
      })
      .catch((e) => onError(String(e)));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenario.id]);
  if (!orig) return <div className="empty">Loading…</div>;
  const dirty = JSON.stringify(vals) !== JSON.stringify(orig);
  const eff = (vals.tactical_efficiency ?? {}) as Record<string, number>;
  const save = async () => {
    setSaving(true);
    setErr(null);
    try {
      await api.saveTable(scenario.id, "params", vals);
      setMsg("Saved. Re-plan and reschedule to apply.");
      await load();
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="panel">
      {err && <div className="banner error">Not saved: {err}</div>}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(360px, 1fr))", gap: 24 }}>
        <div>
          <h3>Process rules</h3>
          <table className="grid edit" style={{ width: "100%" }}>
            <tbody>
              {Object.entries(vals)
                .filter(([, v]) => typeof v === "number")
                .map(([k, v]) => (
                  <tr key={k}>
                    <td>{PARAM_HELP[k] ?? k}</td>
                    <td style={{ width: 110 }}>
                      <input
                        type="number"
                        value={v as number}
                        className={orig[k] !== v ? "changed" : ""}
                        style={{ textAlign: "right" }}
                        onChange={(e) => setVals({ ...vals, [k]: +e.target.value })}
                      />
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        <div>
          <h3>Material release</h3>
          <table className="grid edit" style={{ width: "100%", marginBottom: 16 }}>
            <tbody>
              <tr>
                <td>Component lots in QC</td>
                <td style={{ width: 220 }}>
                  <select
                    value={String(vals.material_policy ?? "strict")}
                    onChange={(e) => setVals({ ...vals, material_policy: e.target.value })}
                    style={{ width: "100%" }}
                  >
                    <option value="strict">strict: step waits for release</option>
                    <option value="conditional">conditional: use, QA release waits</option>
                  </select>
                </td>
              </tr>
            </tbody>
          </table>
          <h3>Tactical planning limits</h3>
          <p className="note">Maximum share of available hours the 24-month plan may load per resource (keeps headroom for sequencing).</p>
          <table className="grid edit" style={{ width: "100%" }}>
            <tbody>
              {Object.entries(eff).map(([k, v]) => (
                <tr key={k}>
                  <td>{k === "LINE" ? "Filling lines" : k}</td>
                  <td style={{ width: 110 }}>
                    <input
                      type="number"
                      step={0.01}
                      min={0.1}
                      max={1}
                      value={v}
                      className={(orig.tactical_efficiency as Record<string, number>)[k] !== v ? "changed" : ""}
                      style={{ textAlign: "right" }}
                      onChange={(e) => setVals({ ...vals, tactical_efficiency: { ...eff, [k]: +e.target.value } })}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <SaveBar dirty={dirty} saving={saving} onSave={save} onRevert={() => (setVals(JSON.parse(JSON.stringify(orig))), setErr(null))} msg={msg} />
    </div>
  );
}

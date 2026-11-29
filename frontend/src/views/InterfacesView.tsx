import { Fragment, useEffect, useRef, useState } from "react";
import { api, ImportLogEntry, ImportPreview, IoTable, OutboxEntry, SapMapping, Scenario } from "../api";
import { ago, fmtTime } from "../util";

interface Props {
  scenario: Scenario;
  onSaved: () => void;
  onError: (msg: string) => void;
}

const SOURCE_LABEL: Record<string, string> = {
  local: "Maintained here",
  sap: "From SAP (read-only)",
  override: "Local override of SAP data",
};

const toB64 = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",")[1] ?? "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });

/** SAP S/4HANA interface. Today: files (templates, upload with preview, outbox download);
 *  later the same tables and outbox are served by an S/4HANA connector. */
export function InterfacesView({ scenario, onSaved, onError }: Props) {
  const [tables, setTables] = useState<IoTable[]>([]);
  const [log, setLog] = useState<ImportLogEntry[]>([]);
  const [outbox, setOutbox] = useState<OutboxEntry[]>([]);
  const [mapping, setMapping] = useState<SapMapping>({});
  const [open, setOpen] = useState<string | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [upload, setUpload] = useState<{ table: string; name: string; b64: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState<string>("");
  const [s4, setS4] = useState<{ mode: string; base_url: string; client: string; tables: string[]; note: string } | null>(null);
  const [s4Msg, setS4Msg] = useState<string | null>(null);

  const load = async () => {
    try {
      const [t, l, o] = await Promise.all([api.ioTables(scenario.id), api.ioLog(scenario.id), api.outbox(scenario.id)]);
      setTables(t);
      setLog(l);
      setOutbox(o);
    } catch (e) {
      onError(String(e));
    }
  };
  useEffect(() => {
    load();
    api.sapMapping().then(setMapping).catch(() => setMapping({}));
    api.s4Status().then(setS4).catch(() => setS4(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenario.id]);

  const [cmap, setCmap] = useState<Record<string, string>>({});
  const [profileName, setProfileName] = useState("");
  const [profileMsg, setProfileMsg] = useState<string | null>(null);
  const runPreview = async (u: { table: string; name: string; b64: string }, mode: string, columnMap?: Record<string, string>) => {
    setBusy(true);
    try {
      const p = await api.preview(scenario.id, u.table, u.name, u.b64, mode, columnMap);
      setPreview(p);
      // stock-type columns (recognised automatically) stay out of the manual assignment
      setCmap(Object.fromEntries((p.headers ?? []).filter((h) => !h.column?.startsWith("stock:")).map((h) => [h.header, h.column ?? ""])));
    } catch (e) {
      onError(String(e));
    } finally {
      setBusy(false);
    }
  };
  const pick = (table: string) => {
    setTarget(table);
    fileRef.current?.click();
  };
  const onFile = async (f: File | undefined) => {
    if (!f || !target) return;
    const u = { table: target, name: f.name, b64: await toB64(f) };
    setUpload(u);
    const merge = ["lots", "demand", "inventory"].includes(target);
    await runPreview(u, merge ? "merge" : "replace");
    if (fileRef.current) fileRef.current.value = "";
  };
  const apply = async () => {
    if (!preview) return;
    setBusy(true);
    try {
      await api.applyPreview(scenario.id, preview.id);
      setPreview(null);
      setUpload(null);
      await load();
      onSaved();
    } catch (e) {
      onError(String(e));
    } finally {
      setBusy(false);
    }
  };
  const setSource = async (table: string, source: string) => {
    try {
      await api.setSources(scenario.id, { [table]: source });
      await load();
    } catch (e) {
      onError(String(e));
    }
  };
  const markAll = async () => {
    const ids = outbox.filter((e) => e.status === "open").map((e) => e.id);
    if (!ids.length || !window.confirm(`Mark ${ids.length} outbox entr${ids.length === 1 ? "y" : "ies"} as exported to SAP?`)) return;
    try {
      setOutbox(await api.markExported(scenario.id, ids));
    } catch (e) {
      onError(String(e));
    }
  };
  const openEntries = outbox.filter((e) => e.status === "open");
  const s4On = !!s4 && s4.mode !== "off";
  const fetchS4 = async (table: string) => {
    setBusy(true);
    setUpload(null);
    try {
      setPreview(await api.s4Fetch(scenario.id, table));
    } catch (e) {
      onError(String(e));
    } finally {
      setBusy(false);
    }
  };
  const testS4 = async () => {
    try {
      const r = await api.s4Test();
      setS4Msg(`Connection OK (${r.service}/${r.entity})`);
    } catch (e) {
      setS4Msg(`Connection failed: ${e instanceof Error ? e.message : e}`);
    }
  };
  const sendS4 = async () => {
    if (!window.confirm(`Send ${openEntries.length} open process order entr${openEntries.length === 1 ? "y" : "ies"} to S/4HANA?`)) return;
    setBusy(true);
    try {
      const r = await api.s4Send(scenario.id);
      setOutbox(r.entries);
      setS4Msg(`${r.sent} sent to S/4HANA${r.failed ? `, ${r.failed} failed (see the outbox)` : ""}`);
    } catch (e) {
      onError(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="toolbar">
        <h2>SAP interface</h2>
        <span className="note">
          S/4HANA connection prepared; today the data is exchanged as files (Excel / CSV). The same tables and the outbox
          will later be served by an S/4HANA connector.
        </span>
        <div className="spacer" />
        <a className="btn" href={api.workbookUrl(scenario.id)}>
          ⬇ All master data (Excel, with SAP mapping)
        </a>
      </div>
      <input ref={fileRef} type="file" accept=".csv,.txt,.xlsx,.xlsm" style={{ display: "none" }} onChange={(e) => onFile(e.target.files?.[0])} />

      <div className="panel">
        <h3>S/4HANA connection</h3>
        <div className="toolbar" style={{ marginBottom: 4 }}>
          {s4?.mode === "live" && <span className="lotchip">live: {s4.base_url}{s4.client ? ` · client ${s4.client}` : ""}</span>}
          {s4?.mode === "mock" && <span className="lotchip qc">demo: built-in mock S/4HANA service</span>}
          {(!s4 || s4.mode === "off") && <span className="pill">not configured: file exchange only</span>}
          {s4On && (
            <button className="btn small" onClick={testS4}>
              Test connection
            </button>
          )}
          {s4On && <span className="note">tables from SAP: {s4.tables.join(", ")}</span>}
          {s4Msg && <span className="note">{s4Msg}</span>}
        </div>
        <p className="note" style={{ margin: 0 }}>
          {s4On
            ? "“Fetch from SAP” reads a table into the same preview as a file upload; nothing changes until you apply it. “Send to SAP” transfers the open outbox."
            : "Set S4_BASE_URL, S4_USER, S4_PASSWORD (and S4_CLIENT) for a live system, or S4_MOCK=1 for the demo service."}{" "}
          {s4?.note}
        </p>
      </div>

      {preview && (
        <div className="panel" style={{ borderColor: "var(--accent)" }}>
          <h3>
            Import preview: {preview.filename} → {tables.find((t) => t.table === preview.table)?.title ?? preview.table}
          </h3>
          <div className="toolbar" style={{ marginBottom: 8 }}>
            <label className="inline">
              Mode
              <select value={preview.mode} disabled={busy || !upload} onChange={(e) => upload && runPreview(upload, e.target.value)}>
                <option value="replace">replace the whole table</option>
                <option value="merge">merge (add / update by key, keep the rest)</option>
              </select>
            </label>
            <span className="pill">{preview.summary.read} rows read</span>
            <span className="pill">+{preview.summary.added} new</span>
            <span className="pill">{preview.summary.changed} changed</span>
            <span className={`pill ${preview.summary.removed ? "warn" : ""}`}>−{preview.summary.removed} removed</span>
            <span className="note">key: {preview.key.join(", ")} · result {preview.summary.result_rows} rows</span>
            <div className="spacer" />
            <button className="btn" onClick={() => (setPreview(null), setUpload(null))}>
              Cancel
            </button>
            <button className="btn primary" disabled={busy || preview.errors.length > 0} onClick={apply}>
              Apply import
            </button>
          </div>
          {preview.errors.length > 0 && <div className="banner error">Cannot be applied: {preview.errors.join("; ")}</div>}
          {upload && preview.headers && preview.headers.length > 0 && (
            <details open={preview.warnings.some((w) => w.includes("missing"))} style={{ marginBottom: 10 }}>
              <summary className="note" style={{ cursor: "pointer" }}>
                Columns of the file: {preview.headers.filter((h) => h.column).length} of {preview.headers.length} assigned
              </summary>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: "4px 14px", margin: "8px 0" }}>
                {preview.headers.map((h) =>
                  h.column?.startsWith("stock:") ? (
                    <div key={h.header} className="note">
                      <b>{h.header}</b> → {h.column}
                    </div>
                  ) : (
                    <label key={h.header} className="inline" style={{ justifyContent: "space-between" }}>
                      <span style={{ color: "var(--fg)" }}>{h.header}</span>
                      <select value={cmap[h.header] ?? ""} onChange={(e) => setCmap({ ...cmap, [h.header]: e.target.value })}>
                        <option value="">– ignore –</option>
                        {(preview.columns ?? []).map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                    </label>
                  ),
                )}
              </div>
              <div className="toolbar" style={{ marginBottom: 0 }}>
                <button className="btn small" disabled={busy} onClick={() => upload && runPreview(upload, preview.mode, cmap)}>
                  Re-read with this assignment
                </button>
                <input type="text" placeholder="profile name, e.g. our MB52 layout" value={profileName}
                  onChange={(e) => setProfileName(e.target.value)} style={{ width: 240 }} />
                <button className="btn small" disabled={!profileName.trim()} onClick={async () => {
                  try {
                    await api.saveProfile(profileName.trim(), preview.table, Object.fromEntries(Object.entries(cmap)));
                    setProfileMsg(`Profile “${profileName.trim()}” saved: files with these headings are assigned automatically.`);
                    setProfileName("");
                  } catch (e) {
                    onError(String(e));
                  }
                }}>
                  Save as profile
                </button>
                {profileMsg && <span className="note">{profileMsg}</span>}
              </div>
            </details>
          )}
          {preview.warnings.length > 0 && <div className="banner">{preview.warnings.join(" · ")}</div>}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 14 }}>
            <ChangeList title="New" rows={preview.added.map((r) => preview.key.map((k) => r[k]).join(" / "))} more={preview.summary.added} />
            <ChangeList
              title="Changed"
              rows={preview.changed.map(
                (c) => `${c.key.join(" / ")}: ${Object.entries(c.fields).map(([f, [a, b]]) => `${f} ${a || "∅"} → ${b || "∅"}`).join(", ")}`,
              )}
              more={preview.summary.changed}
            />
            <ChangeList title="Removed" rows={preview.removed.map((r) => preview.key.map((k) => r[k]).join(" / "))} more={preview.summary.removed} />
          </div>
        </div>
      )}

      <div className="panel">
        <h3>Master data: source and file exchange</h3>
        <p className="note">
          Tables marked “From SAP” are read-only in the screens and change only by import. Column headers may be the
          tool's or SAP's (e.g. MATNR, CHARG, CLABS/CINSM/CSPEM, VERID); German number and date formats are understood.
          Click a table name for its SAP mapping.
        </p>
        <div className="scroll">
          <table className="grid" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th>Table</th>
                <th className="num">Rows</th>
                <th>Source</th>
                <th>SAP S/4HANA</th>
                <th>Last import</th>
                <th>Files</th>
              </tr>
            </thead>
            <tbody>
              {tables.map((t) => (
                <Fragment key={t.table}>
                  <tr>
                    <td>
                      <button className="btn small" onClick={() => setOpen(open === t.table ? null : t.table)}>
                        {open === t.table ? "▾" : "▸"} {t.title}
                      </button>
                    </td>
                    <td className="num">{t.rows}</td>
                    <td>
                      <select value={t.source} onChange={(e) => setSource(t.table, e.target.value)}>
                        {Object.entries(SOURCE_LABEL).map(([k, v]) => (
                          <option key={k} value={k}>
                            {v}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="note" style={{ whiteSpace: "normal", maxWidth: 320 }}>
                      {t.sap_object}
                    </td>
                    <td className="note">
                      {t.last_import
                        ? `${ago(t.last_import.at)} · ${t.last_import.file} · +${t.last_import.added} ~${t.last_import.changed} −${t.last_import.removed}`
                        : "–"}
                    </td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <a className="btn small" href={api.fileUrl(scenario.id, t.table, "xlsx")}>
                        ⬇ xlsx
                      </a>{" "}
                      <a className="btn small" href={api.fileUrl(scenario.id, t.table, "csv")}>
                        ⬇ csv
                      </a>{" "}
                      <button className="btn small primary" disabled={busy} onClick={() => pick(t.table)}>
                        ⬆ Upload…
                      </button>
                      {s4On && s4?.tables.includes(t.table) && (
                        <>
                          {" "}
                          <button className="btn small" disabled={busy} onClick={() => fetchS4(t.table)}>
                            ⇩ Fetch from SAP
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                  {open === t.table && mapping[t.table] && (
                    <tr>
                      <td colSpan={6} style={{ background: "var(--hover)" }}>
                        <div className="note" style={{ margin: "4px 0" }}>
                          API: {mapping[t.table].api} · key: {mapping[t.table].key.join(", ")}
                        </div>
                        <table className="grid">
                          <thead>
                            <tr>
                              <th>Column</th>
                              <th>SAP source</th>
                              <th>Meaning</th>
                            </tr>
                          </thead>
                          <tbody>
                            {Object.entries(mapping[t.table].columns).map(([c, [src, expl]]) => (
                              <tr key={c}>
                                <td>{c}</td>
                                <td>
                                  <code>{src}</code>
                                </td>
                                <td>{expl}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="split">
        <div className="panel">
          <h3>Outbox: schedule changes to SAP</h3>
          <p className="note">
            Filled when a schedule is published: for every process order whose line (production version) or dates changed,
            one CHANGE in the structure of the S/4HANA process order API (header and operations with work centres). The
            scheduler creates and cancels no orders; that stays in SAP. Download, enter or upload in SAP, then mark as
            exported, or send with the S/4HANA connector.
          </p>
          <div className="toolbar">
            <span className="pill warn">{openEntries.length} open</span>
            <span className="pill">{outbox.length - openEntries.length} exported</span>
            <a className={`btn small ${openEntries.length ? "" : "disabled"}`} href={api.outboxUrl(scenario.id, "json")}>
              ⬇ JSON (API)
            </a>
            <a className="btn small" href={api.outboxUrl(scenario.id, "csv")}>
              ⬇ CSV (one row per operation)
            </a>
            <button className="btn small" disabled={!openEntries.length} onClick={markAll}>
              Mark open as exported
            </button>
            {s4On && (
              <button className="btn small primary" disabled={!openEntries.length || busy} onClick={sendS4}>
                ⇧ Send to SAP
              </button>
            )}
          </div>
          <div className="table-wrap" style={{ maxHeight: 380 }}>
            <table className="grid" style={{ width: "100%" }}>
              <thead>
                <tr>
                  <th>Kind</th>
                  <th>Order</th>
                  <th>Material</th>
                  <th>Version</th>
                  <th>Planned start</th>
                  <th>Planned end</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {[...outbox].reverse().map((e) => {
                  const p = e.payload as Record<string, string>;
                  return (
                    <tr key={e.id}>
                      <td>
                        <span className="pill">{e.kind}</span>
                      </td>
                      <td>{e.order_no}</td>
                      <td>{e.material ?? p.Material ?? ""}</td>
                      <td>{p.ProductionVersion ?? ""}</td>
                      <td>{p.MfgOrderPlannedStartDate ? `${p.MfgOrderPlannedStartDate} ${String(p.MfgOrderPlannedStartTime).slice(0, 5)}` : ""}</td>
                      <td>{p.MfgOrderPlannedEndDate ? `${p.MfgOrderPlannedEndDate} ${String(p.MfgOrderPlannedEndTime).slice(0, 5)}` : ""}</td>
                      <td title={e.last_error ?? ""}>
                        {e.status === "open" ? (
                          <span className="pill warn">{e.last_error ? "failed, open" : "open"}</span>
                        ) : (
                          <span className="note">exported{e.exported_via ? ` via ${e.exported_via}` : ""}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {!outbox.length && (
                  <tr>
                    <td colSpan={7} className="note">
                      Empty. Publish a schedule on the Schedule tab.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
        <div className="panel">
          <h3>Import log</h3>
          {!log.length && <p className="note">No imports yet.</p>}
          {log.slice(0, 30).map((l, i) => (
            <div key={i} className="incident-row" style={{ fontSize: 12 }}>
              <span className="note">{fmtTime(new Date(l.at * 1000).toISOString())}</span>
              <b>{tables.find((t) => t.table === l.table)?.title ?? l.table}</b>
              <span>{l.file}</span>
              <span className="note">
                {l.mode} · +{l.added} ~{l.changed} −{l.removed} · {SOURCE_LABEL[l.source] ?? l.source}
              </span>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

function ChangeList({ title, rows, more }: { title: string; rows: string[]; more: number }) {
  return (
    <div>
      <div className="note" style={{ fontWeight: 600 }}>
        {title} ({more})
      </div>
      <div className="table-wrap" style={{ maxHeight: 200, padding: "4px 8px", fontSize: 12 }}>
        {rows.length ? rows.map((r, i) => <div key={i}>{r}</div>) : <span className="note">none</span>}
        {more > rows.length && <div className="note">… and {more - rows.length} more</div>}
      </div>
    </div>
  );
}

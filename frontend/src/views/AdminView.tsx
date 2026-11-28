import { Fragment, useEffect, useState } from "react";
import { api, AuditEntry, Scenario, User } from "../api";
import { can, ROLE_LABEL, useSession } from "../session";

const fmt = (ts: number) => new Date(ts * 1000).toLocaleString();

export function AdminView({ scenarios, onError }: { scenarios: Scenario[]; onError: (m: string) => void }) {
  const session = useSession();
  return (
    <>
      {can(session, "admin") && <Users onError={onError} me={session.user?.username} />}
      {can(session, "audit") && <Audit scenarios={scenarios} onError={onError} />}
    </>
  );
}

function Users({ onError, me }: { onError: (m: string) => void; me?: string }) {
  const [users, setUsers] = useState<User[]>([]);
  const [nu, setNu] = useState({ username: "", name: "", role: "planner", password: "" });
  const load = () => api.users().then(setUsers).catch((e) => onError(String(e)));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const act = async (f: () => Promise<unknown>) => {
    try {
      await f();
      await load();
    } catch (e) {
      onError(String(e));
    }
  };
  return (
    <div className="panel">
      <h3>Users and roles</h3>
      <p className="note">
        Viewer: read only · Planner: schedules, process orders, incidents, publish (signature), advance month, outbox ·
        Data steward: master data, imports, SAP fetch, audit trail · Administrator: everything and users. New users and
        password resets must set a new password at the next sign-in.
      </p>
      <table className="grid" style={{ width: "100%" }}>
        <thead>
          <tr>
            <th>User</th>
            <th>Name</th>
            <th>Role</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.username}>
              <td>
                <b>{u.username}</b>
              </td>
              <td>{u.name}</td>
              <td>
                <select value={u.role} disabled={u.username === me} onChange={(e) => act(() => api.changeUser(u.username, { role: e.target.value }))}>
                  {Object.entries(ROLE_LABEL).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </td>
              <td>
                {u.active ? <span className="lotchip">active</span> : <span className="lotchip qc">deactivated</span>}
                {u.must_change ? <span className="note"> · must change password</span> : null}
              </td>
              <td style={{ whiteSpace: "nowrap" }}>
                <button className="btn small" disabled={u.username === me}
                  onClick={() => act(() => api.changeUser(u.username, { active: !u.active }))}>
                  {u.active ? "Deactivate" : "Activate"}
                </button>{" "}
                <button className="btn small" onClick={() => {
                  const pw = window.prompt(`Temporary password for ${u.username} (they must change it at sign-in):`);
                  if (pw) act(() => api.changeUser(u.username, { password: pw }));
                }}>
                  Reset password
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="toolbar" style={{ marginTop: 10, marginBottom: 0 }}>
        <input type="text" placeholder="user name" value={nu.username} onChange={(e) => setNu({ ...nu, username: e.target.value })} />
        <input type="text" placeholder="full name" value={nu.name} onChange={(e) => setNu({ ...nu, name: e.target.value })} />
        <select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}>
          {Object.entries(ROLE_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <input type="password" placeholder="temporary password" autoComplete="new-password" value={nu.password}
          onChange={(e) => setNu({ ...nu, password: e.target.value })} />
        <button className="btn primary small" disabled={!nu.username || !nu.name || !nu.password}
          onClick={() => act(async () => {
            await api.createUser(nu);
            setNu({ username: "", name: "", role: "planner", password: "" });
          })}>
          Add user
        </button>
      </div>
    </div>
  );
}

function Audit({ scenarios, onError }: { scenarios: Scenario[]; onError: (m: string) => void }) {
  const [rows, setRows] = useState<AuditEntry[]>([]);
  const [q, setQ] = useState({ user: "", scenario: "", text: "" });
  const [open, setOpen] = useState<number | null>(null);
  const load = async (more = false) => {
    try {
      const before = more && rows.length ? rows[rows.length - 1].id : undefined;
      const r = await api.audit({ limit: 100, before, ...q });
      setRows(more ? [...rows, ...r] : r);
    } catch (e) {
      onError(String(e));
    }
  };
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const name = (sid: string | null) => scenarios.find((s) => s.id === sid)?.name ?? sid ?? "";
  return (
    <div className="panel">
      <h3>Audit trail</h3>
      <p className="note">Every change, refused attempt and sign-in, append-only. Click a row for details (old → new values, signatures).</p>
      <div className="toolbar">
        <input type="text" placeholder="user" value={q.user} onChange={(e) => setQ({ ...q, user: e.target.value })} />
        <select value={q.scenario} onChange={(e) => setQ({ ...q, scenario: e.target.value })}>
          <option value="">all scenarios</option>
          {scenarios.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <input type="text" placeholder="search action / details" value={q.text} onChange={(e) => setQ({ ...q, text: e.target.value })} />
        <button className="btn small" onClick={() => load()}>
          Filter
        </button>
      </div>
      <div className="table-wrap" style={{ maxHeight: 520 }}>
        <table className="grid" style={{ width: "100%" }}>
          <thead>
            <tr>
              <th>When</th>
              <th>User</th>
              <th>Action</th>
              <th>Scenario</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <Fragment key={r.id}>
                <tr onClick={() => setOpen(open === r.id ? null : r.id)} style={{ cursor: "pointer" }}>
                  <td>{fmt(r.ts)}</td>
                  <td>
                    {r.username} <span className="note">{r.role}</span>
                  </td>
                  <td>{r.action}</td>
                  <td>{name(r.scenario)}</td>
                  <td>
                    <span className={`pill ${r.status >= 400 ? "warn" : ""}`}>{r.status >= 400 ? `refused ${r.status}` : "ok"}</span>
                  </td>
                </tr>
                {open === r.id && (
                  <tr>
                    <td colSpan={5} style={{ background: "var(--hover)" }}>
                      <pre style={{ margin: 0, whiteSpace: "pre-wrap", fontSize: 11 }}>{JSON.stringify(r.detail, null, 2)}</pre>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <button className="btn small" style={{ marginTop: 8 }} onClick={() => load(true)} disabled={rows.length < 100}>
        Load older entries
      </button>
    </div>
  );
}

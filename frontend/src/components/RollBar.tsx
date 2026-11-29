import { useEffect, useState } from "react";
import { api, Incident, Job, OperationalResult, Scenario } from "../api";
import { useSession } from "../session";
import { SignDialog } from "./Login";
import { addHours, ago, fmtTime } from "../util";

interface Props {
  scenario: Scenario;
  res: OperationalResult | null;
  published: OperationalResult | null;
  incidents: Incident[];
  onScenario: () => void;
  onIncidents: (list: Incident[]) => void;
  onPublished: () => void;
  onError: (msg: string) => void;
  onJob: (j: Job) => void;
  busy: boolean;
}

/** Planning time, publishing, and disruptions (incidents) for rolling planning. */
export function RollBar({ scenario, res, published, incidents, onScenario, onIncidents, onPublished, onError, onJob, busy }: Props) {
  const now = scenario.now ?? res?.now ?? new Date().toISOString().slice(0, 16);
  const [simMsg, setSimMsg] = useState<string | null>(null);
  const [nowDraft, setNowDraft] = useState(now);
  const [form, setForm] = useState(false);
  const [inc, setInc] = useState({ resource: "", start: now, end: addHours(now, 48), reason: "" });
  const [ends, setEnds] = useState<Record<string, string>>({});
  const [signing, setSigning] = useState(false);
  const session = useSession();
  useEffect(() => setNowDraft(now), [now]);

  const live = !!scenario.follow_real_time;
  const follow = async (on: boolean) => {
    try {
      await api.setFollowRealTime(scenario.id, on);
      onScenario();
    } catch (e) {
      onError(String(e));
    }
  };
  const setNow = async (v: string) => {
    try {
      await api.setNow(scenario.id, v);
      onScenario();
    } catch (e) {
      onError(String(e));
    }
  };
  const publish = async () => {
    if (session.auth_enabled) {
      setSigning(true); // electronic signature: password + comment
      return;
    }
    try {
      const r = await api.publish(scenario.id);
      setSimMsg(`published · ${r.outbox.added + r.outbox.updated} order change(s) queued for SAP`);
      onPublished();
    } catch (e) {
      onError(String(e));
    }
  };
  const simulate = async () => {
    try {
      const r = await api.simulate(scenario.id, 1);
      setSimMsg(
        `demo: now ${fmtTime(r.now)} · ${r.confirmed} confirmed, ${r.partly_confirmed} started, ${r.released} released, ` +
          `${r.converted} planned order(s) converted · re-optimising`,
      );
      onJob(r.job);
      onScenario();
    } catch (e) {
      onError(String(e));
    }
  };
  const add = async () => {
    try {
      onIncidents(await api.addIncident(scenario.id, inc));
      setForm(false);
      setInc({ resource: "", start: now, end: addHours(now, 48), reason: "" });
    } catch (e) {
      onError(String(e));
    }
  };
  const change = async (id: string, c: Partial<Incident>) => {
    try {
      onIncidents(await api.changeIncident(scenario.id, id, c));
    } catch (e) {
      onError(String(e));
    }
  };
  const remove = async (id: string) => {
    try {
      onIncidents(await api.deleteIncident(scenario.id, id));
    } catch (e) {
      onError(String(e));
    }
  };

  const moved = res && published
    ? res.batches.filter((b) => {
        const p = published.batches.find((x) => x.order_no === b.order_no);
        return !p || Math.abs(new Date(p.fill_start).getTime() - new Date(b.fill_start).getTime()) > 3600e3;
      }).length
    : 0;
  const resources = res?.resources ?? [];

  return (
    <>
      {signing && (
        <SignDialog
          title="Publish the schedule"
          meaning="Approved: schedule released to the shop floor; changed order dates to SAP"
          onCancel={() => setSigning(false)}
          onSign={async (password, comment) => {
            const r = await api.publish(scenario.id, password, comment);
            setSimMsg(`published · ${r.outbox.added + r.outbox.updated} order change(s) queued for SAP`);
            setSigning(false);
            onPublished();
          }}
        />
      )}
      <div className="rollbar">
        <label className="inline" title="Steps that started before the planning time count as executed and stay fixed">
          Now
          <input type="datetime-local" value={(live ? now : nowDraft).slice(0, 16)} disabled={live}
            onChange={(e) => setNowDraft(e.target.value)} />
        </label>
        {!live && (
          <button className="btn small" disabled={nowDraft.slice(0, 16) === now.slice(0, 16)} onClick={() => setNow(nowDraft)}>
            Set
          </button>
        )}
        <label className="inline" title="The planning time is the real clock (full hour, plant time) and the schedule is rebuilt every hour. Off: a fixed planning time, for demos and what-if analyses.">
          <input type="checkbox" checked={live} onChange={(e) => follow(e.target.checked)} />
          follow real time
        </label>
        {!live && (
          <button className="btn small" onClick={simulate} disabled={busy || !res}
            title="Demo without SAP: one day passes; SAP confirms finished orders, releases the next ones, and planned orders entering the opening period are converted. Then the schedule is re-optimised.">
            ▶ 1 day (demo SAP)
          </button>
        )}
        <span className="note">
          {live ? "rescheduled every hour · " : ""}
          frozen zone: published orders filling before {res?.frozen_until ? fmtTime(res.frozen_until) : "–"}
        </span>
        <span className="sep" />
        <button className="btn small" onClick={publish} disabled={!res} title="Make this schedule the version the shop floor works with">
          Publish schedule
        </button>
        <span className="note">
          {published?.published_at
            ? `published ${ago(published.published_at)}${published.signature ? ` by ${published.signature.name ?? published.signature.by}` : ""} · ${moved} order(s) moved since`
            : "not published yet (no frozen zone until you publish)"}
        </span>
        <span className="spacer" />
        <button className="btn small danger" onClick={() => setForm(!form)}>
          ⚠ Report incident
        </button>
      </div>
      {simMsg && (
        <div className="banner" onClick={() => setSimMsg(null)}>
          {simMsg} <span className="note">(click to dismiss)</span>
        </div>
      )}
      {form && (
        <div className="panel">
          <h3>Report an incident (equipment cannot run)</h3>
          <div className="toolbar" style={{ marginBottom: 0 }}>
            <select value={inc.resource} onChange={(e) => setInc({ ...inc, resource: e.target.value })}>
              <option value="">Resource…</option>
              {resources.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label}
                </option>
              ))}
            </select>
            <label className="inline">
              from
              <input type="datetime-local" value={inc.start.slice(0, 16)} onChange={(e) => setInc({ ...inc, start: e.target.value })} />
            </label>
            <label className="inline">
              expected until
              <input type="datetime-local" value={inc.end.slice(0, 16)} onChange={(e) => setInc({ ...inc, end: e.target.value })} />
            </label>
            <input type="text" placeholder="Reason, e.g. filler needle breakdown" value={inc.reason} style={{ minWidth: 260 }}
              onChange={(e) => setInc({ ...inc, reason: e.target.value })} />
            <button className="btn primary small" disabled={!inc.resource || !inc.reason} onClick={add}>
              Save incident
            </button>
          </div>
          <p className="note">
            A step already running on the resource finishes; afterwards the resource is blocked. Orders hit by the incident
            leave the frozen zone; re-optimise to repair the plan. Update the expected end when the estimate changes.
          </p>
        </div>
      )}
      {incidents.length > 0 && (
        <div className="panel">
          <h3>Incidents</h3>
          {incidents.map((i) => {
            const active = i.end > now;
            return (
              <div key={i.id} className="incident-row">
                <span className={`pill ${active ? "warn" : ""}`}>{active ? "active" : "resolved"}</span>
                <b>{i.resource}</b>
                <span>{i.reason}</span>
                <span className="note">from {fmtTime(i.start)} until</span>
                <input type="datetime-local" value={(ends[i.id] ?? i.end).slice(0, 16)}
                  onChange={(e) => setEnds({ ...ends, [i.id]: e.target.value })} />
                <button className="btn small" disabled={!ends[i.id] || ends[i.id] === i.end}
                  onClick={() => change(i.id, { end: ends[i.id] })}>
                  Update end
                </button>
                {active && (
                  <button className="btn small" onClick={() => change(i.id, { end: now > i.start ? now : addHours(i.start, 1) })}>
                    Resolved now
                  </button>
                )}
                <button className="btn small danger" onClick={() => remove(i.id)} title="Delete (entered by mistake)">
                  ✕
                </button>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}

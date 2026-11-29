import { useEffect, useState } from "react";
import { Alert, AlertsReport, api, Scenario } from "../api";
import { can, useSession } from "../session";
import { ago } from "../util";

interface Props {
  scenario: Scenario;
  refresh: number;
  onOpenOrder: (orderNo: string) => void;
  onError: (msg: string) => void;
  onChanged: (r: AlertsReport) => void;
}

export const SEVERITY: Record<Alert["severity"], [string, string, string]> = {
  critical: ["bad", "✕", "Critical"],
  warning: ["warn", "!", "Warning"],
  info: ["neutral", "i", "Info"],
};

/** Situations to act on: hold times, frozen zone, delivery, material, execution, incidents. */
export function AlertsView({ scenario, refresh, onOpenOrder, onError, onChanged }: Props) {
  const session = useSession();
  const [r, setR] = useState<AlertsReport | null>(null);
  const [showAck, setShowAck] = useState(false);
  const [cat, setCat] = useState("");
  useEffect(() => {
    let alive = true;
    api
      .alerts(scenario.id)
      .then((x) => {
        if (!alive) return;
        setR(x);
        onChanged(x);
      })
      .catch((e) => onError(String(e)));
    return () => {
      alive = false;
    };
  }, [scenario.id, refresh, scenario.now, scenario.data_version, onError, onChanged]);
  if (!r) return <div className="empty">Loading…</div>;
  const ack = async (ids: string[], undo = false) => {
    try {
      const x = await api.ackAlerts(scenario.id, ids, undo);
      setR(x);
      onChanged(x);
    } catch (e) {
      onError(String(e));
    }
  };
  const cats = [...new Set(r.alerts.map((a) => a.category))];
  const shown = r.alerts.filter((a) => (showAck || !a.ack) && (!cat || a.category === cat));
  const open = shown.filter((a) => !a.ack);
  const mayAck = can(session, "plan");

  return (
    <>
      <div className="toolbar">
        <h2>Alerts</h2>
        <span className="note">as of the planning time · refreshed with every schedule and data change</span>
        <div className="spacer" />
        {mayAck && open.length > 0 && (
          <button className="btn" onClick={() => ack(open.map((a) => a.id))}>
            Acknowledge all shown ({open.length})
          </button>
        )}
      </div>
      <div className="kpis">
        <div className={`kpi ${r.counts.critical ? "bad" : "good"}`}>
          <b>{r.counts.critical}</b>
          <span>critical: act now</span>
        </div>
        <div className={`kpi ${r.counts.warning ? "bad" : "good"}`}>
          <b>{r.counts.warning}</b>
          <span>warnings: act this shift</span>
        </div>
        <div className="kpi">
          <b>{r.counts.info}</b>
          <span>information</span>
        </div>
        <div className="kpi">
          <b>{r.alerts.filter((a) => a.ack).length}</b>
          <span>acknowledged</span>
        </div>
      </div>
      <div className="panel">
        <div className="toolbar" style={{ marginBottom: 12 }}>
          <button className={`chip ${!cat ? "active" : ""}`} onClick={() => setCat("")}>
            All
          </button>
          {cats.map((c) => (
            <button key={c} className={`chip ${cat === c ? "active" : ""}`} onClick={() => setCat(c)}>
              {c}
            </button>
          ))}
          <div className="spacer" />
          <label className="inline">
            <input type="checkbox" checked={showAck} onChange={(e) => setShowAck(e.target.checked)} />
            show acknowledged
          </label>
        </div>
        {shown.length === 0 && <p className="note">Nothing to act on.</p>}
        {shown.map((a) => {
          const [cls, icon, label] = SEVERITY[a.severity];
          return (
            <div key={a.id} className={`alert-row ${a.ack ? "acked" : ""}`}>
              <span className={`status ${cls}`} style={{ minWidth: 82, justifyContent: "center" }}>
                {icon} {label}
              </span>
              <div style={{ minWidth: 0 }}>
                <div className={a.order_no ? "clickrow" : ""} onClick={() => a.order_no && onOpenOrder(a.order_no)}>
                  <b>{a.title}</b>
                </div>
                <div className="note">
                  {a.category}
                  {a.detail ? ` · ${a.detail}` : ""}
                </div>
                {a.ack && (
                  <div className="note">
                    acknowledged by {a.ack.name ?? a.ack.by} {ago(a.ack.at)}
                  </div>
                )}
              </div>
              <div style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
                {a.order_no && (
                  <button className="btn small" onClick={() => onOpenOrder(a.order_no!)}>
                    Open order
                  </button>
                )}
                {mayAck &&
                  (a.ack ? (
                    <button className="btn small" onClick={() => ack([a.id], true)}>
                      Reopen
                    </button>
                  ) : (
                    <button className="btn small" onClick={() => ack([a.id])}>
                      Acknowledge
                    </button>
                  ))}
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}

import { useEffect, useState } from "react";
import { api, DispatchReport, Scenario } from "../api";
import { productColor } from "../util";

interface Props {
  scenario: Scenario;
  refresh: number;
  onOpenOrder: (orderNo: string) => void;
  onError: (msg: string) => void;
}

const STEP: Record<string, string> = {
  thaw: "Thaw drug substance", dispensing: "Dispense", compounding: "Compound", filtration: "Filter into storage vessel", "vessel cleaning": "Clean vessel (CIP/SIP)", "unit cleaning": "Clean thaw unit", filling: "Fill", lyophilisation: "Freeze-dry",
  inspection: "Visual inspection", assembly: "Assemble", packaging: "Pack",
};
const STATUS: Record<string, [string, string]> = {
  done: ["ok", "✓ done"], running: ["warn", "▶ running"], planned: ["neutral", "planned"], overdue: ["bad", "! not started"],
};
const hm = (iso: string) => iso.slice(11, 16);
const dm = (iso: string) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.`;

/** What each area has to do in a shift: printable. */
export function DispatchView({ scenario, refresh, onOpenOrder, onError }: Props) {
  const [day, setDay] = useState<string | null>(null);
  const [r, setR] = useState<DispatchReport | null>(null);
  const [shift, setShift] = useState<number | null>(null);
  const [area, setArea] = useState("");
  useEffect(() => {
    let alive = true;
    api
      .dispatch(scenario.id, day ?? undefined)
      .then((x) => {
        if (!alive) return;
        setR(x);
        setShift((s) => (s !== null && day ? s : Math.max(0, x.shifts.findIndex((sh) => sh.current))));
      })
      .catch((e) => onError(String(e)));
    return () => {
      alive = false;
    };
  }, [scenario.id, refresh, scenario.now, day, onError]);
  if (!r) return <div className="empty">Loading…</div>;
  if (!r.scheduled) return <div className="empty">No schedule yet.</div>;
  const sh = r.shifts[shift ?? 0];
  const products = Object.keys(r.products ?? {}).sort();
  const areas = sh.areas.filter((a) => !area || a.area === area);
  const shiftDay = (d: number) => {
    const x = new Date(r.date + "T12:00");
    x.setDate(x.getDate() + d);
    setDay(x.toISOString().slice(0, 10));
  };

  return (
    <>
      <div className="toolbar">
        <h2>Dispatch list</h2>
        <span className="note">
          {sh.name} shift {dm(sh.start)} {hm(sh.start)}–{hm(sh.end)} · from the current schedule
        </span>
        <div className="spacer" />
        <div className="noprint" style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <button className="btn small" onClick={() => shiftDay(-1)} aria-label="Previous day">
            ‹
          </button>
          <input type="date" value={r.date} onChange={(e) => e.target.value && setDay(e.target.value)} />
          <button className="btn small" onClick={() => shiftDay(1)} aria-label="Next day">
            ›
          </button>
          <button className="btn" onClick={() => window.print()}>
            Print
          </button>
        </div>
      </div>
      <div className="toolbar noprint">
        {r.shifts.map((s, i) => (
          <button key={s.name} className={`chip ${i === shift ? "active" : ""}`} onClick={() => setShift(i)}>
            {s.name} {hm(s.start)}–{hm(s.end)}
            {s.current ? " · now" : ""}
          </button>
        ))}
        <span className="sep" style={{ width: 1, alignSelf: "stretch", background: "var(--line)", margin: "0 4px" }} />
        <button className={`chip ${!area ? "active" : ""}`} onClick={() => setArea("")}>
          All areas
        </button>
        {sh.areas.map((a) => (
          <button key={a.area} className={`chip ${area === a.area ? "active" : ""}`} onClick={() => setArea(a.area)}>
            {a.area} <span className="note">{a.tasks.length}</span>
          </button>
        ))}
      </div>
      {areas.length === 0 && <div className="empty">Nothing scheduled in this shift.</div>}
      {areas.map((a) => (
        <div key={a.area} className="panel dispatch-area">
          <h3>{a.area}</h3>
          <div className="table-wrap" style={{ maxHeight: "none" }}>
            <table className="grid">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Order</th>
                  <th>Task</th>
                  <th>Stage materials</th>
                  <th>Deadline</th>
                  <th>Status</th>
                  <th className="sign">Done</th>
                </tr>
              </thead>
              <tbody>
                {a.tasks.map((t, i) => (
                  <tr key={i} className={t.order_no ? "clickrow" : ""} onClick={() => t.order_no && t.kind === "step" && onOpenOrder(t.order_no)}>
                    <td>
                      {t.carried_over ? <span className="note">from {dm(t.start)} </span> : null}
                      {hm(t.start)}–{t.end.slice(0, 10) !== t.start.slice(0, 10) ? `${dm(t.end)} ` : ""}
                      {hm(t.end)}
                    </td>
                    <td>
                      {t.product_id && (
                        <i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 2, marginRight: 5,
                          background: productColor(t.product_id, products) }} />
                      )}
                      {t.order_no ?? "–"}
                      {t.description && <span className="cell-sub">{t.description}</span>}
                    </td>
                    <td>
                      {t.kind === "step" ? STEP[t.step] ?? t.step : t.step}
                      <span className="cell-sub">
                        {t.resource}
                        {t.work_center && t.work_center !== t.resource ? ` · ${t.work_center}` : ""}
                      </span>
                    </td>
                    <td>
                      {t.materials.length === 0 ? (
                        <span className="note">–</span>
                      ) : (
                        t.materials.map((m) => (
                          <div key={m.component}>
                            {m.component} {m.qty.toLocaleString()} {m.uom}
                            <span className="note"> · lot {m.lots.join(", ") || "–"}</span>
                            {!m.released && <span className="status warn" style={{ marginLeft: 4 }}>in QC</span>}
                          </div>
                        ))
                      )}
                    </td>
                    <td>
                      {t.deadline ? (
                        <>
                          {t.deadline.label} <b>{dm(t.deadline.at)} {hm(t.deadline.at)}</b>
                          {t.deadline.limit && (
                            <span className="cell-sub">limit {dm(t.deadline.limit)} {hm(t.deadline.limit)}</span>
                          )}
                        </>
                      ) : (
                        <span className="note">–</span>
                      )}
                    </td>
                    <td>
                      <span className={`status ${STATUS[t.status][0]}`}>{STATUS[t.status][1]}</span>
                      {t.flags.map((f) => (
                        <span key={f} className="pill" style={{ marginLeft: 4 }}>
                          {f}
                        </span>
                      ))}
                    </td>
                    <td className="sign">
                      <span className="signbox" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </>
  );
}

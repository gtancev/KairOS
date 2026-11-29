import { useEffect, useState } from "react";
import { api, KpiReport, Scenario } from "../api";
import { Spark } from "../components/Spark";
import { ago } from "../util";

interface Props {
  scenario: Scenario;
  refresh: number;
  onError: (msg: string) => void;
}

const TRIGGER: Record<string, string> = { solve: "scheduling run", publish: "publish", day: "demo day" };

function fmt(v: number | null | undefined, unit: string): string {
  if (v === null || v === undefined) return "–";
  if (unit === "%") return `${(v * 100).toFixed(0)}%`;
  const n = Math.abs(v) >= 100 ? v.toFixed(0) : Number.isInteger(v) ? String(v) : v.toFixed(1);
  return unit ? `${n} ${unit}` : n;
}

/** Key figures of the shop-floor schedule with their history (one point per scheduling run / publish). */
export function KpiView({ scenario, refresh, onError }: Props) {
  const [r, setR] = useState<KpiReport | null>(null);
  const [onlyPublished, setOnlyPublished] = useState(false);
  useEffect(() => {
    let alive = true;
    api
      .kpis(scenario.id)
      .then((x) => alive && setR(x))
      .catch((e) => onError(String(e)));
    return () => {
      alive = false;
    };
  }, [scenario.id, refresh, onError]);
  if (!r) return <div className="empty">Loading…</div>;
  if (!Object.keys(r.current).length) return <div className="empty">No schedule yet. Key figures appear after the first scheduling run.</div>;

  const hist = onlyPublished ? r.history.filter((h) => h.trigger === "publish") : r.history;
  const lastPub = [...r.history].reverse().find((h) => h.trigger === "publish");
  const labels = hist.map(
    (h) => `${h.now ? h.now.slice(8, 10) + "." + h.now.slice(5, 7) + ". " + h.now.slice(11, 16) : ""} · ${TRIGGER[h.trigger] ?? h.trigger}`,
  );
  const pubIdx = hist.map((h, i) => (h.trigger === "publish" ? i : -1)).filter((i) => i >= 0);
  const groups = [...new Set(r.definitions.map((d) => d.group))];

  return (
    <>
      <div className="toolbar">
        <h2>KPIs</h2>
        <span className="note">
          {r.history.length} snapshot(s), one per scheduling run and publish
          {lastPub ? ` · last publish ${ago(lastPub.at)}` : ""}
        </span>
        <div className="spacer" />
        <label className="inline" title="Show only the published versions in the trends">
          <input type="checkbox" checked={onlyPublished} onChange={(e) => setOnlyPublished(e.target.checked)} />
          published versions only
        </label>
      </div>
      <p className="note" style={{ marginTop: -6 }}>
        Values of the current schedule; the change is shown against the last published version. Hover a trend line for
        its values; open dots mark publishes.
      </p>
      {groups.map((g) => (
        <div key={g}>
          <div className="group-title">{g}</div>
          <div className="kpi-groups">
            {r.definitions
              .filter((d) => d.group === g)
              .map((d) => {
                const v = r.current[d.id];
                const base = lastPub?.values[d.id];
                let delta: { text: string; cls: string } | null = null;
                if (v != null && base != null && Math.abs(v - base) > 1e-9) {
                  const better = d.better === "higher" ? v > base : v < base;
                  const diff = v - base;
                  delta = {
                    text: `${diff > 0 ? "+" : "−"}${fmt(Math.abs(diff), d.unit)} vs published`,
                    cls: better ? "better" : "worse",
                  };
                }
                return (
                  <div key={d.id} className="kpi-card">
                    <div className="head">
                      <span>{d.label}</span>
                      {delta && <span className={`delta ${delta.cls}`}>{delta.text}</span>}
                    </div>
                    <div className="val">{fmt(v, d.unit)}</div>
                    <div className="def">
                      {d.definition} {d.better === "higher" ? "Higher is better." : "Lower is better."}
                    </div>
                    <Spark
                      values={hist.map((h) => h.values[d.id] ?? null)}
                      labels={labels}
                      format={(x) => fmt(x, d.unit)}
                      marks={onlyPublished ? [] : pubIdx}
                      width={270}
                      ariaLabel={`${d.label} over the last ${hist.length} snapshots`}
                    />
                  </div>
                );
              })}
          </div>
        </div>
      ))}
      <div className="split">
        <div className="panel">
          <h3>Not available yet</h3>
          <p className="note" style={{ marginTop: -4 }}>These need actual data and are not estimated from the plan.</p>
          <table className="grid" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th>KPI</th>
                <th>Definition</th>
                <th>Needs</th>
              </tr>
            </thead>
            <tbody>
              {r.not_yet.map((k) => (
                <tr key={k.label}>
                  <td>{k.label}</td>
                  <td>{k.definition}</td>
                  <td>
                    <span className="status neutral">{k.needs}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="panel">
          <h3>History</h3>
          <div className="table-wrap" style={{ maxHeight: 320 }}>
            <table className="grid" style={{ width: "100%" }}>
              <thead>
                <tr>
                  <th>Planning time</th>
                  <th>Event</th>
                  <th className="num">On time</th>
                  <th className="num">Late</th>
                  <th className="num">Lines</th>
                  <th className="num">Moved</th>
                </tr>
              </thead>
              <tbody>
                {[...r.history].reverse().map((h, i) => (
                  <tr key={i}>
                    <td>{h.now ? `${h.now.slice(8, 10)}.${h.now.slice(5, 7)}. ${h.now.slice(11, 16)}` : "–"}</td>
                    <td>{TRIGGER[h.trigger] ?? h.trigger}</td>
                    <td className="num">{fmt(h.values.on_time_share, "%")}</td>
                    <td className="num">{fmt(h.values.late_orders, "")}</td>
                    <td className="num">{fmt(h.values.util_lines, "%")}</td>
                    <td className="num">{fmt(h.values.nervousness, "%")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </>
  );
}

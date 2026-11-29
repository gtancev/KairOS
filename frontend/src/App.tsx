import { useCallback, useEffect, useRef, useState } from "react";
import { AlertsReport, api, Job, Scenario, Session } from "./api";
import { Login } from "./components/Login";
import { can, ROLE_LABEL, SessionContext, useSession } from "./session";
import { AdminView } from "./views/AdminView";
import { ScenarioBar } from "./components/ScenarioBar";
import { Icon, Logo } from "./components/Icon";
import { JobsIndicator } from "./components/JobsIndicator";
import { PlanView } from "./views/PlanView";
import { ScheduleView } from "./views/ScheduleView";
import { DataView } from "./views/DataView";
import { DashboardView } from "./views/DashboardView";
import { BoardView } from "./views/BoardView";
import { StockView } from "./views/StockView";
import { KpiView } from "./views/KpiView";
import { AlertsView } from "./views/AlertsView";
import { DispatchView } from "./views/DispatchView";
import { HistoryView } from "./views/HistoryView";
import { InterfacesView } from "./views/InterfacesView";

type Tab = "dashboard" | "history" | "alerts" | "dispatch" | "board" | "stock" | "kpis" | "plan" | "schedule" | "equipment" | "data" | "io" | "admin";

const read = (k: string) => {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
};
const write = (k: string, v: string) => {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* storage unavailable */
  }
};

const OPEN_SESSION: Session = { auth_enabled: false, user: null, permissions: ["read", "plan", "data", "audit", "admin"] };

/** Session gate: sign-in (and forced password change) before the planning app. */
export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [checked, setChecked] = useState(false);
  const refreshSession = useCallback(() => {
    api
      .me()
      .then(setSession)
      .catch(() => setSession(null))
      .finally(() => setChecked(true));
  }, []);
  useEffect(() => {
    refreshSession();
    window.addEventListener("auth-required", refreshSession);
    return () => window.removeEventListener("auth-required", refreshSession);
  }, [refreshSession]);
  if (!checked) return <div className="empty">Loading…</div>;
  if (session?.auth_enabled && (!session.user || session.user.must_change)) return <Login session={session} onDone={setSession} />;
  return (
    <SessionContext.Provider value={session?.auth_enabled ? session : OPEN_SESSION}>
      <Main
        onSignOut={async () => {
          await api.logout().catch(() => undefined);
          refreshSession();
        }}
      />
    </SessionContext.Provider>
  );
}

function Main({ onSignOut }: { onSignOut: () => void }) {
  const session = useSession();
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [current, setCurrent] = useState<string | null>(read("scenario"));
  const [tab, setTab] = useState<Tab>((read("tab") as Tab) || "dashboard");
  const [focus, setFocus] = useState<string | null>(null);
  const [alerts, setAlerts] = useState<AlertsReport | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const prevJobs = useRef<Record<string, string>>({});

  const loadScenarios = useCallback(async () => {
    try {
      const list = await api.scenarios();
      setScenarios(list);
      setCurrent((c) => (c && list.some((s) => s.id === c) ? c : list[0]?.id ?? null));
    } catch (e) {
      setError(String(e));
    }
  }, []);

  useEffect(() => {
    loadScenarios();
  }, [loadScenarios]);
  useEffect(() => {
    if (current) write("scenario", current);
  }, [current]);
  useEffect(() => write("tab", tab), [tab]);

  // poll jobs; when one finishes, refresh scenario metadata and results
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const js = await api.jobs();
        if (!alive) return;
        setJobs(js);
        let finished = false;
        for (const j of js) {
          const before = prevJobs.current[j.id];
          if (before && before !== j.status && (j.status === "done" || j.status === "failed")) finished = true;
          prevJobs.current[j.id] = j.status;
        }
        if (finished) {
          loadScenarios();
          setRefresh((r) => r + 1);
        }
      } catch {
        /* server temporarily unavailable */
      }
    };
    tick();
    const t = setInterval(tick, 2000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [loadScenarios]);

  const scenario = scenarios.find((s) => s.id === current) ?? null;
  // alerts: refreshed with every finished job, data change and every 30 s
  useEffect(() => {
    if (!scenario) return;
    let alive = true;
    const load = () => api.alerts(scenario.id).then((x) => alive && setAlerts(x)).catch(() => undefined);
    load();
    const t = setInterval(load, 30000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [scenario?.id, scenario?.now, scenario?.data_version, refresh]);
  const alertCount = alerts ? alerts.counts.critical + alerts.counts.warning : 0;
  const scenarioJobs = jobs.filter((j) => j.scenario === current);
  const onJob = (j: Job) => {
    prevJobs.current[j.id] = j.status;
    setJobs((js) => [j, ...js]);
  };
  const openOrder = (o: string) => {
    setFocus(o);
    setTab("schedule");
  };

  const NAV: [string, [Tab, string, string][]][] = [
    ["Operations", [["dashboard", "Dashboard", "dashboard"], ["alerts", "Alerts", "alerts"], ["schedule", "Schedule", "schedule"],
      ["equipment", "Equipment", "equipment"],
      ["dispatch", "Dispatch list", "dispatch"], ["board", "Line board", "board"]]],
    ["Monitoring", [["stock", "Stock", "stock"], ["kpis", "KPIs", "kpis"], ["history", "Production history", "history"]]],
    ["Planning", [["plan", "Capacity check", "plan"]]],
    ["Data", [["data", "Master data", "data"], ["io", "SAP interface", "io"]]],
    ...((can(session, "audit") || can(session, "admin")
      ? [["Administration", [["admin", session.auth_enabled ? "Users & audit trail" : "Audit trail", "admin"]]]]
      : []) as [string, [Tab, string, string][]][]),
  ];

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="logo">
          <Logo />
          <div>
            <b>KairOS</b>
            <small>aseptic fill-finish scheduling</small>
          </div>
        </div>
        <nav>
          {NAV.map(([group, items]) => (
            <div key={group} className="nav-group">
              <span>{group}</span>
              {items.map(([k, label, icon]) => (
                <button key={k} className={`nav-item ${tab === k ? "active" : ""}`} onClick={() => setTab(k)}
                  aria-current={tab === k ? "page" : undefined}>
                  <Icon name={icon} />
                  {label}
                  {k === "alerts" && alertCount > 0 && <span className="navcount">{alertCount}</span>}
                </button>
              ))}
            </div>
          ))}
        </nav>
        {session.auth_enabled && session.user && (
          <div className="user">
            <b>{session.user.name}</b>
            {ROLE_LABEL[session.user.role]} · {session.user.username}
            <div>
              <button onClick={onSignOut}>Sign out</button>
            </div>
          </div>
        )}
      </aside>
      <div className="main-col">
      <header className="topbar">
        <ScenarioBar
          scenarios={scenarios}
          current={scenario}
          jobs={scenarioJobs}
          onSelect={setCurrent}
          onChanged={async (id) => {
            await loadScenarios();
            if (id !== undefined) setCurrent(id);
          }}
          onError={setError}
        />
        <div className="spacer" />
        <button className="bell" onClick={() => setTab("alerts")} title="Alerts to act on (critical and warnings)">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
            strokeLinejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9 M10.3 21a1.94 1.94 0 0 0 3.4 0" /></svg>
          {alertCount > 0 ? (
            <span className={`count ${alerts && !alerts.counts.critical ? "warn" : ""}`}>{alertCount}</span>
          ) : (
            "No alerts"
          )}
        </button>
        <JobsIndicator jobs={jobs} scenarios={scenarios} />
      </header>
      <main>
        {error && (
          <div className="banner error" onClick={() => setError(null)}>
            {error} <span className="note">(click to dismiss)</span>
          </div>
        )}
        {!scenario ? (
          <div className="empty">Loading scenarios…</div>
        ) : tab === "history" ? (
          <HistoryView scenario={scenario} refresh={refresh} onError={setError} />
        ) : tab === "alerts" ? (
          <AlertsView scenario={scenario} refresh={refresh} onOpenOrder={openOrder} onError={setError} onChanged={setAlerts} />
        ) : tab === "dispatch" ? (
          <DispatchView scenario={scenario} refresh={refresh} onOpenOrder={openOrder} onError={setError} />
        ) : tab === "board" ? (
          <BoardView scenario={scenario} refresh={refresh} onOpenOrder={openOrder} onError={setError} />
        ) : tab === "stock" ? (
          <StockView scenario={scenario} refresh={refresh} onOpenOrder={openOrder} onError={setError} />
        ) : tab === "kpis" ? (
          <KpiView scenario={scenario} refresh={refresh} onError={setError} />
        ) : tab === "dashboard" ? (
          <DashboardView scenario={scenario} refresh={refresh} onOpenOrder={openOrder} onError={setError} />
        ) : tab === "plan" ? (
          <PlanView
            scenario={scenario}
            jobs={scenarioJobs}
            refresh={refresh}
            onJob={onJob}
            onError={setError}
            onScenario={() => loadScenarios()}
          />
        ) : tab === "equipment" ? (
          <ScheduleView
            key="equipment"
            mode="equipment"
            scenario={scenario}
            jobs={scenarioJobs}
            refresh={refresh}
            focus={focus}
            onFocus={setFocus}
            onJob={onJob}
            onError={setError}
            onScenario={() => loadScenarios()}
          />
        ) : tab === "schedule" ? (
          <ScheduleView
            key="lines"
            scenario={scenario}
            jobs={scenarioJobs}
            refresh={refresh}
            focus={focus}
            onFocus={setFocus}
            onJob={onJob}
            onError={setError}
            onScenario={() => loadScenarios()}
          />
        ) : (
          tab === "data" ? (
            <DataView scenario={scenario} onSaved={() => loadScenarios()} onError={setError} onGoInterfaces={() => setTab("io")} />
          ) : tab === "admin" ? (
            <AdminView scenarios={scenarios} onError={setError} />
          ) : (
            <InterfacesView scenario={scenario} onSaved={() => loadScenarios()} onError={setError} />
          )
        )}
      </main>
      </div>
    </div>
  );
}

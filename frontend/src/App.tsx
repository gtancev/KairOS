import { useCallback, useEffect, useRef, useState } from "react";
import { api, Job, Scenario, Session } from "./api";
import { Login } from "./components/Login";
import { can, ROLE_LABEL, SessionContext, useSession } from "./session";
import { AdminView } from "./views/AdminView";
import { ScenarioBar } from "./components/ScenarioBar";
import { JobsIndicator } from "./components/JobsIndicator";
import { PlanView } from "./views/PlanView";
import { ScheduleView } from "./views/ScheduleView";
import { DataView } from "./views/DataView";
import { DashboardView } from "./views/DashboardView";
import { BoardView } from "./views/BoardView";
import { StockView } from "./views/StockView";
import { KpiView } from "./views/KpiView";
import { InterfacesView } from "./views/InterfacesView";

type Tab = "dashboard" | "board" | "stock" | "kpis" | "plan" | "schedule" | "data" | "io" | "admin";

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
  const scenarioJobs = jobs.filter((j) => j.scenario === current);
  const onJob = (j: Job) => {
    prevJobs.current[j.id] = j.status;
    setJobs((js) => [j, ...js]);
  };
  const openOrder = (o: string) => {
    setFocus(o);
    setTab("schedule");
  };

  return (
    <>
      <header className="topbar">
        <div className="brand">
          Aseptic scheduling<small>shop-floor scheduling</small>
        </div>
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
        <JobsIndicator jobs={jobs} scenarios={scenarios} />
        {session.auth_enabled && session.user && (
          <span className="jobs" title={`signed in as ${session.user.username}`}>
            {session.user.name} · {ROLE_LABEL[session.user.role]}
            <button className="btn small" onClick={onSignOut}>
              Sign out
            </button>
          </span>
        )}
      </header>
      <nav className="tabs">
        {(
          [
            ["dashboard", "Dashboard"],
            ["schedule", "Schedule"],
            ["board", "Line board"],
            ["stock", "Stock"],
            ["kpis", "KPIs"],
            ["plan", "Capacity check"],
            ["data", "Master data"],
            ["io", "SAP interface"],
            ...((can(session, "audit") || can(session, "admin") ? [["admin", session.auth_enabled ? "Admin" : "Audit trail"]] : []) as [Tab, string][]),
          ] as [Tab, string][]
        ).map(([k, label]) => (
          <button key={k} className={`tab ${tab === k ? "active" : ""}`} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </nav>
      <main>
        {error && (
          <div className="banner error" onClick={() => setError(null)}>
            {error} <span className="note">(click to dismiss)</span>
          </div>
        )}
        {!scenario ? (
          <div className="empty">Loading scenarios…</div>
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
        ) : tab === "schedule" ? (
          <ScheduleView
            scenario={scenario}
            jobs={scenarioJobs}
            refresh={refresh}
            focus={focus}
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
    </>
  );
}

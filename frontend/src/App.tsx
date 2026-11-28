import { useCallback, useEffect, useRef, useState } from "react";
import { api, Job, Scenario } from "./api";
import { ScenarioBar } from "./components/ScenarioBar";
import { JobsIndicator } from "./components/JobsIndicator";
import { PlanView } from "./views/PlanView";
import { ScheduleView } from "./views/ScheduleView";
import { DataView } from "./views/DataView";
import { InterfacesView } from "./views/InterfacesView";

type Tab = "plan" | "schedule" | "data" | "io";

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

export default function App() {
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [current, setCurrent] = useState<string | null>(read("scenario"));
  const [tab, setTab] = useState<Tab>((read("tab") as Tab) || "plan");
  const [month, setMonth] = useState<string | null>(null);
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
  const openMonth = (m: string) => {
    setMonth(m);
    setTab("schedule");
  };

  return (
    <>
      <header className="topbar">
        <div className="brand">
          Aseptic scheduling<small>fill-finish planning</small>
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
      </header>
      <nav className="tabs">
        {(
          [
            ["plan", "Tactical plan"],
            ["schedule", "Schedule"],
            ["data", "Master data"],
            ["io", "SAP interface"],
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
        ) : tab === "plan" ? (
          <PlanView
            scenario={scenario}
            jobs={scenarioJobs}
            refresh={refresh}
            onJob={onJob}
            onOpenMonth={openMonth}
            onError={setError}
            onScenario={() => loadScenarios()}
          />
        ) : tab === "schedule" ? (
          <ScheduleView
            scenario={scenario}
            jobs={scenarioJobs}
            refresh={refresh}
            month={month}
            setMonth={setMonth}
            onJob={onJob}
            onError={setError}
            onScenario={() => loadScenarios()}
          />
        ) : (
          tab === "data" ? (
            <DataView scenario={scenario} onSaved={() => loadScenarios()} onError={setError} onGoInterfaces={() => setTab("io")} />
          ) : (
            <InterfacesView scenario={scenario} onSaved={() => loadScenarios()} onError={setError} />
          )
        )}
      </main>
    </>
  );
}

import { Job, Scenario } from "../api";

export function JobsIndicator({ jobs, scenarios }: { jobs: Job[]; scenarios: Scenario[] }) {
  const active = jobs.filter((j) => j.status === "queued" || j.status === "running");
  if (!active.length) {
    return (
      <div className="jobs">
        <span className="status-dot" style={{ background: "var(--ok)" }} />
        Solver idle
      </div>
    );
  }
  const name = (id: string) => scenarios.find((s) => s.id === id)?.name ?? id;
  const run = active.find((j) => j.status === "running");
  const queued = active.length - (run ? 1 : 0);
  return (
    <div className="jobs">
      <span className="spin" />
      {run ? (
        <span>
          Solving {run.kind === "tactical" ? "tactical plan" : (run.params.month ? `schedule ${run.params.month}` : "schedule")} · {name(run.scenario)}
          {run.started ? ` · ${Math.round(Date.now() / 1000 - run.started)}s / ${run.params.time_limit}s` : ""}
        </span>
      ) : (
        <span>Starting…</span>
      )}
      {queued > 0 && <span>· {queued} queued</span>}
    </div>
  );
}

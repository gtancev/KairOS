import { api, Job, Scenario } from "../api";

interface Props {
  scenarios: Scenario[];
  current: Scenario | null;
  jobs: Job[];
  onSelect: (id: string) => void;
  onChanged: (selectId?: string) => void;
  onError: (msg: string) => void;
}

export function ScenarioBar({ scenarios, current, jobs, onSelect, onChanged, onError }: Props) {
  const busy = jobs.some((j) => j.status === "queued" || j.status === "running");

  const duplicate = async () => {
    if (!current) return;
    const name = window.prompt("Name of the new scenario (a copy of the current one):", `${current.name} – copy`);
    if (!name) return;
    try {
      const s = await api.createScenario(name, current.id);
      onChanged(s.id);
    } catch (e) {
      onError(String(e));
    }
  };
  const fresh = async () => {
    const name = window.prompt("Name of the new scenario (fresh synthetic data):", "New scenario");
    if (!name) return;
    try {
      const s = await api.createScenario(name);
      onChanged(s.id);
    } catch (e) {
      onError(String(e));
    }
  };
  const rename = async () => {
    if (!current) return;
    const name = window.prompt("Rename scenario:", current.name);
    if (!name || name === current.name) return;
    try {
      await api.renameScenario(current.id, name);
      onChanged();
    } catch (e) {
      onError(String(e));
    }
  };
  const remove = async () => {
    if (!current) return;
    if (!window.confirm(`Delete scenario "${current.name}" with its data and results? This cannot be undone.`)) return;
    try {
      await api.deleteScenario(current.id);
      onChanged();
    } catch (e) {
      onError(String(e));
    }
  };

  return (
    <>
      <label className="inline">
        Scenario
        <select value={current?.id ?? ""} onChange={(e) => onSelect(e.target.value)} style={{ minWidth: 220 }}>
          {scenarios.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <button className="btn small" onClick={duplicate} disabled={!current} title="Copy this scenario's data into a new scenario">
        Duplicate
      </button>
      <button className="btn small" onClick={fresh} title="New scenario with freshly generated synthetic data">
        New
      </button>
      <button className="btn small" onClick={rename} disabled={!current}>
        Rename
      </button>
      <button
        className="btn small danger"
        onClick={remove}
        disabled={!current || scenarios.length < 2 || busy}
        title={scenarios.length < 2 ? "The last scenario cannot be deleted" : busy ? "A solve is running" : ""}
      >
        Delete
      </button>
    </>
  );
}

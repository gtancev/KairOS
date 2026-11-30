"""A crash inside the solver library (OR-Tools aborts the process on some internal checks) must not take
the server down: the job is retried in a fresh process and, if it keeps crashing, fails with a message."""
from server.jobs import run_job_isolated
from server.store import Store


def _job(tmp_path, crashes):
    st = Store(str(tmp_path))
    sid = st.create("crash")["id"]
    j = st.add_job(sid, "operational", {"time_limit": 5, "simulate_crash": crashes})
    run_job_isolated(str(tmp_path), j["id"])
    return st, sid, st.job(j["id"])


def test_recovers_after_one_crash(tmp_path):
    st, sid, job = _job(tmp_path, 1)
    assert job["status"] == "done"
    notes = st.read_result(sid, "operational")["notes"]
    assert any("stopped unexpectedly and was restarted" in n for n in notes)


def test_fails_cleanly_after_repeated_crashes(tmp_path):
    _, _, job = _job(tmp_path, 3)
    assert job["status"] == "failed"
    assert "stopped unexpectedly" in job["error"]

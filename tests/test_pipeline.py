from pharmasched.data import load_dataset
from pharmasched.operational import solve_operational
from pharmasched.synthetic import generate
from pharmasched.tactical import solve_tactical
from pharmasched.validate import validate


def test_end_to_end(tmp_path):
    generate(tmp_path, "2027-02", 6)
    ds = load_dataset(tmp_path)
    assert len(ds.materials) == 30
    tr = solve_tactical(ds, time_limit_s=30)
    util = tr.utilization
    for r in util.itertuples():
        pool = "LINE" if r.resource in ds.lines else r.resource
        assert r.utilization <= ds.params["tactical_efficiency"][pool] + 1e-6
    month = ds.months()[0]
    batches = tr.batches_in(month)
    assert 20 <= len(batches) <= 45
    res = solve_operational(ds, month, batches, time_limit_s=30, workers=4)
    assert len(res.batches) == len(batches)
    assert validate(ds, res) == []


def test_validator_catches_violation(tmp_path):
    generate(tmp_path, "2027-02", 3)
    ds = load_dataset(tmp_path)
    mats = [m for m in ds.materials if ds.materials[m].fmt == "LYO"][:3]
    res = solve_operational(ds, "2027-02", [(m, "L2") for m in mats], time_limit_s=10, workers=4)
    assert validate(ds, res) == []
    res.batches[0]["fill_e"] += 100  # break the bulk hold and the fill duration
    assert validate(ds, res)

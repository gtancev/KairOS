"""Sign-in, roles, audit trail and the electronic signature on publish."""
import importlib
import sqlite3

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DATA", str(tmp_path))
    monkeypatch.setenv("AUTH_ENABLED", "1")
    import server.main as m

    m = importlib.reload(m)
    m.auth.create_user("admin", "Admin", "admin", "Admin-pass-123", must_change=False)
    return m


def client(m, user=None, pw=None):
    c = TestClient(m.app)
    if user:
        r = c.post("/api/auth/login", json={"username": user, "password": pw})
        assert r.status_code == 200, r.text
    return c


def test_roles_audit_and_signature(app, tmp_path):
    m = app
    anon = client(m)
    assert anon.get("/api/scenarios").status_code == 401
    assert anon.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401

    admin = client(m, "admin", "Admin-pass-123")
    for u, role in (("vera", "viewer"), ("paul", "planner"), ("dana", "data_steward")):
        assert admin.post("/api/users", json={"username": u, "name": u.title(), "role": role,
                                             "password": "Start-pass-123"}).status_code == 200
    assert admin.post("/api/users", json={"username": "weak", "name": "W", "role": "viewer", "password": "short"}).status_code == 400
    sid = m.store.create("auth")["id"]

    # first sign-in: password change required before anything else
    vera = client(m, "vera", "Start-pass-123")
    assert vera.get("/api/scenarios").status_code == 403
    assert vera.post("/api/auth/password", json={"old_password": "Start-pass-123", "new_password": "Vera-pass-456"}).status_code == 200
    assert vera.get("/api/scenarios").status_code == 200
    units = vera.get(f"/api/scenarios/{sid}/data/units").json()
    assert vera.put(f"/api/scenarios/{sid}/data/units", json=units).status_code == 403  # viewer: read only

    paul = client(m, "paul", "Start-pass-123")
    paul.post("/api/auth/password", json={"old_password": "Start-pass-123", "new_password": "Paul-pass-456"})
    assert paul.put(f"/api/scenarios/{sid}/data/units", json=units).status_code == 403  # planner: no master data
    assert paul.get("/api/users").status_code == 403

    dana = client(m, "dana", "Start-pass-123")
    dana.post("/api/auth/password", json={"old_password": "Start-pass-123", "new_password": "Dana-pass-456"})
    units["rows"].append({"unit_id": "LY3", "pool": "LYO", "work_center": "LYOP03"})
    assert dana.put(f"/api/scenarios/{sid}/data/units", json=units).status_code == 200

    # audit trail: who did what, including refused attempts and failed sign-ins; old -> new for master data
    trail = admin.get("/api/audit?limit=100").json()
    assert any(a["username"] == "admin" and a["detail"].get("result") == "failed" for a in trail if "login" in a["action"])
    assert any(a["username"] == "vera" and a["status"] == 403 and "data/units" in a["action"] for a in trail)
    write = next(a for a in trail if a["username"] == "dana" and a["action"] == "PUT data/units")
    assert write["status"] == 200 and write["detail"]["added"] == 1
    assert all("Start-pass" not in str(a["detail"]) for a in trail)  # passwords are never logged
    with pytest.raises(sqlite3.DatabaseError):
        with sqlite3.connect(tmp_path / "security.db") as c:
            c.execute("DELETE FROM audit")

    # publish = electronic signature (password + comment)
    m.store.write_result(sid, "operational", {"month": "window", "batches": []})
    assert paul.post(f"/api/scenarios/{sid}/publish", json={"comment": "ok"}).status_code == 401
    assert paul.post(f"/api/scenarios/{sid}/publish", json={"password": "wrong", "comment": "ok"}).status_code == 401
    assert paul.post(f"/api/scenarios/{sid}/publish", json={"password": "Paul-pass-456", "comment": ""}).status_code == 400
    r = paul.post(f"/api/scenarios/{sid}/publish", json={"password": "Paul-pass-456", "comment": "December released"})
    assert r.status_code == 200
    sig = m.store.read_result(sid, "published")["signature"]
    # the signature is bound to exactly the signed plan
    import hashlib, json as _json
    pub = m.store.read_result(sid, "published")
    body = {k: v for k, v in pub.items() if k != "signature"}
    assert sig["plan_sha256"] == hashlib.sha256(_json.dumps(body, sort_keys=True, separators=(",", ":"),
                                                           default=str).encode()).hexdigest()
    assert sig["by"] == "paul" and sig["comment"] == "December released" and "Approved" in sig["meaning"]

    # deactivated users are signed out
    assert admin.patch("/api/users/paul", json={"active": False}).status_code == 200
    assert paul.get("/api/scenarios").status_code == 401

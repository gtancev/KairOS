"""Users, roles, sessions and the audit trail.

Roles (a user has one):
  viewer        read everything
  planner       plan: solve, process orders, pins/holds/incidents, publish (with signature), roll forward, outbox
  data_steward  master data: edit tables, imports, data ownership, SAP fetch
  admin         everything, plus users

Every change (POST/PUT/PATCH/DELETE) is written to an append-only audit trail with user,
time, action, scenario, outcome and details (for master data: old -> new values).
Passwords: PBKDF2-SHA256 with a per-user salt. Sessions: random token in an HttpOnly cookie,
only its hash is stored.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from pathlib import Path

ROLES = ("viewer", "planner", "data_steward", "admin")
PERMISSIONS = {
    "viewer": {"read"},
    "planner": {"read", "plan"},
    "data_steward": {"read", "data", "audit"},
    "admin": {"read", "plan", "data", "audit", "admin"},
}
SESSION_H = 12
ITERATIONS = 200_000

# (method, path regex) -> permission; first match wins; GET defaults to "read"
RULES = [
    ("*", r"^/api/auth/", "read"),  # own password: every signed-in user
    ("*", r"^/api/users", "admin"),
    ("GET", r"^/api/audit", "audit"),
    ("PUT", r"^/api/scenarios/[^/]+/data/", "data"),
    ("*", r"^/api/scenarios/[^/]+/io/(sources|[^/]+/preview|previews/)", "data"),
    ("POST", r"^/api/scenarios/[^/]+/s4/fetch", "data"),
    ("POST", r"^/api/import-profiles", "data"),
    ("DELETE", r"^/api/scenarios/[^/]+$", "admin"),
    ("*", r"^/api/", "plan"),  # every other change is planning work
]
PUBLIC = {"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me"}


def required_permission(method: str, path: str) -> str | None:
    if path in PUBLIC or not path.startswith("/api/"):
        return None
    if method == "GET":
        for m, rx, perm in RULES:
            if m == "GET" and re.match(rx, path):
                return perm
        if re.match(r"^/api/users", path):
            return "admin"
        return "read"
    for m, rx, perm in RULES:
        if m in ("*", method) and re.match(rx, path):
            return perm
    return "plan"


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS).hex()


class Auth:
    def __init__(self, root: str | Path):
        self.path = Path(root) / "security.db"
        Path(root).mkdir(parents=True, exist_ok=True)
        with self._db() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, name TEXT, role TEXT, salt TEXT,
                    pw TEXT, active INTEGER DEFAULT 1, must_change INTEGER DEFAULT 0, created REAL);
                CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, username TEXT, created REAL, expires REAL);
                CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, username TEXT, role TEXT,
                    method TEXT, path TEXT, action TEXT, scenario TEXT, status INTEGER, detail TEXT);
                CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
                    BEGIN SELECT RAISE(ABORT, 'audit trail is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
                    BEGIN SELECT RAISE(ABORT, 'audit trail is append-only'); END;
            """)

    def _db(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ------------------------------------------------------------------ users
    def has_users(self) -> bool:
        with self._db() as c:
            return c.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0

    def create_user(self, username: str, name: str, role: str, password: str, must_change: bool = True) -> dict:
        if role not in ROLES:
            raise ValueError(f"role must be one of {', '.join(ROLES)}")
        if not re.fullmatch(r"[a-zA-Z0-9._-]{2,40}", username):
            raise ValueError("username: 2-40 letters, digits, . _ -")
        self._check_password(password)
        salt = secrets.token_bytes(16)
        with self._db() as c:
            if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise ValueError("user exists")
            c.execute("INSERT INTO users VALUES(?,?,?,?,?,1,?,?)",
                      (username, name, role, salt.hex(), _hash(password, salt), int(must_change), time.time()))
        return self.user(username)

    @staticmethod
    def _check_password(pw: str) -> None:
        if len(pw) < 10 or pw.lower() == pw or not re.search(r"\d", pw):
            raise ValueError("password: at least 10 characters, with upper- and lower-case letters and a digit")

    def user(self, username: str) -> dict | None:
        with self._db() as c:
            r = c.execute("SELECT username, name, role, active, must_change, created FROM users WHERE username=?",
                          (username,)).fetchone()
        return dict(r) if r else None

    def users(self) -> list:
        with self._db() as c:
            return [dict(r) for r in c.execute("SELECT username, name, role, active, must_change, created FROM users ORDER BY username")]

    def update_user(self, username: str, *, role: str | None = None, active: bool | None = None,
                    name: str | None = None, password: str | None = None) -> dict:
        u = self.user(username)
        if not u:
            raise KeyError(username)
        with self._db() as c:
            if role is not None:
                if role not in ROLES:
                    raise ValueError("unknown role")
                c.execute("UPDATE users SET role=? WHERE username=?", (role, username))
            if active is not None:
                c.execute("UPDATE users SET active=? WHERE username=?", (int(active), username))
                if not active:
                    c.execute("DELETE FROM sessions WHERE username=?", (username,))
            if name is not None:
                c.execute("UPDATE users SET name=? WHERE username=?", (name, username))
            if password is not None:  # reset by an admin: must be changed at next login
                self._check_password(password)
                salt = secrets.token_bytes(16)
                c.execute("UPDATE users SET salt=?, pw=?, must_change=1 WHERE username=?",
                          (salt.hex(), _hash(password, salt), username))
        return self.user(username)

    def verify(self, username: str, password: str) -> bool:
        with self._db() as c:
            r = c.execute("SELECT salt, pw, active FROM users WHERE username=?", (username,)).fetchone()
        if not r or not r["active"]:
            _hash(password, b"x" * 16)  # same work for unknown users
            return False
        return hmac.compare_digest(_hash(password, bytes.fromhex(r["salt"])), r["pw"])

    def change_password(self, username: str, old: str, new: str) -> None:
        if not self.verify(username, old):
            raise ValueError("current password is wrong")
        if old == new:
            raise ValueError("the new password must differ from the current one")
        self._check_password(new)
        salt = secrets.token_bytes(16)
        with self._db() as c:
            c.execute("UPDATE users SET salt=?, pw=?, must_change=0 WHERE username=?", (salt.hex(), _hash(new, salt), username))

    # ------------------------------------------------------------------ sessions
    def login(self, username: str, password: str) -> str | None:
        if not self.verify(username, password):
            return None
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._db() as c:
            c.execute("DELETE FROM sessions WHERE expires < ?", (now,))
            c.execute("INSERT INTO sessions VALUES(?,?,?,?)",
                      (hashlib.sha256(token.encode()).hexdigest(), username, now, now + SESSION_H * 3600))
        return token

    def session_user(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self._db() as c:
            r = c.execute("SELECT username, expires FROM sessions WHERE token=?",
                          (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not r or r["expires"] < time.time():
            return None
        u = self.user(r["username"])
        return u if u and u["active"] else None

    def logout(self, token: str | None) -> None:
        if token:
            with self._db() as c:
                c.execute("DELETE FROM sessions WHERE token=?", (hashlib.sha256(token.encode()).hexdigest(),))

    # ------------------------------------------------------------------ audit trail
    def audit(self, username: str, role: str, method: str, path: str, action: str, scenario: str | None,
              status: int, detail: dict | None) -> None:
        with self._db() as c:
            c.execute("INSERT INTO audit(ts, username, role, method, path, action, scenario, status, detail) "
                      "VALUES(?,?,?,?,?,?,?,?,?)",
                      (time.time(), username, role, method, path, action, scenario, status,
                       json.dumps(detail or {}, default=str)[:20000]))

    def audit_list(self, limit: int = 200, before: int | None = None, user: str | None = None,
                   scenario: str | None = None, text: str | None = None) -> list:
        q, args = "SELECT * FROM audit WHERE 1=1", []
        if before:
            q += " AND id < ?"
            args.append(before)
        if user:
            q += " AND username = ?"
            args.append(user)
        if scenario:
            q += " AND scenario = ?"
            args.append(scenario)
        if text:
            q += " AND (action LIKE ? OR detail LIKE ? OR path LIKE ?)"
            args += [f"%{text}%"] * 3
        q += " ORDER BY id DESC LIMIT ?"
        args.append(min(limit, 1000))
        with self._db() as c:
            rows = [dict(r) for r in c.execute(q, args)]
        for r in rows:
            r["detail"] = json.loads(r["detail"] or "{}")
        return rows


def action_name(method: str, path: str) -> str:
    """Readable action for the audit trail, e.g. 'PUT data/lots' or 'POST publish/2026-12'."""
    p = re.sub(r"^/api/(scenarios/[^/]+/)?", "", path)
    return f"{method} {p or path}"


def scenario_of(path: str) -> str | None:
    m = re.match(r"^/api/scenarios/([^/]+)", path)
    return m.group(1) if m else None


def summarize_body(body: bytes) -> dict:
    if not body:
        return {}
    try:
        data = json.loads(body)
    except ValueError:
        return {"body_bytes": len(body)}
    if isinstance(data, dict):
        data = {k: ("<file content>" if k == "content_base64" else "<hidden>" if "password" in k else v)
                for k, v in data.items()}
        if "rows" in data and isinstance(data["rows"], list):
            data["rows"] = f"<{len(data['rows'])} rows>"
    return {"request": data}

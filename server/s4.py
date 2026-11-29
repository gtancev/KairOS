"""S/4HANA connector (OData V2).

* Reads master and stock data for the tables in s4_config.json and turns it into the
  tool's rows; the result goes through the same preview -> apply path as a file upload.
* Sends outbox entries (process orders) back: CREATE = POST, CHANGE = PATCH header and
  operations, CANCEL = PATCH with the deletion flag.
* Handles OData paging ($top/$skip), the X-CSRF-Token handshake for writes, basic auth
  and sap-client.

Configuration (environment):
  S4_BASE_URL   e.g. https://s4.example.com      (live system)
  S4_USER / S4_PASSWORD, S4_CLIENT (sap-client)
  S4_MOCK=1     use the built-in mock S/4 service instead (demo, tests)
  S4_CONFIG     own mapping file instead of the default s4_config.json
"""
from __future__ import annotations

import base64
import http.cookiejar
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pharmasched.sapmap import NUMBER_COLUMNS, TABLES as SAP, parse_number


class S4Error(RuntimeError):
    pass


def load_config() -> dict:
    return json.loads(Path(os.environ.get("S4_CONFIG", Path(__file__).with_name("s4_config.json"))).read_text())


def mode() -> str:
    if os.environ.get("S4_MOCK", "0") == "1":
        return "mock"
    return "live" if os.environ.get("S4_BASE_URL") else "off"


def odata_date(v) -> str:
    """OData V2 '/Date(1700000000000)/' or ISO -> YYYY-MM-DD."""
    s = str(v or "")
    m = re.match(r"/Date\((-?\d+)", s)
    if m:
        return datetime.fromtimestamp(int(m.group(1)) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    return s[:10]


class S4Connector:
    def __init__(self, base_url: str, user: str | None = None, password: str | None = None, client: str | None = None,
                 config: dict | None = None, transport=None):
        self.base = base_url.rstrip("/")
        self.user, self.password, self.client = user, password, client
        self.cfg = config or load_config()
        self.csrf: str | None = None
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.transport = transport or self._http

    # ------------------------------------------------------------------ HTTP
    def _http(self, method: str, url: str, headers: dict, body: bytes | None):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=60) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()
        except urllib.error.URLError as e:
            raise S4Error(f"cannot reach S/4HANA: {e.reason}") from e

    def _headers(self, extra: dict | None = None) -> dict:
        h = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.user:
            h["Authorization"] = "Basic " + base64.b64encode(f"{self.user}:{self.password or ''}".encode()).decode()
        h.update(extra or {})
        return h

    def _url(self, service: str, path: str, params: dict | None = None) -> str:
        p = dict(params or {})
        if self.client:
            p["sap-client"] = self.client
        q = ("?" + urllib.parse.urlencode(p, quote_via=urllib.parse.quote)) if p else ""
        return f"{self.base}{self.cfg['odata_root']}/{service}/{path}{q}"

    def get_all(self, service: str, entity: str, flt: str | None = None) -> list:
        page = int(self.cfg.get("page_size", 500))
        out, skip = [], 0
        while True:
            params = {"$format": "json", "$top": str(page), "$skip": str(skip)}
            if flt:
                params["$filter"] = flt
            status, _h, body = self.transport("GET", self._url(service, entity, params), self._headers(), None)
            if status != 200:
                raise S4Error(f"GET {service}/{entity}: HTTP {status} {body[:300]!r}")
            d = json.loads(body).get("d", {})
            rows = d.get("results", []) if isinstance(d, dict) else d
            out += rows
            if len(rows) < page:
                return out
            skip += page

    def _fetch_csrf(self, service: str) -> None:
        status, h, body = self.transport("GET", self._url(service, ""), self._headers({"X-CSRF-Token": "Fetch"}), None)
        self.csrf = h.get("x-csrf-token")
        if status >= 400 or not self.csrf:
            raise S4Error(f"no CSRF token from {service}: HTTP {status}")

    def write(self, method: str, service: str, path: str, body: dict) -> dict:
        for attempt in (1, 2):
            if not self.csrf:
                self._fetch_csrf(service)
            status, h, raw = self.transport(method, self._url(service, path), self._headers({"X-CSRF-Token": self.csrf}),
                                            json.dumps(body).encode())
            if status == 403 and h.get("x-csrf-token", "").lower() == "required" and attempt == 1:
                self.csrf = None  # token expired: fetch a new one once
                continue
            if status >= 300:
                raise S4Error(f"{method} {service}/{path}: HTTP {status} {raw[:300]!r}")
            return json.loads(raw).get("d", {}) if raw else {}
        return {}

    def test(self) -> dict:
        t = self.cfg["tables"].get("lots") or next(iter(self.cfg["tables"].values()))
        params = {"$format": "json", "$top": "1"}
        status, _h, body = self.transport("GET", self._url(t["service"], t["entity"], params), self._headers(), None)
        if status != 200:
            raise S4Error(f"HTTP {status} {body[:200]!r}")
        return {"ok": True, "service": t["service"], "entity": t["entity"]}

    # ------------------------------------------------------------------ read tables
    def fetch_rows(self, table: str, plant: str, known: set | None, wc_to_line: dict) -> list:
        """Records of the configured entity -> rows with the tool's columns (only mapped columns)."""
        t = self.cfg["tables"][table]
        recs = self.get_all(t["service"], t["entity"], (t.get("filter") or "").format(plant=plant) or None)
        first = next(iter(t["fields"].values()))
        rows = []
        for r in recs:
            row = {col: r.get(f, "") for f, col in t["fields"].items()}
            for col, (df, tf) in t.get("datetime_fields", {}).items():  # date + time (PT08H30M00S) -> ISO
                dpart = odata_date(r.get(df, ""))
                m = re.match(r"PT(\d+)H(\d+)M", str(r.get(tf, "")))
                row[col] = f"{dpart}T{int(m.group(1)):02d}:{m.group(2)}" if dpart and m else dpart
            for col, vmap in t.get("values", {}).items():
                row[col] = vmap.get(str(row[col]), str(row[col]))
            if t.get("status_flags"):  # booleans per status -> the most advanced one
                row["status"] = next((st for f, st in t["status_flags"] if str(r.get(f, "")).lower() in ("true", "x", "1")),
                                     "CRTD")
            for col in t.get("work_center_columns", []):
                row[col] = wc_to_line.get(str(row[col]), str(row[col]))
            for col in list(row):
                if col in t.get("datetime_fields", {}):
                    continue
                if col == "final":
                    row[col] = "X" if str(row[col]).strip().upper() in ("X", "1", "TRUE") else ""
                elif col == "firmed":
                    row[col] = "X" if str(row[col]).lower() in ("true", "x", "1") else ""
                elif col in ("valid_from", "valid_to", "release_date", "due_date", "start_date"):
                    row[col] = odata_date(row[col])
                elif col == "month":
                    row[col] = odata_date(row[col])[:7]
                elif col in NUMBER_COLUMNS:
                    row[col] = parse_number(row[col])
                else:
                    row[col] = str(row[col]).strip()
            if known is not None and row[t.get("known_column", first)] not in known:
                continue
            rows.append(row)
        if t.get("aggregate") == "sum":
            num = [c for c in t["fields"].values() if c in NUMBER_COLUMNS]
            groups = {}
            for row in rows:
                k = tuple((c, row[c]) for c in row if c not in num)
                g = groups.setdefault(k, {**row, **{c: 0.0 for c in num}})
                for c in num:
                    g[c] += float(row[c] or 0)
            rows = [{**g, **{c: parse_number(g[c]) for c in num}} for g in groups.values()]
        return rows

    # ------------------------------------------------------------------ write process orders
    def send(self, entry: dict) -> dict:
        po = self.cfg["process_orders"]
        p = entry["payload"]
        key = p.get(po.get("key_field", "ManufacturingOrder"))
        if not key:
            raise S4Error(f"outbox entry {entry.get('id')} has no {po.get('key_field', 'ManufacturingOrder')}")
        path = f"{po['entity']}('{key}')"
        if entry["kind"] == "CREATE":
            return self.write(po.get("create", "POST"), po["service"], po["entity"], p) or {"ManufacturingOrder": key}
        if entry["kind"] == "CHANGE":
            head = {k: v for k, v in p.items() if not isinstance(v, list)}
            self.write(po.get("change", "PATCH"), po["service"], path, head)
            op_entity = po.get("operation_entity")
            for op in p.get("to_ProcessOrderOperation", []) if op_entity else []:
                self.write("PATCH", po["service"], f"{op_entity}(ManufacturingOrder='{key}',"
                           f"ManufacturingOrderOperation='{op['ManufacturingOrderOperation']}')", op)
            return {"ManufacturingOrder": key}
        cancel = po.get("cancel", {"method": "PATCH", "body": {"MfgOrderIsToBeDeleted": True}})
        self.write(cancel["method"], po["service"], path, cancel["body"])
        return {"ManufacturingOrder": key, "cancelled": True}


def overlay(table: str, columns: list, current: list, fetched: list, cfg_table: dict) -> list:
    """SAP values on top of the current table (columns SAP does not deliver keep their value).
    New keys get sensible defaults; rows SAP no longer has are removed where configured."""
    key = SAP[table]["key"]
    k = lambda r: tuple(str(r.get(c, "")) for c in key)
    result = {k(r): dict(r) for r in current}
    seen = set()
    today = date.today()
    for f in fetched:
        if table == "lots" and k(f) in seen:  # same batch in a second stock type
            f = {**f, "lot": f"{f['lot']}-{f.get('status', 'X')[:1]}"}
        kk = k(f)
        base = result.get(kk)
        if base is None:
            base = {c: "" for c in columns}
            if table == "lots":
                base["release_date"] = (today + timedelta(days=14) if f.get("status") == "QUALITY" else today).isoformat()
        base.update({c: v for c, v in f.items() if c in columns})
        result[kk] = base
        seen.add(kk)
    rm = cfg_table.get("snapshot_removes")
    if rm is not None:
        for kk, r in list(result.items()):
            if kk not in seen and all(str(r.get(c, "")) in vals for c, vals in rm.items()):
                del result[kk]
    zero = cfg_table.get("zero_missing")
    if zero:
        for kk, r in result.items():
            if kk not in seen:
                r[zero] = "0"
    return list(result.values())


def connector() -> S4Connector | None:
    m = mode()
    if m == "mock":
        from .mock_s4 import MOCK
        return S4Connector("mock://s4", config=load_config(), transport=MOCK.handle)
    if m == "live":
        return S4Connector(os.environ["S4_BASE_URL"], os.environ.get("S4_USER"), os.environ.get("S4_PASSWORD"),
                           os.environ.get("S4_CLIENT"))
    return None

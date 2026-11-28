"""File connector (today) for the SAP S/4HANA interface (later).

Import:   CSV / Excel upload -> normalise (tool or SAP headers) -> preview (change report)
          -> apply (replace or merge) -> import log
Export:   templates / whole workbook (with a Mapping sheet), and the process-order outbox
A future S/4HANA connector implements the same import tables and consumes the same outbox.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
from datetime import datetime

from pharmasched.data import Dataset
from pharmasched.sapmap import SAP_UOM, TABLES, mapping_rows, normalize

STEP_OPERATIONS = [  # tool step -> SAP operation number and text
    ("thaw", "0010", "Thaw drug substance"),
    ("dispensing", "0020", "Dispensing"),
    ("compounding", "0030", "Compounding"),
    ("filling", "0040", "Aseptic filling"),
    ("lyophilisation", "0050", "Lyophilisation"),
    ("inspection", "0060", "Visual inspection"),
    ("assembly", "0070", "Assembly"),
    ("packaging", "0080", "Packaging"),
]


# --------------------------------------------------------------------------- import
def read_upload(filename: str, content_b64: str, table: str | None = None, columns: list | None = None) -> tuple:
    """(rows, delimiter) from a CSV / text (comma, semicolon, tab or |) or Excel file (delimiter None).
    For SAP list exports the header row is found automatically (title lines above it are
    skipped), as are columns without a heading and separator lines."""
    from pharmasched.sapmap import header_score

    raw = base64.b64decode(content_b64)
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        import pandas as pd

        grid = pd.read_excel(io.BytesIO(raw), dtype=str, header=None).fillna("").values.tolist()
        delim = None
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:  # SAP GUI exports are often Windows-1252 (ä, ö, ü, ß in German headings)
            text = raw.decode("cp1252", errors="replace")
        sample = text[:4096]
        delim = max([",", ";", "\t", "|"], key=sample.count)
        grid = list(csv.reader(io.StringIO(text), delimiter=delim))
    grid = [[str(c).strip() for c in row] for row in grid]
    grid = [row for row in grid if any(row) and not all(set(c) <= set("-=_ ") for c in row)]
    if not grid:
        return [], delim
    h = 0
    if table:
        scores = [header_score(table, row, columns or []) for row in grid[:25]]
        if max(scores) > 0:
            h = scores.index(max(scores))
    header = grid[h]
    keep = [i for i, c in enumerate(header) if c]
    seen, names = {}, []
    for i in keep:  # duplicate headings get a suffix so no column is lost silently
        n = header[i]
        seen[n] = seen.get(n, 0) + 1
        names.append(n if seen[n] == 1 else f"{n} ({seen[n]})")
    rows = [{n: (row[i] if i < len(row) else "") for n, i in zip(names, keep)} for row in grid[h + 1:]]
    return rows, delim


def diff(table: str, current: list, new: list, mode: str) -> dict:
    """Change report by key: added / changed / removed (removed only for replace).
    New rows may carry only some columns: the others keep their current value
    (and are empty for new keys)."""
    key = TABLES.get(table, {}).get("key") or (list((current or new)[0].keys())[:1] if (current or new) else [])
    k = lambda r: tuple(str(r.get(c, "")) for c in key)
    cur = {k(r): r for r in current}
    cols = list(current[0].keys()) if current else list(dict.fromkeys(c for r in new for c in r))
    nw = {}
    for r in new:
        kk = k(r)
        base = cur.get(kk) or {c: "" for c in cols}
        nw[kk] = {**base, **r}
    added = [r for kk, r in nw.items() if kk not in cur]
    def same(a, b) -> bool:  # "3.0" and "3" are the same quantity
        if str(a) == str(b):
            return True
        try:
            return abs(float(a) - float(b)) < 1e-9
        except (TypeError, ValueError):
            return False

    changed = []
    for kk, r in nw.items():
        if kk in cur:
            fields = {c: (cur[kk].get(c, ""), v) for c, v in r.items() if not same(cur[kk].get(c, ""), v)}
            if fields:
                changed.append({"key": list(kk), "fields": fields})
    removed = [r for kk, r in cur.items() if kk not in nw] if mode == "replace" else []
    if mode == "merge":
        merged = dict(cur)
        merged.update(nw)
        result = list(merged.values())
    else:
        result = list(nw.values())
    return {"key": key, "added": added, "changed": changed, "removed": removed, "rows": result,
            "duplicates": len(new) - len(nw)}


# --------------------------------------------------------------------------- export
def table_file(columns: list, rows: list, fmt: str, sheet: str) -> bytes:
    if fmt == "xlsx":
        import pandas as pd

        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            pd.DataFrame(rows, columns=columns).to_excel(xw, sheet_name=sheet[:31], index=False)
            _mapping_sheet(xw, only=sheet)
        return buf.getvalue()
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode("utf-8")


def workbook(tables: dict) -> bytes:
    """All tables in one Excel file, plus the SAP mapping. tables: name -> {columns, rows}."""
    import pandas as pd

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, t in tables.items():
            pd.DataFrame(t["rows"], columns=t["columns"]).to_excel(xw, sheet_name=name[:31], index=False)
        _mapping_sheet(xw)
    return buf.getvalue()


def _mapping_sheet(xw, only: str | None = None):
    import pandas as pd

    rows = [r for r in mapping_rows() if only is None or r["table"] == only]
    pd.DataFrame(rows).to_excel(xw, sheet_name="SAP mapping", index=False)


# --------------------------------------------------------------------------- outbox
def _split(iso: str):
    d = datetime.fromisoformat(iso)
    return d.strftime("%Y-%m-%d"), d.strftime("%H:%M:%S")


def order_payload(ds: Dataset, b: dict) -> dict:
    """A process order in the shape of the S/4HANA process order API (A2X)."""
    mat = ds.materials[b["material"]]
    steps = {s["step"]: s for s in b["steps"]}
    ops = []
    for step, op, text in STEP_OPERATIONS:
        s = steps.get(step)
        if not s:
            continue
        sd, st = _split(s["start"])
        ed, et = _split(s["end"])
        ops.append({"ManufacturingOrderOperation": op, "MfgOrderOperationText": text,
                    "WorkCenter": ds.work_center(s["resource"]),
                    "OpPlannedStartDate": sd, "OpPlannedStartTime": st,
                    "OpPlannedEndDate": ed, "OpPlannedEndTime": et})
    first, last = b["steps"][0]["start"], max(s["end"] for s in b["steps"])
    sd, st = _split(first)
    ed, et = _split(last)
    return {
        "ManufacturingOrder": b["order_no"],
        "ManufacturingOrderType": ds.params.get("order_type", "PI01"),
        "Material": b["material"],
        "ProductionPlant": ds.params.get("plant", "1000"),
        "ProductionVersion": ds.prod_versions.get(b["material"], {}).get(b["line_id"], ""),
        "MfgOrderPlannedTotalQty": str(mat.batch_units),
        "ProductionUnit": SAP_UOM.get("pc", "ST"),
        "MfgOrderPlannedStartDate": sd, "MfgOrderPlannedStartTime": st,
        "MfgOrderPlannedEndDate": ed, "MfgOrderPlannedEndTime": et,
        "to_ProcessOrderOperation": ops,
    }


def signature(payload: dict) -> str:
    return hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


def outbox_entries(ds: Dataset, published: dict, orders_doc: dict | None, state: dict, existing: list) -> tuple:
    """New outbox entries after a publish. state: order_no -> last queued signature.
    Open entries for the same order are updated in place (an open CREATE stays a CREATE)."""
    now = datetime.now().isoformat(timespec="seconds")
    open_by_order = {e["order_no"]: e for e in existing if e["status"] == "open"}
    added, updated = [], 0
    for b in published.get("batches", []):
        p = order_payload(ds, b)
        sig = signature(p)
        if state.get(b["order_no"]) == sig:
            continue
        kind = "CHANGE" if b["order_no"] in state else "CREATE"
        e = open_by_order.get(b["order_no"])
        if e:
            e.update({"payload": p, "updated": now, "kind": e["kind"] if e["kind"] == "CREATE" else kind})
            updated += 1
        else:
            added.append({"id": f"{b['order_no']}-{len(existing) + len(added) + 1}", "created": now, "kind": kind,
                          "order_no": b["order_no"], "month": published.get("month"), "status": "open", "payload": p})
        state[b["order_no"]] = sig
    for o in (orders_doc or {}).get("orders", []):
        if o.get("status") == "cancelled" and state.get(o["order_no"]) not in (None, "CANCELLED"):
            added.append({"id": f"{o['order_no']}-{len(existing) + len(added) + 1}", "created": now, "kind": "CANCEL",
                          "order_no": o["order_no"], "month": published.get("month"), "status": "open",
                          "payload": {"ManufacturingOrder": o["order_no"], "reason": o.get("reject_reason", "")}})
            state[o["order_no"]] = "CANCELLED"
    return added, updated


def outbox_csv(entries: list) -> bytes:
    """Flat CSV: one row per operation (header data repeated)."""
    out = io.StringIO()
    cols = ["entry", "kind", "ManufacturingOrder", "ManufacturingOrderType", "Material", "ProductionPlant",
            "ProductionVersion", "MfgOrderPlannedTotalQty", "ProductionUnit", "ManufacturingOrderOperation",
            "MfgOrderOperationText", "WorkCenter", "OpPlannedStartDate", "OpPlannedStartTime", "OpPlannedEndDate",
            "OpPlannedEndTime", "reason"]
    w = csv.DictWriter(out, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for e in entries:
        p = e["payload"]
        head = {"entry": e["id"], "kind": e["kind"], **{k: v for k, v in p.items() if not isinstance(v, list)}}
        ops = p.get("to_ProcessOrderOperation") or [{}]
        for op in ops:
            w.writerow({**head, **op})
    return out.getvalue().encode("utf-8")

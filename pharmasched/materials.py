"""Component lots reserved to process orders (pegging) and material readiness.

Each process order explodes its bill of materials. Components are drawn from lots
first-expiry-first-out by QC release date (FIFO). Batches the tactical plan puts in
earlier months draw first, so a month's orders see the stock that will really be
left. A step may start once every component it consumes is released.
"""
from __future__ import annotations

from datetime import datetime

from .data import Dataset


def _lot_pool(ds: Dataset) -> dict:
    pool = {}
    for lot in sorted((l for l in ds.lots if l.usable), key=lambda l: (l.release_date, l.lot)):
        pool.setdefault(lot.component, []).append([lot.lot, lot.qty, lot.release_date])
    return pool


def _draw(pool: dict, component: str, qty: float):
    used, left = [], qty
    for entry in pool.get(component, []):
        if left <= 1e-9:
            break
        take = min(entry[1], left)
        if take > 1e-9:
            entry[1] -= take
            left -= take
            used.append({"lot": entry[0], "qty": round(take, 3), "release_date": entry[2]})
    return used, max(left, 0.0)


def reserve(ds: Dataset, month: str, orders: list, prior_plan: list | None = None) -> dict:
    """Reserve lots for the orders of `month`.

    orders: [(order_no, material)] in priority order (earlier orders draw first).
    prior_plan: [(month, material, batches)] from the tactical plan; batches in months
    before `month` consume stock before these orders do.
    Returns {order_no: [item, ...]} where item = {component, description, kind, uom, step,
    qty, lots: [{lot, qty, release_date}], shortage, ready (datetime or None if short)}.
    """
    pool = _lot_pool(ds)
    for mon, mat, n in sorted(prior_plan or []):
        if mon >= month:
            continue
        for b in ds.bom.get(mat, []):
            _draw(pool, b.component, b.qty * n)
    out = {}
    for order_no, mat in orders:
        items = []
        for b in ds.bom.get(mat, []):
            used, short = _draw(pool, b.component, b.qty)
            comp = ds.components.get(b.component)
            items.append({
                "component": b.component,
                "description": comp.description if comp else b.component,
                "kind": comp.kind if comp else "",
                "uom": comp.uom if comp else "",
                "step": b.step,
                "qty": b.qty,
                "lots": used,
                "shortage": round(short, 3),
                "ready": None if short > 1e-6 else max((u["release_date"] for u in used), default=datetime.min),
            })
        out[order_no] = items
    return out


def step_ready(items: list) -> dict:
    """{step: datetime} = when all components of that step are released.
    None for a step with a shortage (cannot run until more stock is planned)."""
    ready = {}
    for it in items:
        cur = ready.get(it["step"], datetime.min)
        if cur is None or it["ready"] is None:
            ready[it["step"]] = None
        else:
            ready[it["step"]] = max(cur, it["ready"])
    return ready


def all_released(items: list):
    """Release date of the last lot the batch uses (needed for QA batch release)."""
    dates = [u["release_date"] for it in items for u in it["lots"]]
    if any(it["ready"] is None for it in items):
        return None
    return max(dates, default=None)

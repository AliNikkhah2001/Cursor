"""Normalize dashboard usage events into public model and day totals.

Raw events can carry user ids. Only model, token, spend, kind, and day are kept.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from .planmath import num


def _model_name(item: dict[str, Any]) -> str:
    for key in ("model", "modelIntent", "modelName"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:120]
    return "unknown"


def _first_num(item: dict[str, Any], nested: dict[str, Any], *keys: str) -> Optional[float]:
    for key in keys:
        if key in item and num(item.get(key)) is not None:
            return num(item.get(key))
        if key in nested and num(nested.get(key)) is not None:
            return num(nested.get(key))
    return None


def _token_block(item: dict[str, Any]) -> dict[str, Any]:
    nested = item.get("tokenUsage") if isinstance(item.get("tokenUsage"), dict) else {}
    return {
        "inputTokens": _first_num(item, nested, "inputTokens"),
        "outputTokens": _first_num(item, nested, "outputTokens"),
        "cacheReadTokens": _first_num(item, nested, "cacheReadTokens"),
        "cacheWriteTokens": _first_num(item, nested, "cacheWriteTokens"),
        "totalCents": _first_num(item, nested, "totalCents"),
    }


def day_of(timestamp: Any) -> Optional[str]:
    n = num(timestamp)
    if n is None:
        return None
    if n > 1e12:
        n = n / 1000.0
    try:
        return datetime.fromtimestamp(n, timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def _is_headless(item: dict[str, Any]) -> bool:
    if item.get("isHeadless") is True:
        return True
    kind = str(item.get("kind") or "")
    return "HEADLESS" in kind or "API_KEY" in kind


def aggregated_rows(body: Any) -> Optional[list[dict[str, Any]]]:
    """None when the payload is not a measurement. [] when the call succeeded with no rows."""
    if not isinstance(body, dict):
        return None
    containers = ("aggregations", "aggregatedUsageEvents", "usageEvents", "models", "data")
    if body.get("error") and not any(k in body for k in containers):
        return None
    rows: list[dict[str, Any]] = []
    saw = False
    for key in containers:
        if key not in body:
            continue
        saw = True
        val = body.get(key)
        if isinstance(val, list):
            rows.extend(x for x in val if isinstance(x, dict))
        elif isinstance(val, dict):
            for model, meta in val.items():
                if isinstance(meta, dict):
                    rows.append({"model": str(model), **meta})
    if saw:
        return rows
    return None


def filtered_page(body: Any) -> tuple[Optional[list[dict[str, Any]]], Optional[int]]:
    if not isinstance(body, dict):
        return None, None
    if body.get("error") and "usageEventsDisplay" not in body and "totalUsageEventsCount" not in body:
        return None, None
    if "usageEventsDisplay" not in body and "usageEvents" not in body and "totalUsageEventsCount" not in body:
        return None, None
    rows = body.get("usageEventsDisplay")
    if rows is None:
        rows = body.get("usageEvents")
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        return None, None
    total = body.get("totalUsageEventsCount")
    total_n = int(total) if isinstance(total, int) else (int(total) if isinstance(total, float) and total == int(total) else None)
    return [r for r in rows if isinstance(r, dict)], total_n


def _blank_model(name: str, source: str) -> dict[str, Any]:
    return {
        "model": name,
        "inputTokens": None,
        "outputTokens": None,
        "cacheReadTokens": None,
        "cacheWriteTokens": None,
        "totalCents": None,
        "chargedCents": None,
        "requests": None,
        "source": source,
    }


def _add(slot: dict[str, Any], key: str, value: Optional[float]) -> None:
    if value is None:
        return
    if slot[key] is None:
        slot[key] = value
    else:
        slot[key] = float(slot[key]) + float(value)


def rollup_models(rows: list[dict[str, Any]], source: str, *, count_each: bool) -> list[dict[str, Any]]:
    acc: dict[str, dict[str, Any]] = {}
    for item in rows:
        name = _model_name(item)
        slot = acc.setdefault(name, _blank_model(name, source))
        tokens = _token_block(item)
        for key in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens", "totalCents"):
            _add(slot, key, tokens[key])
        charged = num(item.get("chargedCents"))
        if charged is None:
            charged = tokens["totalCents"]
        _add(slot, "chargedCents", charged)
        if count_each:
            _add(slot, "requests", 1)
        else:
            count = num(item.get("requestCount"))
            if count is None:
                count = num(item.get("requests"))
            if count is None:
                count = num(item.get("count"))
            _add(slot, "requests", count)
    return sorted(acc.values(), key=lambda r: (-(r["chargedCents"] or 0), r["model"]))


def rollup_days(rows: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    acc: dict[tuple[str, str], dict[str, Any]] = {}
    for item in rows:
        day = day_of(item.get("timestamp") or item.get("time") or item.get("date"))
        if not day:
            continue
        name = _model_name(item)
        slot = acc.setdefault((day, name), {
            "day": day,
            "model": name,
            "chargedCents": None,
            "tokens": None,
            "requests": None,
            "source": source,
        })
        tokens = _token_block(item)
        charged = num(item.get("chargedCents"))
        if charged is None:
            charged = tokens["totalCents"]
        _add(slot, "chargedCents", charged)
        token_sum = None
        for key in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens"):
            val = tokens[key]
            if val is None:
                continue
            token_sum = (token_sum or 0) + val
        _add(slot, "tokens", token_sum)
        _add(slot, "requests", 1)
    return sorted(acc.values(), key=lambda r: (r["day"], r["model"]))


def headless_totals(rows: list[dict[str, Any]], source: str) -> dict[str, Any]:
    events = 0
    cents = None
    for item in rows:
        if not _is_headless(item):
            continue
        events += 1
        charged = num(item.get("chargedCents"))
        if charged is None:
            charged = _token_block(item)["totalCents"]
        if charged is not None:
            cents = (cents or 0) + charged
    return {"events": events, "chargedCents": cents, "source": source}


def manual_model_rows(manual: Optional[dict[str, Any]]) -> Optional[list[dict[str, Any]]]:
    if not isinstance(manual, dict) or "models" not in manual:
        return None
    rows = manual.get("models")
    if not isinstance(rows, list):
        return None
    out = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        name = item.get("model")
        if not isinstance(name, str) or not name.strip():
            continue
        out.append({
            "model": name.strip()[:120],
            "inputTokens": num(item.get("inputTokens")),
            "outputTokens": num(item.get("outputTokens")),
            "cacheReadTokens": num(item.get("cacheReadTokens")),
            "cacheWriteTokens": num(item.get("cacheWriteTokens")),
            "totalCents": num(item.get("totalCents") if item.get("totalCents") is not None else item.get("cents")),
            "chargedCents": num(item.get("chargedCents") if item.get("chargedCents") is not None else item.get("cents")),
            "requests": num(item.get("requests")),
            "source": "manual",
        })
    return out


def sum_charged(models: Optional[list[dict[str, Any]]]) -> Optional[float]:
    if models is None:
        return None
    total = None
    for row in models:
        cents = row.get("chargedCents")
        if cents is None:
            cents = row.get("totalCents")
        if cents is None:
            continue
        total = (total or 0) + float(cents)
    if total is None and models == []:
        return 0.0
    return total

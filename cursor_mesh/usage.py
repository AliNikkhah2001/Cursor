"""Sample Cursor usage for the currently logged-in account."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from . import identity, safestorage
from .config import MeshConfig
from .identity import Identity


def get_access_token() -> str:
    sealed = identity.read_item("cursorAuth/accessToken")
    if not sealed:
        raise RuntimeError("cursorAuth/accessToken missing — is Cursor signed in?")
    return safestorage.decrypt_safe_storage(sealed)


def jwt_payload(token: str) -> dict[str, Any]:
    import base64
    part = token.split(".")[1]
    pad = "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part + pad))


def session_cookie(token: str) -> str:
    sub = jwt_payload(token)["sub"]
    return f"WorkosCursorSessionToken={quote(f'{sub}::{token}', safe='')}"


def _request_json(url: str, cookie: str, data: Optional[bytes] = None) -> Any:
    headers = {
        "Cookie": cookie,
        "User-Agent": "cursor-mesh/0.1",
        "Accept": "application/json",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            if not body:
                return None
            return json.loads(body)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{url} -> HTTP {e.code}: {e.read()[:200]!r}") from e


def fetch_usage_summary(cookie: str) -> dict[str, Any]:
    return _request_json("https://cursor.com/api/usage-summary", cookie)


def fetch_aggregated_events(cookie: str, start_ms: int, end_ms: int) -> dict[str, Any]:
    payload = json.dumps({
        "teamId": 0,
        "startDate": start_ms,
        "endDate": end_ms,
    }).encode()
    try:
        return _request_json(
            "https://cursor.com/api/dashboard/get-aggregated-usage-events",
            cookie,
            data=payload,
        ) or {}
    except RuntimeError:
        # Endpoint shape drifts; keep summary-only samples usable
        return {"error": "aggregated_events_unavailable"}


def extract_plan_metrics(summary: dict[str, Any]) -> dict[str, Any]:
    individual = summary.get("individualUsage") or {}
    plan = individual.get("plan") or {}
    return {
        "membershipType": summary.get("membershipType"),
        "billingCycleStart": summary.get("billingCycleStart"),
        "billingCycleEnd": summary.get("billingCycleEnd"),
        "isUnlimited": summary.get("isUnlimited", False),
        "autoPercentUsed": plan.get("autoPercentUsed"),
        "apiPercentUsed": plan.get("apiPercentUsed"),
        "totalPercentUsed": plan.get("totalPercentUsed"),
        "planUsedCents": plan.get("used"),
        "planLimitCents": plan.get("limit"),
        "planRemainingCents": plan.get("remaining"),
        "displayAuto": summary.get("autoModelSelectedDisplayMessage"),
        "displayApi": summary.get("namedModelSelectedDisplayMessage"),
    }


def summarize_models(events: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize aggregated events into [{model, cents, tokens, requests}]."""
    out: list[dict[str, Any]] = []
    if not isinstance(events, dict):
        return out

    # Observed shapes vary; collect common containers
    candidates = []
    for key in ("aggregations", "usageEvents", "events", "models", "data"):
        val = events.get(key)
        if isinstance(val, list):
            candidates.extend(val)
        elif isinstance(val, dict):
            for model, meta in val.items():
                if isinstance(meta, dict):
                    candidates.append({"model": model, **meta})

    for item in candidates:
        if not isinstance(item, dict):
            continue
        model = (
            item.get("model")
            or item.get("modelName")
            or item.get("name")
            or item.get("kind")
            or "unknown"
        )
        cents = item.get("chargedCents") or item.get("costCents") or item.get("cents") or 0
        tokens = item.get("tokens") or item.get("totalTokens") or 0
        requests = item.get("requestsCosts") or item.get("requests") or item.get("count") or 0
        out.append({
            "model": str(model),
            "cents": float(cents) if cents is not None else 0,
            "tokens": float(tokens) if tokens is not None else 0,
            "requests": float(requests) if requests is not None else 0,
        })
    return out


def sample_usage(cfg: MeshConfig, ident: Identity) -> dict[str, Any]:
    if not ident.known_machine:
        raise RuntimeError(
            f"Hostname {ident.hostname!r} is not in config.machines — add it before sampling."
        )
    if not ident.known_account or not ident.account:
        raise RuntimeError(
            f"Logged-in email {ident.email!r} does not match config.accounts — "
            f"set match_email for this account."
        )

    token = get_access_token()
    cookie = session_cookie(token)
    summary = fetch_usage_summary(cookie)

    end_ms = int(time.time() * 1000)
    start_iso = summary.get("billingCycleStart")
    try:
        start_ms = int(
            datetime.fromisoformat(start_iso.replace("Z", "+00:00")).timestamp() * 1000
        ) if start_iso else end_ms - 7 * 86400_000
    except Exception:
        start_ms = end_ms - 7 * 86400_000

    events = fetch_aggregated_events(cookie, start_ms, end_ms)
    models = summarize_models(events)
    plan = extract_plan_metrics(summary)

    now = datetime.now(timezone.utc).isoformat()
    report = {
        "version": 1,
        "sampledAt": now,
        "machineId": ident.machine.id if ident.machine else "unknown",
        "machineLabel": ident.machine.label if ident.machine else ident.hostname,
        "hostname": ident.hostname,
        "accountId": ident.account.id,
        "handle": ident.account.handle,
        "role": ident.account.role,
        "email": ident.email,  # private report only; stripped on publish
        "plan": plan,
        "models": models,
        "rawSummary": summary,
        "rawEvents": events,
    }
    return report


def save_report(cfg: MeshConfig, report: dict[str, Any]) -> Path:
    day = report["sampledAt"][:10]
    out_dir = cfg.private_dir / "usage" / "reports" / day
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{report['machineId']}_{report['accountId']}.json"
    path.write_text(json.dumps(report, indent=2))
    # also write "latest" pointer for merge
    latest_dir = cfg.private_dir / "usage" / "latest"
    latest_dir.mkdir(parents=True, exist_ok=True)
    latest = latest_dir / f"{report['machineId']}_{report['accountId']}.json"
    latest.write_text(json.dumps(report, indent=2))
    return path

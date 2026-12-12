"""Sample Cursor usage for the account the access token belongs to."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import api, identity, safestorage
from .api import ProbeResult
from .config import MeshConfig
from .doctor import render_doctor
from .events import aggregated_rows, headless_totals, manual_model_rows, rollup_days, rollup_models
from .identity import Identity
from .localstats import collect_ai_tracking, collect_chats
from .planmath import apply_manual, build_plan_fields
from .redact import redact
from .store import load_manual, machine_dir, now_iso, write_machine


def get_access_token() -> str:
    sealed = identity.read_item("cursorAuth/accessToken")
    if not sealed:
        raise RuntimeError("cursorAuth/accessToken missing — is Cursor signed in?")
    return safestorage.decrypt_safe_storage(sealed)


def _events_doc(probe: ProbeResult, manual: Optional[dict[str, Any]], sampled_at: str) -> dict[str, Any]:
    errors = list(probe.errors)
    models = None
    by_day = None
    headless = None
    source = None
    truncated = False
    if probe.aggregated_ok:
        rows = aggregated_rows(probe.aggregated) or []
        models = rollup_models(rows, "api:aggregated", count_each=False)
        source = "api:aggregated"
    if probe.filtered_ok and probe.filtered_events is not None:
        if models is None:
            models = rollup_models(probe.filtered_events, "api:filtered", count_each=True)
            source = "api:filtered"
        by_day = rollup_days(probe.filtered_events, "api:filtered")
        headless = headless_totals(probe.filtered_events, "api:filtered")
        truncated = probe.filtered_truncated
        if truncated:
            errors.append("filtered usage events truncated; day totals are partial")
    if models is None:
        manual_rows = manual_model_rows(manual)
        if manual_rows is not None:
            models = manual_rows
            source = "manual"
    return {
        "version": 1,
        "sampledAt": sampled_at,
        "source": source,
        "models": models,
        "byDay": by_day,
        "headless": headless,
        "truncated": truncated,
        "errors": [redact(e) for e in errors],
    }


def _local_docs(sampled_at: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    ai = collect_ai_tracking()
    chats = collect_chats()
    local = {
        "version": 1,
        "sampledAt": sampled_at,
        "source": "local" if ai.get("aiCode") is not None or ai.get("commits") is not None or chats.get("totalChats") is not None else None,
        "aiCode": ai.get("aiCode"),
        "commits": ai.get("commits"),
        "errors": [redact(e) for e in (ai.get("errors") or []) + (chats.get("errors") or [])],
    }
    chat_doc = {
        "version": 1,
        "sampledAt": sampled_at,
        "source": "local" if chats.get("totalChats") is not None else None,
        "totalChats": chats.get("totalChats"),
        "byModel": chats.get("byModel"),
        "byDay": chats.get("byDay"),
        "byProject": chats.get("byProject"),
        "byMode": chats.get("byMode"),
        "errors": [redact(e) for e in (chats.get("errors") or [])],
    }
    projects = {
        "version": 1,
        "sampledAt": sampled_at,
        "source": "local" if chats.get("projects") is not None else None,
        "projects": chats.get("projects"),
        "errors": [redact(e) for e in (chats.get("errors") or [])],
    }
    return local, chat_doc, projects


def collect_sample(
    cfg: MeshConfig,
    ident: Identity,
    *,
    transport: Optional[api.Transport] = None,
    max_pages: int = 20,
) -> tuple[Path, ProbeResult, dict[str, Any], str]:
    """Write this machine's folder. Returns (folder, probe, plan, match status)."""
    if not ident.known_machine or not ident.machine:
        raise RuntimeError(
            f"Hostname {ident.hostname!r} is not in config.machines — add it before sampling."
        )
    token = get_access_token()
    probe = api.probe_account(token, transport=transport, max_pages=max_pages)
    match = identity.compare_emails(ident.email, probe.token_email)
    account, label_source = identity.account_for_sample(cfg, ident.email, probe.token_email)
    if account is None:
        raise RuntimeError(
            "The access token's account does not match any match_email "
            f"(token vs cached email: {match}). Run: cursor-mesh doctor"
        )
    # Drop the address before anything is formatted for disk.
    probe.token_email = None

    manual = load_manual(cfg.manual_usage_path)
    plan = build_plan_fields(
        probe.summary,
        probe.period,
        period_ok=probe.period_ok,
        summary_ok=probe.summary_ok,
        period_source=probe.period_source,
    )
    plan = apply_manual(plan, manual)
    if plan.get("displayMessage"):
        plan["displayMessage"] = redact(str(plan["displayMessage"]))
    sampled_at = now_iso()
    usage = {
        "version": 2,
        "sampledAt": sampled_at,
        "accountId": account.id,
        "handle": account.handle,
        "role": account.role,
        "machineId": ident.machine.id,
        "machineLabel": ident.machine.label,
        "tokenEmailMatch": match,
        "accountLabelSource": label_source,
        **plan,
        "errors": [redact(e) for e in probe.errors],
        "endpoints": probe.public_endpoints(),
    }
    local, chats, projects = _local_docs(sampled_at)
    events = _events_doc(probe, manual, sampled_at)
    folder = machine_dir(cfg.public_dir / "data", account.id, ident.machine.id)
    write_machine(folder, {
        "usage": usage,
        "events": events,
        "local": local,
        "chats": chats,
        "projects": projects,
    })
    return folder, probe, usage, match


def write_local_only(cfg: MeshConfig, ident: Identity, error: str) -> Optional[Path]:
    """Usage failed: still write local stats/chats/projects so the page shows real local numbers."""
    if not ident.machine or not ident.account:
        return None
    sampled_at = now_iso()
    local, chats, projects = _local_docs(sampled_at)
    folder = machine_dir(cfg.public_dir / "data", ident.account.id, ident.machine.id)
    folder.mkdir(parents=True, exist_ok=True)
    from .store import _dump, _write_checked
    _write_checked(folder / "local-stats.json", _dump(local))
    _write_checked(folder / "chats.json", _dump(chats))
    _write_checked(folder / "projects.json", _dump(projects))
    return folder


def format_sample_line(usage: dict[str, Any]) -> str:
    def one(label: str, key: str, source_key: str) -> str:
        val = usage.get(key)
        if val is None:
            return f"{label}: no data"
        return f"{label}: {val} source={usage.get(source_key)}"

    lines = [
        one("percent", "percent", "percentSource"),
        one("included spend cents", "includedSpendCents", "includedSpendSource"),
        f"token vs cached email: {usage.get('tokenEmailMatch')}",
    ]
    for err in usage.get("errors") or []:
        lines.append(f"error: {err}")
    return "\n".join(lines)


def run_doctor(cfg: Optional[MeshConfig], *, transport: Optional[api.Transport] = None) -> int:
    token = get_access_token()
    cached = identity.read_item("cursorAuth/cachedEmail")
    probe = api.probe_account(token, transport=transport, max_pages=1)
    match = identity.compare_emails(cached, probe.token_email)
    if cfg is None:
        config_account = "config not loaded"
    else:
        account, _source = identity.account_for_sample(cfg, cached, probe.token_email)
        config_account = f"matched {account.handle}" if account else "unmatched"
    plan = build_plan_fields(
        probe.summary,
        probe.period,
        period_ok=probe.period_ok,
        summary_ok=probe.summary_ok,
        period_source=probe.period_source,
    )
    if cfg is not None:
        plan = apply_manual(plan, load_manual(cfg.manual_usage_path))
    probe.token_email = None
    text = render_doctor(probe, plan, match=match, config_account=config_account)
    print(text)
    if match == "no match":
        print(
            "WARNING: the access token and the cached Cursor email are different accounts. "
            "Samples are labeled from the token.",
            file=sys.stderr,
        )
    return 0


def save_report(cfg: MeshConfig, report: dict[str, Any]) -> Path:
    """Private archive of a public sample. Strips nothing further; the sample is already public-safe."""
    day = str(report.get("sampledAt") or datetime.now(timezone.utc).isoformat())[:10]
    out_dir = cfg.private_dir / "usage" / "reports" / day
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{report.get('machineId')}_{report.get('accountId')}.json"
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path

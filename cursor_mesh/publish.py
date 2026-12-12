"""Merge private usage reports into public metrics.json and push Pages."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import gitutil, pace
from .config import MeshConfig

SECRET_PATTERNS = [
    re.compile(r"cursor-safe-storage:", re.I),
    re.compile(r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\."),  # JWT
    re.compile(r"WorkosCursorSessionToken", re.I),
    re.compile(r"-----BEGIN "),
    re.compile(r"/home/[^/\s\"]+/"),
    re.compile(r"/Users/[^/\s\"]+/"),
]


def _assert_public_safe(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in {"email", "accesstoken", "refreshtoken", "cookie", "rawsummary", "rawevents"}:
                raise ValueError(f"Refusing to publish private field: {path}.{k}")
            _assert_public_safe(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _assert_public_safe(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        for pat in SECRET_PATTERNS:
            if pat.search(obj):
                raise ValueError(f"Secret-shaped string at {path}: matched {pat.pattern}")


def load_latest_reports(cfg: MeshConfig) -> list[dict[str, Any]]:
    latest = cfg.private_dir / "usage" / "latest"
    if not latest.exists():
        return []
    reports = []
    for path in sorted(latest.glob("*.json")):
        try:
            reports.append(json.loads(path.read_text()))
        except (json.JSONDecodeError, OSError):
            continue
    return reports


def categorize_project(cfg: MeshConfig, project_id: str = "", project_path: str = "") -> str:
    for rule in cfg.project_rules:
        if rule.match_remote and rule.match_remote in (project_id or ""):
            return rule.category
        if rule.match_path and rule.match_path.replace("*", "") in (project_path or ""):
            # simplistic substring match for paths with optional wildcards stripped
            return rule.category
        if rule.match_path and "*" in rule.match_path:
            import fnmatch
            if fnmatch.fnmatch(project_path or "", rule.match_path):
                return rule.category
    return "uncategorized"


def sanitize_report(report: dict[str, Any]) -> dict[str, Any]:
    plan = report.get("plan") or {}
    models = []
    for m in report.get("models") or []:
        models.append({
            "model": m.get("model"),
            "cents": m.get("cents"),
            "tokens": m.get("tokens"),
            "requests": m.get("requests"),
        })
    sampled = report.get("sampledAt")
    return {
        "sampledAt": sampled,
        "lastUpdated": sampled,
        "machineId": report.get("machineId"),
        "machineLabel": report.get("machineLabel"),
        "accountId": report.get("accountId"),
        "handle": report.get("handle"),
        "role": report.get("role"),
        "plan": {
            "membershipType": plan.get("membershipType"),
            "billingCycleStart": plan.get("billingCycleStart"),
            "billingCycleEnd": plan.get("billingCycleEnd"),
            "isUnlimited": plan.get("isUnlimited"),
            "autoPercentUsed": plan.get("autoPercentUsed"),
            "apiPercentUsed": plan.get("apiPercentUsed"),
            "totalPercentUsed": plan.get("totalPercentUsed"),
            "planUsedCents": plan.get("planUsedCents"),
            "planLimitCents": plan.get("planLimitCents"),
            "planRemainingCents": plan.get("planRemainingCents"),
            "displayAuto": plan.get("displayAuto"),
            "displayApi": plan.get("displayApi"),
        },
        "models": models,
    }


def collect_recent_activity(cfg: MeshConfig, limit: int = 20) -> list[dict[str, Any]]:
    """Read cursaves meta sidecars for sanitized recent chat titles."""
    snaps = cfg.cursaves_home / "snapshots"
    if not snaps.exists():
        return []
    metas = []
    for meta in snaps.glob("*/*.meta.json"):
        try:
            data = json.loads(meta.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        project_id = data.get("projectIdentifier") or meta.parent.name
        category = categorize_project(cfg, project_id=project_id, project_path=data.get("sourceProjectPath") or "")
        metas.append({
            "projectId": project_id,
            "title": data.get("name") or "Untitled",
            "messageCount": data.get("messageCount"),
            "exportedAt": data.get("exportedAt"),
            "machine": data.get("sourceMachine"),
            "category": category,
        })
    metas.sort(key=lambda m: m.get("exportedAt") or "", reverse=True)
    return metas[:limit]


def build_metrics(cfg: MeshConfig) -> dict[str, Any]:
    reports = load_latest_reports(cfg)
    sanitized = [sanitize_report(r) for r in reports]

    # Prefer newest report per accountId for pace
    by_account: dict[str, dict[str, Any]] = {}
    for r in sanitized:
        aid = r.get("accountId") or ""
        prev = by_account.get(aid)
        if not prev or (r.get("sampledAt") or "") > (prev.get("sampledAt") or ""):
            by_account[aid] = r
    account_latest = list(by_account.values())

    # Model rollup
    model_totals: dict[str, dict[str, float]] = {}
    for r in sanitized:
        for m in r.get("models") or []:
            name = str(m.get("model") or "unknown")
            slot = model_totals.setdefault(name, {"cents": 0.0, "tokens": 0.0, "requests": 0.0})
            slot["cents"] += float(m.get("cents") or 0)
            slot["tokens"] += float(m.get("tokens") or 0)
            slot["requests"] += float(m.get("requests") or 0)
    models = [
        {"model": k, **v} for k, v in sorted(model_totals.items(), key=lambda kv: -kv[1]["cents"])
    ]

    # Machine rollup + lastUpdated (newest sample seen on that machine)
    machines: dict[str, dict[str, Any]] = {}
    for r in sanitized:
        mid = r.get("machineId") or "unknown"
        slot = machines.setdefault(mid, {
            "machineId": mid,
            "label": r.get("machineLabel"),
            "accounts": [],
            "samples": 0,
            "lastUpdated": None,
            "byAccount": {},
        })
        slot["samples"] += 1
        sampled = r.get("sampledAt") or ""
        if sampled and (not slot["lastUpdated"] or sampled > slot["lastUpdated"]):
            slot["lastUpdated"] = sampled
        h = r.get("handle")
        if h and h not in slot["accounts"]:
            slot["accounts"].append(h)
        if h:
            prev = slot["byAccount"].get(h)
            if not prev or sampled > prev:
                slot["byAccount"][h] = sampled

    # Per configured account: lastUpdated even if missing a fresh sample
    configured_accounts = []
    for acct in cfg.accounts:
        latest = by_account.get(acct.id)
        if latest:
            configured_accounts.append(latest)
        else:
            configured_accounts.append({
                "accountId": acct.id,
                "handle": acct.handle,
                "role": acct.role,
                "sampledAt": None,
                "lastUpdated": None,
                "machineId": None,
                "machineLabel": None,
                "plan": {},
                "models": [],
                "stale": True,
            })

    # lastSeen matrix: every account × machine pair we have ever sampled
    last_seen = []
    for r in sanitized:
        last_seen.append({
            "accountId": r.get("accountId"),
            "handle": r.get("handle"),
            "machineId": r.get("machineId"),
            "machineLabel": r.get("machineLabel"),
            "lastUpdated": r.get("sampledAt"),
        })
    last_seen.sort(key=lambda x: x.get("lastUpdated") or "", reverse=True)

    # Category burn placeholder: equal split of used% by role until finer attribution exists
    category_burn: dict[str, float] = {name: 0.0 for name in cfg.categories}
    for r in account_latest:
        used = pace.used_percent(r.get("plan") or {})
        role = r.get("role") or "personal"
        # map role onto category share bucket when names align
        if role in category_burn:
            category_burn[role] += used / max(len(account_latest), 1)
        elif "personal" in category_burn:
            category_burn["personal"] += used / max(len(account_latest), 1)

    pace_data = pace.compute_pace(cfg, account_latest, category_burn_today=category_burn)
    recent = collect_recent_activity(cfg)

    generated = datetime.now(timezone.utc).isoformat()
    metrics = {
        "version": 1,
        "generatedAt": generated,
        "lastUpdated": generated,
        "show": cfg.dashboard_show,
        "accounts": configured_accounts,
        "machines": list(machines.values()),
        "lastSeen": last_seen,
        "models": models,
        "pace": pace_data,
        "recent": recent,
    }
    _assert_public_safe(metrics)
    return metrics


def pages_out_dir(cfg: MeshConfig) -> Path:
    """Directory that holds index.html + metrics.json (often public_dir/docs)."""
    if cfg.pages_subdir:
        return cfg.public_dir / cfg.pages_subdir
    return cfg.public_dir


def seed_pages(cfg: MeshConfig, pages_src: Path) -> None:
    out = pages_out_dir(cfg)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "style.css", "app.js"):
        src = pages_src / name
        if src.exists():
            shutil.copy2(src, out / name)


def publish_metrics(cfg: MeshConfig, pages_src: Path, push_remote: bool = True) -> Path:
    gitutil.ensure_repo(cfg.public_dir, remote=cfg.public_pages_remote)
    seed_pages(cfg, pages_src)
    metrics = build_metrics(cfg)
    out = pages_out_dir(cfg) / "metrics.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(metrics, indent=2))
    gitutil.commit_all(
        cfg.public_dir,
        f"[{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}Z] update metrics",
    )
    if push_remote and cfg.public_pages_remote:
        gitutil.push(cfg.public_dir)
    return out

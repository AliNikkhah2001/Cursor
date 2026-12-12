"""Move docs/reports samples into data/<account>/<machine>/.

The old files stored usage-summary's 0% reading. That 0 is kept only as an
unconfirmed note. The displayed percent stays null until a current-period
sample measures it. Chat titles from metrics.json are not copied.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .store import machine_dir, write_machine


def legacy_usage(report: dict[str, Any], *, source_name: str) -> dict[str, Any]:
    plan = report.get("plan") or {}
    pct = plan.get("totalPercentUsed")
    used = plan.get("planUsedCents")
    unconfirmed = None
    if pct == 0 and (used == 0 or used is None):
        unconfirmed = {
            "totalPercentUsed": 0,
            "planUsedCents": 0 if used == 0 else None,
            "note": "usage-summary reported 0; not used as the displayed percent",
        }
        percent = None
        percent_source = None
        included = None
        included_source = None
    else:
        percent = pct if isinstance(pct, (int, float)) else None
        percent_source = "api:usage-summary" if percent is not None else None
        included = used if isinstance(used, (int, float)) and used != 0 else None
        included_source = "api:usage-summary" if included is not None else None
        if isinstance(used, (int, float)) and used == 0 and percent not in (0, None):
            included = None
            included_source = None
    limit = plan.get("planLimitCents")
    return {
        "version": 2,
        "sampledAt": report.get("sampledAt"),
        "accountId": report.get("accountId"),
        "handle": report.get("handle"),
        "role": report.get("role"),
        "machineId": report.get("machineId"),
        "machineLabel": report.get("machineLabel"),
        "percent": percent,
        "percentSource": percent_source,
        "percentMeasuredAt": report.get("sampledAt") if percent is not None else None,
        "autoPercent": plan.get("autoPercentUsed") if isinstance(plan.get("autoPercentUsed"), (int, float)) and plan.get("autoPercentUsed") not in (0,) else None,
        "autoPercentSource": "api:usage-summary" if isinstance(plan.get("autoPercentUsed"), (int, float)) and plan.get("autoPercentUsed") not in (0,) else None,
        "apiPercent": plan.get("apiPercentUsed") if isinstance(plan.get("apiPercentUsed"), (int, float)) and plan.get("apiPercentUsed") not in (0,) else None,
        "apiPercentSource": "api:usage-summary" if isinstance(plan.get("apiPercentUsed"), (int, float)) and plan.get("apiPercentUsed") not in (0,) else None,
        "includedSpendCents": included,
        "includedSpendSource": included_source,
        "totalSpendCents": None,
        "totalSpendSource": None,
        "limitCents": limit if isinstance(limit, (int, float)) else None,
        "limitSource": "api:usage-summary" if isinstance(limit, (int, float)) else None,
        "limitMeasuredAt": report.get("sampledAt") if isinstance(limit, (int, float)) else None,
        "onDemandSpendCents": None,
        "onDemandSpendSource": None,
        "billingCycleStart": plan.get("billingCycleStart"),
        "billingCycleEnd": plan.get("billingCycleEnd"),
        "billingCycleSource": "api:usage-summary" if plan.get("billingCycleStart") or plan.get("billingCycleEnd") else None,
        "cycleMeasuredAt": report.get("sampledAt") if plan.get("billingCycleEnd") else None,
        "membershipType": plan.get("membershipType"),
        "membershipSource": "api:usage-summary" if plan.get("membershipType") else None,
        "isUnlimited": plan.get("isUnlimited"),
        "displayMessage": None,
        "migratedFrom": source_name,
        "unconfirmedUsageSummary": unconfirmed,
        "errors": [],
        "endpoints": [],
    }


def _empty_events(sampled_at: str | None) -> dict[str, Any]:
    return {
        "version": 1,
        "sampledAt": sampled_at,
        "source": None,
        "models": None,
        "byDay": None,
        "headless": None,
        "truncated": False,
        "errors": ["not collected in the legacy sample"],
    }


def _empty_local(sampled_at: str | None, what: str) -> dict[str, Any]:
    return {
        "version": 1,
        "sampledAt": sampled_at,
        "source": None,
        "errors": [f"{what} was not collected in the legacy sample"],
    }


def migrate_reports(reports_dir: Path, data_dir: Path) -> list[Path]:
    written: list[Path] = []
    if not reports_dir.exists():
        return written
    for path in sorted(reports_dir.glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        account = str(report.get("accountId") or "")
        machine = str(report.get("machineId") or "")
        usage = legacy_usage(report, source_name=f"docs/reports/{path.name}")
        sampled = usage.get("sampledAt")
        folder = machine_dir(data_dir, account, machine)
        # Migration is a one-time import. Do not append a second history line
        # if this folder was already imported.
        if (folder / "usage.json").exists():
            continue
        docs = {
            "usage": usage,
            "events": _empty_events(sampled),
            "local": {
                **_empty_local(sampled, "local stats"),
                "aiCode": None,
                "commits": None,
            },
            "chats": {
                **_empty_local(sampled, "chats"),
                "totalChats": None,
                "byModel": None,
                "byDay": None,
                "byProject": None,
                "byMode": None,
            },
            "projects": {
                **_empty_local(sampled, "projects"),
                "projects": None,
            },
        }
        write_machine(folder, docs)
        # history_line is written by write_machine from the fresh usage doc.
        written.append(folder)
    return written

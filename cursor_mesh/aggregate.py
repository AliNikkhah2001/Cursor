"""Build the public dashboard from data/<account>/<machine>/ folders.

Missing measurements stay null. A stored 0 is a real 0. Plan numbers are
per account (newest measurement across that account's machines). Local
stats are per machine and are summed, because each machine only records
its own editor.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .events import sum_charged
from .renewal import build_renewal_pace
from .secretscan import assert_clean
from .store import SAFE_SEGMENT, read_json

METRIC_FILES = ("usage.json", "events.json", "local-stats.json", "chats.json", "projects.json")


def _stamp(doc: Optional[dict[str, Any]], *keys: str) -> str:
    if not doc:
        return ""
    for key in keys:
        val = doc.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def _newer(a: str, b: str) -> bool:
    return a >= b


def load_tree(data_dir: Path) -> list[dict[str, Any]]:
    if not data_dir.exists():
        return []
    rows = []
    for account in sorted(p for p in data_dir.iterdir() if p.is_dir() and SAFE_SEGMENT.match(p.name)):
        for machine in sorted(p for p in account.iterdir() if p.is_dir() and SAFE_SEGMENT.match(p.name)):
            rows.append({
                "accountId": account.name,
                "machineId": machine.name,
                "usage": read_json(machine / "usage.json"),
                "events": read_json(machine / "events.json"),
                "local": read_json(machine / "local-stats.json"),
                "chats": read_json(machine / "chats.json"),
                "projects": read_json(machine / "projects.json"),
                "status": read_json(machine / "status.json"),
            })
    return rows


def _pick(docs: list[dict[str, Any]], value_key: str, time_keys: tuple[str, ...]) -> Optional[dict[str, Any]]:
    best = None
    best_t = ""
    for doc in docs:
        if not doc or doc.get(value_key) is None:
            continue
        stamp = _stamp(doc, *time_keys)
        if best is None or _newer(stamp, best_t):
            best = doc
            best_t = stamp
    return best


def _account_blocks(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in samples:
        grouped.setdefault(row["accountId"], []).append(row)
    accounts = []
    for account_id, rows in sorted(grouped.items()):
        usages = [r["usage"] for r in rows if r.get("usage")]
        events = [r["events"] for r in rows if r.get("events")]
        percent_doc = _pick(usages, "percent", ("percentMeasuredAt", "sampledAt"))
        spend_doc = _pick(usages, "includedSpendCents", ("spendMeasuredAt", "sampledAt"))
        total_doc = _pick(usages, "totalSpendCents", ("totalSpendMeasuredAt", "sampledAt"))
        limit_doc = _pick(usages, "limitCents", ("limitMeasuredAt", "sampledAt"))
        auto_doc = _pick(usages, "autoPercent", ("autoPercentMeasuredAt", "sampledAt"))
        api_doc = _pick(usages, "apiPercent", ("apiPercentMeasuredAt", "sampledAt"))
        od_doc = _pick(usages, "onDemandSpendCents", ("onDemandMeasuredAt", "sampledAt"))
        key_doc = _pick(usages, "apiKeySpendCents", ("apiKeyMeasuredAt", "sampledAt"))
        member_doc = _pick(usages, "membershipType", ("membershipMeasuredAt", "sampledAt"))
        cycle_doc = _pick(usages, "billingCycleEnd", ("cycleMeasuredAt", "sampledAt")) or _pick(
            usages, "billingCycleStart", ("cycleMeasuredAt", "sampledAt")
        )
        event_doc = _pick(events, "models", ("modelsMeasuredAt", "sampledAt"))
        latest = max(usages, key=lambda u: u.get("sampledAt") or "", default=None)
        handle = (latest or {}).get("handle") or account_id
        role = (latest or {}).get("role")
        model_spend = sum_charged(event_doc.get("models")) if event_doc else None
        model_source = None
        if event_doc and event_doc.get("models") is not None:
            model_source = event_doc.get("source") or "api"
        machines = []
        for row in rows:
            usage = row.get("usage") or {}
            machines.append({
                "machineId": row["machineId"],
                "machineLabel": usage.get("machineLabel"),
                "sampledAt": usage.get("sampledAt"),
                "percent": usage.get("percent"),
                "percentSource": usage.get("percentSource"),
            })
        machines.sort(key=lambda m: m.get("sampledAt") or "", reverse=True)
        last_updated = max((m.get("sampledAt") or "" for m in machines), default="") or None
        accounts.append({
            "accountId": account_id,
            "handle": handle,
            "role": role,
            "percent": None if percent_doc is None else percent_doc.get("percent"),
            "percentSource": None if percent_doc is None else percent_doc.get("percentSource"),
            "percentMeasuredAt": None if percent_doc is None else (
                percent_doc.get("percentMeasuredAt") or percent_doc.get("sampledAt")
            ),
            "autoPercent": None if auto_doc is None else auto_doc.get("autoPercent"),
            "autoPercentSource": None if auto_doc is None else auto_doc.get("autoPercentSource"),
            "apiPercent": None if api_doc is None else api_doc.get("apiPercent"),
            "apiPercentSource": None if api_doc is None else api_doc.get("apiPercentSource"),
            "includedSpendCents": None if spend_doc is None else spend_doc.get("includedSpendCents"),
            "includedSpendSource": None if spend_doc is None else spend_doc.get("includedSpendSource"),
            "totalSpendCents": None if total_doc is None else total_doc.get("totalSpendCents"),
            "totalSpendSource": None if total_doc is None else total_doc.get("totalSpendSource"),
            "limitCents": None if limit_doc is None else limit_doc.get("limitCents"),
            "limitSource": None if limit_doc is None else limit_doc.get("limitSource"),
            "onDemandSpendCents": None if od_doc is None else od_doc.get("onDemandSpendCents"),
            "onDemandSpendSource": None if od_doc is None else od_doc.get("onDemandSpendSource"),
            "apiKeySpendCents": None if key_doc is None else key_doc.get("apiKeySpendCents"),
            "apiKeySpendSource": None if key_doc is None else key_doc.get("apiKeySpendSource"),
            "modelSpendCents": model_spend,
            "modelSpendSource": model_source,
            "membershipType": None if member_doc is None else member_doc.get("membershipType"),
            "membershipSource": None if member_doc is None else member_doc.get("membershipSource"),
            "billingCycleStart": None if cycle_doc is None else cycle_doc.get("billingCycleStart"),
            "billingCycleEnd": None if cycle_doc is None else cycle_doc.get("billingCycleEnd"),
            "billingCycleSource": None if cycle_doc is None else cycle_doc.get("billingCycleSource"),
            "lastUpdated": last_updated,
            "machines": machines,
            "errors": (latest or {}).get("errors") or [],
        })
    return accounts


def _newest_row(rows: list[dict[str, Any]], key: str) -> Optional[dict[str, Any]]:
    """Newest sample on a machine whose local file measured `key`.

    Local databases belong to the machine, not the Cursor account. Summing
    every account folder on that machine would count the same chats twice.
    """
    best = None
    best_t = ""
    for row in rows:
        doc = row.get(key)
        if not doc:
            continue
        if key == "chats" and doc.get("totalChats") is None:
            continue
        if key == "projects" and doc.get("projects") is None:
            continue
        if key == "local" and doc.get("aiCode") is None and doc.get("commits") is None:
            continue
        stamp = doc.get("sampledAt") or ""
        if best is None or stamp >= best_t:
            best = row
            best_t = stamp
    return best


def _machine_blocks(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in samples:
        grouped.setdefault(row["machineId"], []).append(row)
    out = []
    for machine_id, rows in sorted(grouped.items()):
        label = None
        accounts = []
        stamps = []
        for row in rows:
            usage = row.get("usage") or {}
            label = label or usage.get("machineLabel")
            if usage.get("handle") and usage["handle"] not in accounts:
                accounts.append(usage["handle"])
            if usage.get("sampledAt"):
                stamps.append(usage["sampledAt"])
        local_row = _newest_row(rows, "local")
        chat_row = _newest_row(rows, "chats")
        local = (local_row or {}).get("local") or {}
        chats = (chat_row or {}).get("chats") or {}
        ai_total = None
        if local.get("aiCode") is not None:
            ai_total = sum(int(item.get("records") or 0) for item in local.get("aiCode") or [])
        commit_total = None
        if local.get("commits") is not None:
            commit_total = sum(int(item.get("commits") or 0) for item in local.get("commits") or [])
        chats_total = chats.get("totalChats") if chats else None
        out.append({
            "machineId": machine_id,
            "label": label,
            "accounts": accounts,
            "lastUpdated": max(stamps) if stamps else None,
            "chats": chats_total,
            "chatsSource": "local" if chats_total is not None else None,
            "aiCodeRecords": ai_total,
            "aiCodeSource": "local" if ai_total is not None else None,
            "commits": commit_total,
            "commitsSource": "local" if commit_total is not None else None,
        })
    return out


def _sync_status(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per machine x account: last tick attempt, failure, chat sync counts."""
    out = []
    for row in samples:
        st = row.get("status") or {}
        usage = row.get("usage") or {}
        chat = st.get("chatSync") or {}
        out.append({
            "accountId": row["accountId"],
            "machineId": row["machineId"],
            "handle": usage.get("handle"),
            "attemptedAt": st.get("attemptedAt"),
            "ok": st.get("ok") if st else None,
            "stage": st.get("stage"),
            "error": st.get("error"),
            "lastSampleAt": usage.get("sampledAt"),
            "chatsExported": chat.get("exported"),
            "chatsChanged": chat.get("changed", chat.get("exported")),
            "chatsExportedTotal": chat.get("exportedTotal"),
            "chatsPendingImport": chat.get("pendingImport"),
            "importState": chat.get("importState"),
            "importedCount": chat.get("importedCount"),
            "importedAt": chat.get("importedAt"),
            "importDeferredUntil": chat.get("deferredUntil"),
            "importError": chat.get("importError"),
            "chatSyncError": chat.get("error"),
        })
    out.sort(key=lambda r: (r["machineId"], r["accountId"]))
    return out


def build_metrics(data_dir: Path) -> dict[str, Any]:
    samples = load_tree(data_dir)
    accounts = _account_blocks(samples)
    machines = _machine_blocks(samples)

    # One events file per account: the newest measurement, not a sum across machines.
    model_spend = []
    by_account_events: dict[str, dict[str, Any]] = {}
    for row in samples:
        events = row.get("events")
        if not events or events.get("models") is None:
            continue
        prev = by_account_events.get(row["accountId"])
        stamp = _stamp(events, "modelsMeasuredAt", "sampledAt")
        if prev is None or stamp >= prev["_stamp"]:
            by_account_events[row["accountId"]] = {"_stamp": stamp, "events": events, "accountId": row["accountId"]}
    day_spend = []
    for account_id, holder in sorted(by_account_events.items()):
        events = holder["events"]
        source = events.get("source") or "api"
        for model in events.get("models") or []:
            model_spend.append({
                "accountId": account_id,
                "model": model.get("model"),
                "chargedCents": model.get("chargedCents"),
                "totalCents": model.get("totalCents"),
                "inputTokens": model.get("inputTokens"),
                "outputTokens": model.get("outputTokens"),
                "cacheReadTokens": model.get("cacheReadTokens"),
                "cacheWriteTokens": model.get("cacheWriteTokens"),
                "requests": model.get("requests"),
                "source": model.get("source") or source,
            })
        if events.get("byDay") is not None:
            for day in events.get("byDay") or []:
                day_spend.append({
                    "kind": "spend",
                    "day": day.get("day"),
                    "accountId": account_id,
                    "model": day.get("model"),
                    "chargedCents": day.get("chargedCents"),
                    "tokens": day.get("tokens"),
                    "requests": day.get("requests"),
                    "source": day.get("source") or source,
                })

    by_machine: dict[str, list[dict[str, Any]]] = {}
    for row in samples:
        by_machine.setdefault(row["machineId"], []).append(row)

    ai_code = []
    commit_days = []
    chat_days = []
    projects = []
    for machine_id, rows in sorted(by_machine.items()):
        local_row = _newest_row(rows, "local")
        chat_row = _newest_row(rows, "chats")
        proj_row = _newest_row(rows, "projects")
        local = (local_row or {}).get("local") or {}
        if local.get("aiCode") is not None:
            for item in local.get("aiCode") or []:
                ai_code.append({
                    "machineId": machine_id,
                    "day": item.get("day"),
                    "model": item.get("model"),
                    "records": item.get("records"),
                    "source": "local",
                })
        if local.get("commits") is not None:
            for item in local.get("commits") or []:
                commit_days.append({
                    "kind": "commits",
                    "day": item.get("day"),
                    "machineId": machine_id,
                    "commits": item.get("commits"),
                    "linesAdded": item.get("linesAdded"),
                    "composerLinesAdded": item.get("composerLinesAdded"),
                    "tabLinesAdded": item.get("tabLinesAdded"),
                    "source": "local",
                })
        chats = (chat_row or {}).get("chats") or {}
        if chats.get("byDay") is not None:
            for item in chats.get("byDay") or []:
                chat_days.append({
                    "kind": "chat",
                    "day": item.get("day"),
                    "machineId": machine_id,
                    "model": item.get("model"),
                    "project": item.get("project"),
                    "chats": item.get("chats"),
                    "linesAdded": item.get("linesAdded"),
                    "linesRemoved": item.get("linesRemoved"),
                    "source": "local",
                })
        proj = (proj_row or {}).get("projects") or {}
        if proj.get("projects") is not None:
            for item in proj.get("projects") or []:
                projects.append({
                    "project": item.get("project"),
                    "machineId": machine_id,
                    "chats": item.get("chats"),
                    "linesAdded": item.get("linesAdded"),
                    "linesRemoved": item.get("linesRemoved"),
                    "source": item.get("source") or "local",
                })

    known_percents = [a["percent"] for a in accounts if a.get("percent") is not None]
    pace = None
    if known_percents:
        used = sum(float(p) for p in known_percents)
        capacity = 100.0 * len(known_percents)
        ends = [a.get("billingCycleEnd") for a in accounts if a.get("percent") is not None and a.get("billingCycleEnd")]
        pace = {
            "accountsWithPercent": len(known_percents),
            "combinedUsedPercentPoints": used,
            "combinedCapacityPercentPoints": capacity,
            "cycleEnd": min(ends) if ends else None,
            "source": "api",
        }
    renewal = build_renewal_pace(accounts)
    if renewal is not None and pace is not None:
        pace = {
            **pace,
            "accountsWithCycle": renewal["accountsWithCycle"],
            "combinedRemainingQuotaPercentPoints": renewal["combinedRemainingQuotaPercentPoints"],
            "combinedTimePassedPercentPoints": renewal["combinedTimePassedPercentPoints"],
            "combinedTimeRemainingPercentPoints": renewal["combinedTimeRemainingPercentPoints"],
            "combinedPaceDeltaPercentPoints": renewal["combinedPaceDeltaPercentPoints"],
            "combinedSecondsRemaining": renewal["combinedSecondsRemaining"],
            "accounts": renewal["accounts"],
            "computedAt": renewal["computedAt"],
        }
    elif renewal is not None:
        pace = {
            "accountsWithPercent": renewal["accountsWithCycle"],
            "combinedUsedPercentPoints": renewal["combinedUsedPercentPoints"],
            "combinedCapacityPercentPoints": renewal["combinedCapacityPercentPoints"],
            "cycleEnd": min(
                (r["billingCycleEnd"] for r in renewal["accounts"]),
                default=None,
            ),
            "source": "api",
            **{k: renewal[k] for k in (
                "accountsWithCycle",
                "combinedRemainingQuotaPercentPoints",
                "combinedTimePassedPercentPoints",
                "combinedTimeRemainingPercentPoints",
                "combinedPaceDeltaPercentPoints",
                "combinedSecondsRemaining",
                "accounts",
                "computedAt",
            )},
        }

    generated = datetime.now(timezone.utc).isoformat()
    return {
        "version": 2,
        "generatedAt": generated,
        "accounts": accounts,
        "machines": machines,
        "syncStatus": _sync_status(samples),
        "projects": projects,
        "modelSpend": model_spend,
        "aiCode": ai_code,
        "days": day_spend + commit_days + chat_days,
        "spend": {
            "byAccount": [
                {
                    "accountId": a["accountId"],
                    "handle": a["handle"],
                    "includedSpendCents": a["includedSpendCents"],
                    "includedSpendSource": a["includedSpendSource"],
                    "totalSpendCents": a["totalSpendCents"],
                    "totalSpendSource": a["totalSpendSource"],
                    "onDemandSpendCents": a["onDemandSpendCents"],
                    "onDemandSpendSource": a["onDemandSpendSource"],
                    "apiKeySpendCents": a["apiKeySpendCents"],
                    "apiKeySpendSource": a["apiKeySpendSource"],
                    "modelSpendCents": a["modelSpendCents"],
                    "modelSpendSource": a["modelSpendSource"],
                    "limitCents": a["limitCents"],
                    "limitSource": a["limitSource"],
                }
                for a in accounts
            ]
        },
        "pace": pace,
    }


def build_site(data_dir: Path, out_dir: Path, pages_src: Path) -> Path:
    """Scan data/, write metrics.json and the static page. Does not commit."""
    assert_clean(data_dir)
    metrics = build_metrics(data_dir)
    text = json.dumps(metrics, indent=2, sort_keys=True) + "\n"
    assert_clean_text = text
    from .secretscan import scan_text, SecretsFound
    found = scan_text(assert_clean_text, "metrics.json")
    if found:
        raise SecretsFound(found)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "style.css", "app.js"):
        src = pages_src / name
        if src.exists():
            shutil.copy2(src, out_dir / name)
    out = out_dir / "metrics.json"
    out.write_text(text, encoding="utf-8")
    return out

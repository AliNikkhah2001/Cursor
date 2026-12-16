"""Billing-cycle renewal and usage-vs-calendar pace.

For each account with a measured percent and a billing window:

- timeRemainingPercent: fraction of the cycle still left (100 = just renewed)
- timePassedPercent: fraction of the cycle already gone
- remainingQuotaPercent: 100 - used
- paceDeltaPercent: usedPercent - timePassedPercent
  Positive means the account is burning faster than the calendar.
  Negative means it still has headroom relative to the week.

Aggregates are percent-points across accounts (3 accounts => 300 capacity)
and the sum of remaining seconds until each renewal.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def account_renewal(
    *,
    percent: Optional[float],
    billing_cycle_start: Optional[str],
    billing_cycle_end: Optional[str],
    now: Optional[datetime] = None,
    account_id: str = "",
    handle: str = "",
) -> Optional[dict[str, Any]]:
    """Return renewal/pace fields, or None when the cycle or percent is missing."""
    if percent is None or not isinstance(percent, (int, float)):
        return None
    start = _parse_iso(billing_cycle_start)
    end = _parse_iso(billing_cycle_end)
    if start is None or end is None:
        return None
    duration = (end - start).total_seconds()
    if duration <= 0:
        return None
    clock = now or datetime.now(timezone.utc)
    remaining_s = (end - clock).total_seconds()
    passed_s = (clock - start).total_seconds()
    # Clamp to the window so a stale sample past renewal does not go negative.
    remaining_s = max(0.0, min(duration, remaining_s))
    passed_s = max(0.0, min(duration, passed_s))
    time_remaining_pct = 100.0 * remaining_s / duration
    time_passed_pct = 100.0 * passed_s / duration
    used = max(0.0, float(percent))
    remaining_quota = max(0.0, 100.0 - used)
    pace_delta = used - time_passed_pct
    return {
        "accountId": account_id,
        "handle": handle,
        "usedPercent": round(used, 4),
        "remainingQuotaPercent": round(remaining_quota, 4),
        "timePassedPercent": round(time_passed_pct, 4),
        "timeRemainingPercent": round(time_remaining_pct, 4),
        "paceDeltaPercent": round(pace_delta, 4),
        "secondsRemaining": round(remaining_s, 3),
        "secondsPassed": round(passed_s, 3),
        "cycleSeconds": round(duration, 3),
        "billingCycleStart": start.isoformat(),
        "billingCycleEnd": end.isoformat(),
        "computedAt": clock.isoformat(),
        "source": "api",
    }


def build_renewal_pace(
    accounts: list[dict[str, Any]],
    *,
    now: Optional[datetime] = None,
) -> Optional[dict[str, Any]]:
    """Per-account and combined renewal / pace from dashboard account rows."""
    clock = now or datetime.now(timezone.utc)
    rows: list[dict[str, Any]] = []
    for account in accounts:
        row = account_renewal(
            percent=account.get("percent"),
            billing_cycle_start=account.get("billingCycleStart"),
            billing_cycle_end=account.get("billingCycleEnd"),
            now=clock,
            account_id=str(account.get("accountId") or ""),
            handle=str(account.get("handle") or account.get("accountId") or ""),
        )
        if row is not None:
            rows.append(row)
    if not rows:
        return None

    n = len(rows)
    combined_used = sum(r["usedPercent"] for r in rows)
    combined_remaining_quota = sum(r["remainingQuotaPercent"] for r in rows)
    combined_time_passed = sum(r["timePassedPercent"] for r in rows)
    combined_time_remaining = sum(r["timeRemainingPercent"] for r in rows)
    combined_seconds = sum(r["secondsRemaining"] for r in rows)
    capacity = 100.0 * n
    return {
        "computedAt": clock.isoformat(),
        "accountsWithCycle": n,
        "combinedCapacityPercentPoints": round(capacity, 4),
        "combinedUsedPercentPoints": round(combined_used, 4),
        "combinedRemainingQuotaPercentPoints": round(combined_remaining_quota, 4),
        "combinedTimePassedPercentPoints": round(combined_time_passed, 4),
        "combinedTimeRemainingPercentPoints": round(combined_time_remaining, 4),
        "combinedPaceDeltaPercentPoints": round(combined_used - combined_time_passed, 4),
        "combinedSecondsRemaining": round(combined_seconds, 3),
        "accounts": rows,
        "source": "api",
    }

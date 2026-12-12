"""Weekly combined pace and category budget math."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from .config import MeshConfig


def _parse_iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def used_percent(plan: dict[str, Any]) -> Optional[float]:
    """Measured percent, or None when this plan has no trustworthy reading.

    A missing field is not 0%. An explicit 0 is 0%.
    """
    if not plan:
        return None
    if plan.get("percent") is not None and isinstance(plan.get("percent"), (int, float)):
        return max(0.0, float(plan["percent"]))
    total = plan.get("totalPercentUsed")
    if isinstance(total, (int, float)):
        return max(0.0, float(total))
    return None


def remaining_percent(plan: dict[str, Any]) -> Optional[float]:
    used = used_percent(plan)
    if used is None:
        return None
    if plan.get("isUnlimited"):
        return 100.0
    return max(0.0, 100.0 - used)


def cycle_end(cfg: MeshConfig, plans: list[dict[str, Any]]) -> datetime:
    if cfg.billing_week_anchor:
        anchor = _parse_iso(cfg.billing_week_anchor)
        if anchor:
            # treat as week start; end = start + 7d from last anchor before now
            now = datetime.now(timezone.utc)
            start = anchor if anchor.tzinfo else anchor.replace(tzinfo=timezone.utc)
            while start + timedelta(days=7) <= now:
                start += timedelta(days=7)
            return start + timedelta(days=7)

    ends = [_parse_iso(p.get("billingCycleEnd")) for p in plans]
    ends = [e for e in ends if e is not None]
    if ends:
        return min(ends)
    return datetime.now(timezone.utc) + timedelta(days=7)


def compute_pace(
    cfg: MeshConfig,
    account_reports: list[dict[str, Any]],
    category_burn_today: Optional[dict[str, float]] = None,
) -> dict[str, Any]:
    """
    account_reports: sanitized or private reports each with plan + accountId/handle.
    category_burn_today: optional map category -> percent-points burned today (of combined).
    """
    category_burn_today = category_burn_today or {}
    plans = [r.get("plan") or {} for r in account_reports]
    rem_each = []
    accounts_out = []
    for r in account_reports:
        plan = r.get("plan") or {}
        # New samples store the percent on the report itself.
        if r.get("percent") is not None and "percent" not in plan:
            plan = {**plan, "percent": r.get("percent")}
        rem = remaining_percent(plan)
        used = used_percent(plan)
        if rem is not None:
            rem_each.append(rem)
        accounts_out.append({
            "accountId": r.get("accountId"),
            "handle": r.get("handle"),
            "role": r.get("role"),
            "machineId": r.get("machineId"),
            "remainingPercent": None if rem is None else round(rem, 2),
            "usedPercent": None if used is None else round(used, 2),
            "autoPercentUsed": plan.get("autoPercentUsed", plan.get("autoPercent")),
            "apiPercentUsed": plan.get("apiPercentUsed", plan.get("apiPercent")),
            "totalPercentUsed": plan.get("totalPercentUsed", plan.get("percent")),
            "billingCycleEnd": plan.get("billingCycleEnd", r.get("billingCycleEnd")),
            "membershipType": plan.get("membershipType", r.get("membershipType")),
        })

    if rem_each:
        combined_remaining = sum(rem_each)
        combined_capacity = 100.0 * len(rem_each)
        combined_used = combined_capacity - combined_remaining
    else:
        combined_remaining = None
        combined_capacity = None
        combined_used = None

    end = cycle_end(cfg, plans)
    now = datetime.now(timezone.utc)
    days_left = max((end - now).total_seconds() / 86400.0, 1 / 24)  # at least 1 hour
    daily_allowance = None if combined_remaining is None else combined_remaining / days_left

    categories = {}
    for name, cat in cfg.categories.items():
        burned_raw = category_burn_today.get(name) if category_burn_today else None
        burned = None if burned_raw is None else float(burned_raw)
        allow = None if daily_allowance is None else daily_allowance * cat.share
        status = None
        if burned is not None and allow is not None:
            if burned <= allow * 0.9:
                status = "under"
            elif burned <= allow * 1.1:
                status = "on_pace"
            else:
                status = "over"
        categories[name] = {
            "share": cat.share,
            "dailyAllowance": None if allow is None else round(allow, 2),
            "burnedToday": None if burned is None else round(burned, 2),
            "status": status,
        }

    return {
        "computedAt": now.isoformat(),
        "cycleEnd": end.isoformat(),
        "daysLeft": round(days_left, 2),
        "accountCount": len(rem_each),
        "combinedRemaining": None if combined_remaining is None else round(combined_remaining, 2),
        "combinedUsed": None if combined_used is None else round(combined_used, 2),
        "combinedCapacity": None if combined_capacity is None else round(combined_capacity, 2),
        "dailyAllowance": None if daily_allowance is None else round(daily_allowance, 2),
        "accounts": accounts_out,
        "categories": categories,
    }


def format_pace(pace: dict[str, Any]) -> str:
    lines = [
        f"cycle end:     {pace.get('cycleEnd')}",
        f"days left:     {pace.get('daysLeft')}",
        f"combined rem:  {pace.get('combinedRemaining')} / {pace.get('combinedCapacity')} pct-pts",
        f"daily allow:   {pace.get('dailyAllowance')} pct-pts/day",
        "",
        "accounts:",
    ]
    for a in pace.get("accounts") or []:
        lines.append(
            f"  {str(a.get('handle') or ''):16} used={a.get('usedPercent')}%  "
            f"rem={a.get('remainingPercent')}%  machine={a.get('machineId')}"
        )
    lines.append("")
    lines.append("categories:")
    for name, c in (pace.get("categories") or {}).items():
        lines.append(
            f"  {name:12} share={c['share']:.0%}  allow/day={c['dailyAllowance']}  "
            f"burned={c['burnedToday']}  [{c['status']}]"
        )
    return "\n".join(lines)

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


def remaining_percent(plan: dict[str, Any]) -> float:
    """Prefer Cursor's totalPercentUsed; fall back to cents remaining."""
    if plan.get("isUnlimited"):
        return 100.0
    total = plan.get("totalPercentUsed")
    if isinstance(total, (int, float)):
        return max(0.0, 100.0 - float(total))
    # derive from auto/api if present
    auto = plan.get("autoPercentUsed")
    api = plan.get("apiPercentUsed")
    if isinstance(auto, (int, float)) or isinstance(api, (int, float)):
        used = max(float(auto or 0), float(api or 0))
        return max(0.0, 100.0 - used)
    used = plan.get("planUsedCents")
    limit = plan.get("planLimitCents")
    if isinstance(used, (int, float)) and isinstance(limit, (int, float)) and limit > 0:
        return max(0.0, 100.0 * (1.0 - float(used) / float(limit)))
    rem = plan.get("planRemainingCents")
    if isinstance(rem, (int, float)) and isinstance(limit, (int, float)) and limit > 0:
        return max(0.0, 100.0 * float(rem) / float(limit))
    return 0.0


def used_percent(plan: dict[str, Any]) -> float:
    return max(0.0, 100.0 - remaining_percent(plan))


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
        rem = remaining_percent(plan)
        rem_each.append(rem)
        accounts_out.append({
            "accountId": r.get("accountId"),
            "handle": r.get("handle"),
            "role": r.get("role"),
            "machineId": r.get("machineId"),
            "remainingPercent": round(rem, 2),
            "usedPercent": round(used_percent(plan), 2),
            "autoPercentUsed": plan.get("autoPercentUsed"),
            "apiPercentUsed": plan.get("apiPercentUsed"),
            "totalPercentUsed": plan.get("totalPercentUsed"),
            "billingCycleEnd": plan.get("billingCycleEnd"),
            "membershipType": plan.get("membershipType"),
        })

    # Combined remaining capacity in "account-percent points" (3 accounts => max 300)
    combined_remaining = sum(rem_each)
    combined_capacity = 100.0 * max(len(rem_each), 1)
    combined_used = combined_capacity - combined_remaining

    end = cycle_end(cfg, plans)
    now = datetime.now(timezone.utc)
    days_left = max((end - now).total_seconds() / 86400.0, 1 / 24)  # at least 1 hour
    daily_allowance = combined_remaining / days_left

    categories = {}
    for name, cat in cfg.categories.items():
        allow = daily_allowance * cat.share
        burned = float(category_burn_today.get(name, 0.0))
        if burned <= allow * 0.9:
            status = "under"
        elif burned <= allow * 1.1:
            status = "on_pace"
        else:
            status = "over"
        categories[name] = {
            "share": cat.share,
            "dailyAllowance": round(allow, 2),
            "burnedToday": round(burned, 2),
            "status": status,
        }

    return {
        "computedAt": now.isoformat(),
        "cycleEnd": end.isoformat(),
        "daysLeft": round(days_left, 2),
        "accountCount": len(rem_each),
        "combinedRemaining": round(combined_remaining, 2),
        "combinedUsed": round(combined_used, 2),
        "combinedCapacity": round(combined_capacity, 2),
        "dailyAllowance": round(daily_allowance, 2),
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
            f"  {a.get('handle'):16} used={a.get('usedPercent'):6}%  "
            f"rem={a.get('remainingPercent'):6}%  machine={a.get('machineId')}"
        )
    lines.append("")
    lines.append("categories:")
    for name, c in (pace.get("categories") or {}).items():
        lines.append(
            f"  {name:12} share={c['share']:.0%}  allow/day={c['dailyAllowance']}  "
            f"burned={c['burnedToday']}  [{c['status']}]"
        )
    return "\n".join(lines)

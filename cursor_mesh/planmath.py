"""Choose a plan percent and spend from dashboard payloads.

`GET /api/usage-summary` has been observed to return a stale monthly cycle
with `used: 0` and `totalPercentUsed: 0` on premium and unified plans while
`POST /api/dashboard/get-current-period-usage` (`planUsage`) carries the
percent and included spend the dashboard shows.

A summary reading of 0 is not treated as a measurement when the current-period
call did not confirm it. A current-period 0 is a real 0. Missing stays None.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

MANUAL_SOURCE = "manual"


def num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value != value:
            return None
        return float(value)
    if isinstance(value, str):
        s = value.strip().replace(",", "")
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def as_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    n = num(value)
    if n is not None and not isinstance(value, str):
        return _epoch_to_iso(n)
    if isinstance(value, str):
        s = value.strip()
        if s.isdigit():
            return _epoch_to_iso(float(s))
        return s or None
    return None


def to_epoch_ms(value: Any) -> Optional[int]:
    if value is None:
        return None
    n = num(value)
    if n is not None and (not isinstance(value, str) or value.strip().isdigit()):
        if n < 1e12:
            n *= 1000
        return int(n)
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    return None


def _epoch_to_iso(n: float) -> str:
    if n > 1e12:
        n = n / 1000.0
    return datetime.fromtimestamp(n, timezone.utc).isoformat()


def spend_percent(spend: Optional[float], limit: Optional[float]) -> Optional[float]:
    if spend is None or limit is None or limit <= 0:
        return None
    return 100.0 * spend / limit


def period_usage_block(body: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(body, dict):
        return {}
    block = body.get("planUsage")
    if isinstance(block, dict) and block:
        return block
    if any(k in body for k in ("totalPercentUsed", "includedSpend", "autoPercentUsed", "limit")):
        return body
    return {}


def summary_plan_block(body: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(body, dict):
        return {}
    individual = body.get("individualUsage")
    if isinstance(individual, dict):
        plan = individual.get("plan")
        if isinstance(plan, dict):
            return plan
    return {}


def choose_percent(
    *,
    period_ok: bool,
    period_pct: Optional[float],
    spend_pct: Optional[float],
    summary_ok: bool,
    summary_pct: Optional[float],
    summary_spend_pct: Optional[float],
) -> tuple[Optional[float], Optional[str]]:
    """Return (percent, source). None means no trustworthy measurement.

    When included spend / limit is materially higher than a frozen
    `totalPercentUsed`, the spend ratio wins. That ratio is what the
    dashboard `displayMessage` is computed from. When the period percent is
    materially higher than the spend ratio, the percent wins (weekly pool
    vs a different dollar meter).
    """
    if period_ok and spend_pct is not None and spend_pct > 0:
        if period_pct is not None and period_pct > spend_pct + 5:
            return period_pct, "api:current-period"
        return spend_pct, "api:current-period-spend"
    if period_ok and period_pct is not None and period_pct > 0:
        return period_pct, "api:current-period"
    if summary_ok and summary_pct is not None and summary_pct > 0:
        return summary_pct, "api:usage-summary"
    if summary_ok and summary_spend_pct is not None and summary_spend_pct > 0:
        return summary_spend_pct, "api:usage-summary-spend"
    if period_ok and period_pct == 0 and (spend_pct is None or spend_pct == 0):
        return 0.0, "api:current-period"
    if period_ok and spend_pct == 0 and period_pct is None:
        return 0.0, "api:current-period-spend"
    return None, None


def _on_demand(summary: Optional[dict[str, Any]], period: Optional[dict[str, Any]], period_ok: bool, summary_ok: bool) -> tuple[Optional[float], Optional[str]]:
    if period_ok and isinstance(period, dict):
        slu = period.get("spendLimitUsage")
        if isinstance(slu, dict):
            for key in ("totalSpend", "individualUsed", "individualSpend", "used"):
                if key in slu and num(slu.get(key)) is not None:
                    return num(slu.get(key)), "api:current-period"
        block = period.get("onDemand")
        if isinstance(block, dict) and "used" in block and num(block.get("used")) is not None:
            return num(block.get("used")), "api:current-period"
    if summary_ok and isinstance(summary, dict):
        individual = summary.get("individualUsage")
        if isinstance(individual, dict):
            block = individual.get("onDemand")
            if isinstance(block, dict) and "used" in block:
                used = num(block.get("used"))
                # A usage-summary 0 is the stale reading this tool was built to stop trusting.
                if used is not None and used > 0:
                    return used, "api:usage-summary"
    return None, None


def build_plan_fields(
    summary: Optional[dict[str, Any]],
    period: Optional[dict[str, Any]],
    *,
    period_ok: bool,
    summary_ok: bool,
    period_source: str = "api:current-period",
) -> dict[str, Any]:
    """Whitelist of public plan fields. No raw payloads."""
    pblock = period_usage_block(period if period_ok else None)
    sblock = summary_plan_block(summary if summary_ok else None)

    included_raw = num(pblock.get("includedSpend")) if period_ok else None
    total_spend = num(pblock.get("totalSpend")) if period_ok else None
    total_source = "api:current-period" if total_spend is not None else None
    included = included_raw
    included_source = "api:current-period" if included_raw is not None else None
    if included is None and total_spend is not None:
        included = total_spend
        included_source = "api:current-period"
    if included is None and summary_ok:
        used = num(sblock.get("used"))
        if used is not None and used > 0:
            included = used
            included_source = "api:usage-summary"
    # Percent ratio uses the larger period spend so a frozen includedSpend of 0
    # does not hide a positive totalSpend, and a positive includedSpend is kept.
    meter_vals = [v for v in (included_raw, total_spend) if v is not None]
    meter = max(meter_vals) if meter_vals else included

    limit = num(pblock.get("limit")) if period_ok else None
    limit_source = "api:current-period" if limit is not None else None
    if limit is None and summary_ok and num(sblock.get("limit")) is not None:
        limit = num(sblock.get("limit"))
        limit_source = "api:usage-summary"

    period_pct = num(pblock.get("totalPercentUsed")) if period_ok else None
    summary_pct = num(sblock.get("totalPercentUsed")) if summary_ok else None
    summary_spend_pct = None
    if summary_ok:
        used = num(sblock.get("used"))
        slim = num(sblock.get("limit"))
        if used is not None and used > 0:
            summary_spend_pct = spend_percent(used, slim)
    spend_pct = None
    if period_ok and meter is not None and limit is not None:
        spend_pct = spend_percent(meter, limit)

    percent, percent_source = choose_percent(
        period_ok=period_ok,
        period_pct=period_pct,
        spend_pct=spend_pct,
        summary_ok=summary_ok,
        summary_pct=summary_pct,
        summary_spend_pct=summary_spend_pct,
    )

    if period_ok:
        auto = num(pblock.get("autoPercentUsed"))
        api = num(pblock.get("apiPercentUsed"))
        auto_source = period_source if auto is not None else None
        api_source = period_source if api is not None else None
    else:
        auto = num(sblock.get("autoPercentUsed")) if summary_ok else None
        api = num(sblock.get("apiPercentUsed")) if summary_ok else None
        if auto == 0:
            auto = None
        if api == 0:
            api = None
        auto_source = "api:usage-summary" if auto is not None else None
        api_source = "api:usage-summary" if api is not None else None

    if period_ok and isinstance(period, dict) and (period.get("billingCycleStart") or period.get("billingCycleEnd")):
        start = as_iso(period.get("billingCycleStart"))
        end = as_iso(period.get("billingCycleEnd"))
        cycle_source = period_source
    elif summary_ok and isinstance(summary, dict):
        start = as_iso(summary.get("billingCycleStart"))
        end = as_iso(summary.get("billingCycleEnd"))
        cycle_source = "api:usage-summary"
    else:
        start = end = cycle_source = None

    membership = None
    membership_source = None
    if summary_ok and isinstance(summary, dict) and summary.get("membershipType"):
        membership = str(summary.get("membershipType"))[:40]
        membership_source = "api:usage-summary"
    elif period_ok and isinstance(period, dict) and period.get("membershipType"):
        membership = str(period.get("membershipType"))[:40]
        membership_source = period_source

    unlimited = None
    if summary_ok and isinstance(summary, dict) and "isUnlimited" in summary:
        unlimited = bool(summary.get("isUnlimited"))
    elif period_ok and isinstance(period, dict) and "isUnlimited" in period:
        unlimited = bool(period.get("isUnlimited"))

    message = None
    if percent_source and percent_source.startswith("api:current-period") and isinstance(period, dict):
        raw = period.get("displayMessage")
        if isinstance(raw, str):
            message = raw[:200]
    elif percent_source and percent_source.startswith("api:usage-summary") and isinstance(summary, dict):
        raw = summary.get("autoModelSelectedDisplayMessage")
        if isinstance(raw, str):
            message = raw[:200]

    on_demand, on_demand_source = _on_demand(summary, period, period_ok, summary_ok)

    return {
        "percent": percent,
        "percentSource": percent_source,
        "autoPercent": auto,
        "autoPercentSource": auto_source,
        "apiPercent": api,
        "apiPercentSource": api_source,
        "includedSpendCents": included,
        "includedSpendSource": included_source,
        "totalSpendCents": total_spend,
        "totalSpendSource": total_source,
        "limitCents": limit,
        "limitSource": limit_source,
        "onDemandSpendCents": on_demand,
        "onDemandSpendSource": on_demand_source,
        "billingCycleStart": start,
        "billingCycleEnd": end,
        "billingCycleSource": cycle_source,
        "membershipType": membership,
        "membershipSource": membership_source,
        "isUnlimited": unlimited,
        "displayMessage": message,
    }


def cycle_window_ms(
    summary: Optional[dict[str, Any]],
    period: Optional[dict[str, Any]],
    *,
    now_ms: Optional[int] = None,
) -> tuple[int, int]:
    import time

    end = int(now_ms if now_ms is not None else time.time() * 1000)
    start_raw = None
    if isinstance(period, dict) and period.get("billingCycleStart"):
        start_raw = period.get("billingCycleStart")
    elif isinstance(summary, dict) and summary.get("billingCycleStart"):
        start_raw = summary.get("billingCycleStart")
    start = to_epoch_ms(start_raw) if start_raw is not None else None
    if start is None or start > end:
        start = end - 30 * 86400_000
    return start, end


_MANUAL_MAP = (
    ("percent", "percent", "percentSource"),
    ("autoPercent", "autoPercent", "autoPercentSource"),
    ("apiPercent", "apiPercent", "apiPercentSource"),
    ("includedSpendCents", "includedSpendCents", "includedSpendSource"),
    ("totalSpendCents", "totalSpendCents", "totalSpendSource"),
    ("limitCents", "limitCents", "limitSource"),
    ("onDemandSpendCents", "onDemandSpendCents", "onDemandSpendSource"),
    ("apiKeySpendCents", "apiKeySpendCents", "apiKeySpendSource"),
    ("billingCycleStart", "billingCycleStart", "billingCycleSource"),
    ("billingCycleEnd", "billingCycleEnd", "billingCycleSource"),
    ("membershipType", "membershipType", "membershipSource"),
)


def apply_manual(plan: dict[str, Any], manual: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Fill only fields the API left unknown. Never overwrite an API measurement."""
    out = dict(plan)
    if not isinstance(manual, dict):
        return out
    for src, dst, source_key in _MANUAL_MAP:
        if out.get(dst) is not None:
            continue
        if src not in manual or manual.get(src) is None:
            continue
        value = manual.get(src)
        if dst.endswith("Cents") or dst.endswith("Percent") or dst in {"percent", "autoPercent", "apiPercent"}:
            parsed = num(value)
            if parsed is None:
                continue
            out[dst] = parsed
        else:
            if not isinstance(value, str) or not value.strip():
                continue
            out[dst] = value.strip()[:80]
        if source_key and out.get(source_key) is None:
            out[source_key] = MANUAL_SOURCE
    return out

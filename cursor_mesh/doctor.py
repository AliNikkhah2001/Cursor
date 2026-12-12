"""Print a non-secret diagnosis of the local Cursor token and usage endpoints."""

from __future__ import annotations

from typing import Any, Optional

from .api import ProbeResult
from .events import aggregated_rows, rollup_models, sum_charged
from .planmath import build_plan_fields
from .redact import redact


NOTE = (
    "User API keys (crsr_) cannot read plan usage. Headless / API-key calls that "
    "appear in the dashboard event list are included when that call succeeds. "
    "Otherwise set apiKeySpendCents in ~/.cursor-mesh/manual-usage.json."
)


def _fmt_num(value: Optional[float], source: Optional[str]) -> str:
    if value is None:
        return "no data"
    text = f"{value:.4g}"
    if source:
        text += f" source={source}"
    return text


def render_doctor(
    probe: ProbeResult,
    plan: dict[str, Any],
    *,
    match: str,
    config_account: str,
) -> str:
    """Text for stdout. Must not contain a full email or token."""
    model_spend = None
    model_source = None
    if probe.aggregated_ok:
        rows = aggregated_rows(probe.aggregated) or []
        model_spend = sum_charged(rollup_models(rows, "api:aggregated", count_each=False))
        model_source = "api:aggregated"
    elif probe.filtered_ok and probe.filtered_events is not None:
        model_spend = sum_charged(rollup_models(probe.filtered_events, "api:filtered", count_each=True))
        model_source = "api:filtered"
        if probe.filtered_truncated:
            model_source += " (partial)"

    lines = [
        f"token vs cached email: {match}",
        f"config account for token: {config_account}",
        "",
        f"computed percent: {_fmt_num(plan.get('percent'), plan.get('percentSource'))}",
        f"computed auto percent: {_fmt_num(plan.get('autoPercent'), plan.get('autoPercentSource'))}",
        f"computed api percent: {_fmt_num(plan.get('apiPercent'), plan.get('apiPercentSource'))}",
        f"computed included spend cents: {_fmt_num(plan.get('includedSpendCents'), plan.get('includedSpendSource'))}",
        f"computed on-demand spend cents: {_fmt_num(plan.get('onDemandSpendCents'), plan.get('onDemandSpendSource'))}",
        f"computed model spend cents: {_fmt_num(model_spend, model_source)}",
        f"limit cents: {_fmt_num(plan.get('limitCents'), plan.get('limitSource'))}",
        f"membership: {plan.get('membershipType') or 'no data'}",
        f"billing cycle: {plan.get('billingCycleStart') or 'no data'} → {plan.get('billingCycleEnd') or 'no data'}",
        "",
        "endpoints:",
    ]
    for ep in probe.endpoints:
        status = "—" if ep.status is None else str(ep.status)
        shape = redact(ep.shape or "")
        err = f"  {redact(ep.error)}" if ep.error else ""
        lines.append(f"  {ep.name:<40} {status:<4} {shape}{err}")
    if probe.filtered_total is not None:
        got = len(probe.filtered_events or [])
        lines.append(f"filtered events: {got} of {probe.filtered_total}" + (" (partial)" if probe.filtered_truncated else ""))
    if probe.errors:
        lines.append("")
        lines.append("errors:")
        for err in probe.errors:
            lines.append(f"  {redact(err)}")
    lines.append("")
    lines.append(NOTE)
    return "\n".join(lines)

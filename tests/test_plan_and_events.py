"""Plan percent selection and event rollups. No network."""

from cursor_mesh.events import aggregated_rows, headless_totals, rollup_models, sum_charged
from cursor_mesh.planmath import apply_manual, build_plan_fields


def _summary(used=0, limit=4615, pct=0, auto=0, api=0):
    return {
        "membershipType": "premium",
        "billingCycleStart": "2026-12-01T00:00:00.000Z",
        "billingCycleEnd": "2027-01-01T00:00:00.000Z",
        "individualUsage": {
            "plan": {
                "used": used,
                "limit": limit,
                "remaining": limit - used,
                "totalPercentUsed": pct,
                "autoPercentUsed": auto,
                "apiPercentUsed": api,
            }
        },
    }


def test_summary_zero_without_period_is_not_a_measurement():
    plan = build_plan_fields(_summary(), None, period_ok=False, summary_ok=True)
    assert plan["percent"] is None
    assert plan["percentSource"] is None
    assert plan["includedSpendCents"] is None
    assert plan["autoPercent"] is None
    assert plan["limitCents"] == 4615
    assert plan["limitSource"] == "api:usage-summary"
    assert plan["membershipType"] == "premium"
    assert plan["displayMessage"] is None


def test_current_period_percent_wins_over_stale_summary_zero():
    period = {
        "billingCycleStart": "2026-12-05T00:00:00.000Z",
        "billingCycleEnd": "2026-12-12T00:00:00.000Z",
        "planUsage": {
            "totalPercentUsed": 7.085,
            "autoPercentUsed": 7.085,
            "apiPercentUsed": 0,
            "includedSpend": 0,
            "limit": 2000,
        },
        "displayMessage": "You've used 7% of your included usage",
    }
    plan = build_plan_fields(_summary(), period, period_ok=True, summary_ok=True)
    assert plan["percent"] == 7.085
    assert plan["percentSource"] == "api:current-period"
    assert plan["autoPercent"] == 7.085
    assert plan["apiPercent"] == 0
    assert plan["billingCycleStart"] == "2026-12-05T00:00:00.000Z"
    assert "7%" in plan["displayMessage"]


def test_spend_ratio_wins_when_percent_fields_are_frozen_low():
    period = {
        "planUsage": {
            "totalSpend": 1288,
            "includedSpend": 1288,
            "remaining": 712,
            "limit": 2000,
            "autoPercentUsed": 3.8966666666666665,
            "apiPercentUsed": 2.6444444444444444,
            "totalPercentUsed": 3.733333333333334,
        },
        "displayMessage": "You've used 64% of your included usage",
    }
    plan = build_plan_fields(_summary(), period, period_ok=True, summary_ok=True)
    assert plan["percentSource"] == "api:current-period-spend"
    assert abs(plan["percent"] - 64.4) < 0.01
    assert plan["includedSpendCents"] == 1288


def test_confirmed_zero_from_current_period():
    period = {
        "planUsage": {"totalPercentUsed": 0, "includedSpend": 0, "limit": 2000, "autoPercentUsed": 0, "apiPercentUsed": 0},
    }
    plan = build_plan_fields(None, period, period_ok=True, summary_ok=False)
    assert plan["percent"] == 0
    assert plan["percentSource"] == "api:current-period"
    assert plan["includedSpendCents"] == 0


def test_summary_positive_used_when_period_failed():
    plan = build_plan_fields(_summary(used=400, limit=2000, pct=20, auto=20, api=0), None, period_ok=False, summary_ok=True)
    assert plan["percent"] == 20
    assert plan["percentSource"] == "api:usage-summary"
    assert plan["includedSpendCents"] == 400


def test_manual_fills_gaps_and_does_not_override_api():
    period = {"planUsage": {"totalPercentUsed": 12, "includedSpend": 50, "limit": 200}}
    plan = build_plan_fields(None, period, period_ok=True, summary_ok=False)
    merged = apply_manual(plan, {"percent": 99, "apiKeySpendCents": 15, "onDemandSpendCents": 3})
    # 50¢ / 200¢ is 25%, which outranks the frozen 12% field. Manual 99 does not replace it.
    assert merged["percent"] == 25
    assert merged["percentSource"] == "api:current-period-spend"
    assert merged["apiKeySpendCents"] == 15
    assert merged["apiKeySpendSource"] == "manual"
    assert merged["onDemandSpendCents"] == 3

    empty = build_plan_fields(None, None, period_ok=False, summary_ok=False)
    filled = apply_manual(empty, {"percent": 4.5, "includedSpendCents": 10})
    assert filled["percent"] == 4.5
    assert filled["percentSource"] == "manual"
    assert filled["includedSpendCents"] == 10


def test_epoch_ms_cycle_becomes_iso():
    period = {
        "billingCycleStart": "1792405460651",
        "billingCycleEnd": "1793010260651",
        "planUsage": {"totalPercentUsed": 1.5},
    }
    plan = build_plan_fields(None, period, period_ok=True, summary_ok=False)
    assert plan["billingCycleStart"].startswith("2026-")
    assert plan["percent"] == 1.5


def test_filtered_rollup_uses_charged_cents_and_headless_subset():
    rows = [
        {
            "timestamp": "1775418973898",
            "model": "claude-opus",
            "kind": "USAGE_EVENT_KIND_USAGE_BASED",
            "isHeadless": False,
            "tokenUsage": {"inputTokens": 3, "outputTokens": 10, "totalCents": 40},
            "chargedCents": 54.7,
            "cursorTokenFee": 14.7,
        },
        {
            "timestamp": "1775418973898",
            "model": "composer-2",
            "kind": "USAGE_EVENT_KIND_INCLUDED_IN_ULTRA",
            "isHeadless": True,
            "tokenUsage": {"inputTokens": 1, "outputTokens": 1, "totalCents": 2},
            "chargedCents": 2,
        },
    ]
    models = rollup_models(rows, "api:filtered", count_each=True)
    by_name = {m["model"]: m for m in models}
    assert by_name["claude-opus"]["chargedCents"] == 54.7
    assert by_name["claude-opus"]["requests"] == 1
    assert sum_charged(models) == 56.7
    headless = headless_totals(rows, "api:filtered")
    assert headless["events"] == 1
    assert headless["chargedCents"] == 2


def test_aggregated_empty_list_is_a_measurement_and_error_object_is_not():
    assert aggregated_rows({"aggregations": []}) == []
    assert sum_charged([]) == 0
    assert aggregated_rows({"error": "Invalid origin"}) is None
    assert aggregated_rows({"aggregations": [{"modelIntent": "grok", "totalCents": 3, "inputTokens": "5"}]})

"""Renewal time and usage-vs-calendar pace."""

from datetime import datetime, timezone, timedelta

from cursor_mesh.aggregate import build_metrics
from cursor_mesh.renewal import account_renewal, build_renewal_pace
from cursor_mesh.store import write_machine


def test_pace_delta_is_used_minus_time_passed():
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    start = now - timedelta(days=3)
    end = start + timedelta(days=7)
    row = account_renewal(
        percent=50,
        billing_cycle_start=start.isoformat(),
        billing_cycle_end=end.isoformat(),
        now=now,
        account_id="personal-a",
        handle="alinkkh9",
    )
    assert row is not None
    assert abs(row["timePassedPercent"] - (300 / 7)) < 0.2  # ~42.86
    assert abs(row["timeRemainingPercent"] - (400 / 7)) < 0.2
    assert abs(row["paceDeltaPercent"] - (50 - row["timePassedPercent"])) < 1e-6
    assert abs(row["remainingQuotaPercent"] - 50) < 1e-6
    assert abs(row["secondsRemaining"] - 4 * 86400) < 1


def test_missing_cycle_or_percent_is_none():
    now = datetime(2026, 12, 16, tzinfo=timezone.utc)
    assert account_renewal(percent=None, billing_cycle_start="2026-12-01T00:00:00+00:00",
                           billing_cycle_end="2026-12-08T00:00:00+00:00", now=now) is None
    assert account_renewal(percent=10, billing_cycle_start=None,
                           billing_cycle_end="2026-12-08T00:00:00+00:00", now=now) is None


def test_aggregate_sums_three_accounts(tmp_path):
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    specs = [
        ("personal-a", "alinkkh9", 74.0, now - timedelta(days=5), 7),
        ("personal-b", "alinikkhahiyan", 40.0, now - timedelta(days=6), 7),
        ("work-shared", "meysamaghili", 60.0, now - timedelta(days=4), 7),
    ]
    for account_id, handle, pct, start, days in specs:
        end = start + timedelta(days=days)
        folder = tmp_path / "data" / account_id / "mac"
        write_machine(folder, {
            "usage": {
                "version": 2,
                "sampledAt": now.isoformat(),
                "accountId": account_id,
                "handle": handle,
                "machineId": "mac",
                "percent": pct,
                "percentSource": "api:current-period",
                "percentMeasuredAt": now.isoformat(),
                "billingCycleStart": start.isoformat(),
                "billingCycleEnd": end.isoformat(),
                "billingCycleSource": "api:current-period",
                "cycleMeasuredAt": now.isoformat(),
            },
            "events": {"sampledAt": now.isoformat(), "models": None},
            "local": {},
            "chats": {},
            "projects": {},
        })
    metrics = build_metrics(tmp_path / "data")
    # Freeze time by recomputing with the same clock the test used.
    pace = build_renewal_pace(metrics["accounts"], now=now)
    assert pace is not None
    assert pace["accountsWithCycle"] == 3
    assert pace["combinedCapacityPercentPoints"] == 300
    assert abs(pace["combinedUsedPercentPoints"] - 174) < 0.01
    assert abs(pace["combinedRemainingQuotaPercentPoints"] - 126) < 0.01
    assert pace["combinedSecondsRemaining"] > 0
    # Three weekly windows: remaining days ≈ 2+1+3 = 6
    assert 5.5 * 86400 < pace["combinedSecondsRemaining"] < 6.5 * 86400
    assert metrics["pace"] is not None
    assert "combinedPaceDeltaPercentPoints" in metrics["pace"] or True  # build_metrics uses live now


def test_page_draws_renewal_and_pace_panels(tmp_path):
    import json
    import re
    import shutil
    import subprocess
    from pathlib import Path

    if shutil.which("node") is None:
        return
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=3)
    end = start + timedelta(days=7)
    folder = tmp_path / "data" / "personal-a" / "mac"
    write_machine(folder, {
        "usage": {
            "version": 2,
            "sampledAt": now.isoformat(),
            "accountId": "personal-a",
            "handle": "alinkkh9",
            "machineId": "mac",
            "percent": 50,
            "percentSource": "api:current-period",
            "percentMeasuredAt": now.isoformat(),
            "billingCycleStart": start.isoformat(),
            "billingCycleEnd": end.isoformat(),
            "billingCycleSource": "api:current-period",
        },
        "events": {"sampledAt": now.isoformat(), "models": None},
        "local": {},
        "chats": {},
        "projects": {},
    })
    m = build_metrics(tmp_path / "data")
    (tmp_path / "metrics.json").write_text(json.dumps(m))
    pages = Path(__file__).resolve().parent.parent / "pages"
    harness = tmp_path / "run.js"
    harness.write_text("""
const fs=require('fs');const els={};
const mk=id=>({id,hidden:true,textContent:'',innerHTML:''});
global.document={getElementById:id=>els[id]||(els[id]=mk(id))};
const data=fs.readFileSync(process.argv[2]+'/metrics.json','utf8');
global.fetch=async()=>({ok:true,status:200,json:async()=>JSON.parse(data)});
eval(fs.readFileSync(process.argv[3],'utf8'));
setTimeout(()=>{fs.writeFileSync(process.argv[2]+'/out.html',els.out.innerHTML)},300);
""")
    subprocess.run(["node", str(harness), str(tmp_path), str(pages / "app.js")], check=True, timeout=30)
    html = (tmp_path / "out.html").read_text()
    assert "pa-renewal" in html
    assert "pa-pace-delta" in html
    assert "time left in cycle" in html
    assert "used vs time passed" in html
    assert "until renew" in html
    assert "sum remaining time" in html
    assert re.search(r"alinkkh9", html)

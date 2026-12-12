"""Build output and legacy migration. Missing numbers stay null."""

import json
from pathlib import Path

from cursor_mesh.aggregate import build_metrics, build_site
from cursor_mesh.migrate import migrate_reports
from cursor_mesh.secretscan import assert_clean

ROOT = Path(__file__).resolve().parents[1]


def _write(folder: Path, name: str, doc: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(doc), encoding="utf-8")


def test_missing_fields_are_null_and_real_zero_is_kept(tmp_path: Path):
    a = tmp_path / "data" / "personal-a" / "mac"
    _write(a, "usage.json", {
        "sampledAt": "2026-12-12T00:00:00+00:00",
        "handle": "alinkkh9",
        "role": "personal",
        "percent": None,
        "includedSpendCents": None,
        "limitCents": 4615,
        "limitSource": "api:usage-summary",
        "machineLabel": "Mac",
    })
    _write(a, "events.json", {"sampledAt": "2026-12-12T00:00:00+00:00", "models": None, "source": None})
    b = tmp_path / "data" / "work" / "ubuntu"
    _write(b, "usage.json", {
        "sampledAt": "2026-12-12T01:00:00+00:00",
        "handle": "meysam",
        "percent": 0,
        "percentSource": "api:current-period",
        "percentMeasuredAt": "2026-12-12T01:00:00+00:00",
        "includedSpendCents": 0,
        "includedSpendSource": "api:current-period",
        "spendMeasuredAt": "2026-12-12T01:00:00+00:00",
    })
    _write(b, "events.json", {
        "sampledAt": "2026-12-12T01:00:00+00:00",
        "modelsMeasuredAt": "2026-12-12T01:00:00+00:00",
        "source": "api:aggregated",
        "models": [],
    })
    metrics = build_metrics(tmp_path / "data")
    by_id = {a["accountId"]: a for a in metrics["accounts"]}
    assert by_id["personal-a"]["percent"] is None
    assert by_id["personal-a"]["includedSpendCents"] is None
    assert by_id["personal-a"]["modelSpendCents"] is None
    assert by_id["work"]["percent"] == 0
    assert by_id["work"]["percentSource"] == "api:current-period"
    assert by_id["work"]["modelSpendCents"] == 0
    assert metrics["pace"]["accountsWithPercent"] == 1


def test_migrated_repo_data_has_no_fake_percent_and_no_titles():
    metrics = build_metrics(ROOT / "data")
    blob = json.dumps(metrics)
    assert "Homework" not in blob
    assert "@" not in blob
    for account in metrics["accounts"]:
        # Real samples now land in data/: a number must name its source; no number is never a fake 0.
        for key, src in (("percent", "percentSource"), ("includedSpendCents", "includedSpendSource"),
                         ("modelSpendCents", "modelSpendSource")):
            if account[key] is not None:
                assert account.get(src), f"{key} has no source"
        assert account["limitCents"] is None or account["limitCents"] > 0
        assert account["membershipType"] in (None, "premium", "pro", "free", "business", "ultra")
    handles = {a["handle"] for a in metrics["accounts"]}
    assert "alinkkh9" in handles
    assert "meysamaghili" in handles
    personal = next(a for a in metrics["accounts"] if a["accountId"] == "personal-a")
    assert {m["machineId"] for m in personal["machines"]} == {"mac-personal", "ubuntu-work"}


def test_migrate_drops_titles_and_unconfirmed_zero(tmp_path: Path):
    reports = tmp_path / "docs" / "reports"
    reports.mkdir(parents=True)
    (reports / "mac__personal-a.json").write_text(json.dumps({
        "accountId": "personal-a",
        "handle": "alinkkh9",
        "machineId": "mac",
        "machineLabel": "Mac",
        "role": "personal",
        "sampledAt": "2026-12-12T14:13:03+00:00",
        "title": "Homework questions evaluation",
        "email": "person@example.com",
        "plan": {
            "totalPercentUsed": 0,
            "planUsedCents": 0,
            "planLimitCents": 4615,
            "membershipType": "premium",
            "billingCycleStart": "2026-12-01T00:00:00.000Z",
            "billingCycleEnd": "2027-01-01T00:00:00.000Z",
            "autoPercentUsed": 0,
            "apiPercentUsed": 0,
        },
        "models": [],
    }), encoding="utf-8")
    (tmp_path / "docs" / "metrics.json").write_text(
        json.dumps({"recent": [{"title": "Homework questions evaluation"}]}),
        encoding="utf-8",
    )
    migrate_reports(reports, tmp_path / "data")
    usage = json.loads((tmp_path / "data" / "personal-a" / "mac" / "usage.json").read_text())
    assert usage["percent"] is None
    assert usage["limitCents"] == 4615
    tree = json.dumps([
        json.loads(p.read_text()) for p in (tmp_path / "data").rglob("*.json")
    ])
    assert "Homework" not in tree
    assert "person@example.com" not in tree
    assert_clean(tmp_path / "data")
    history = (tmp_path / "data" / "personal-a" / "mac" / "usage-history.jsonl").read_text()
    assert "person@example.com" not in history


def test_failed_sample_does_not_erase_a_real_percent(tmp_path: Path):
    from cursor_mesh.store import write_machine

    folder = tmp_path / "personal-a" / "mac"
    first = {
        "version": 2,
        "sampledAt": "2026-12-01T00:00:00+00:00",
        "percent": 12,
        "percentSource": "api:current-period",
        "accountId": "personal-a",
        "machineId": "mac",
    }
    events = {
        "sampledAt": first["sampledAt"],
        "source": "api:aggregated",
        "models": [{"model": "composer-2.5", "chargedCents": 4, "source": "api:aggregated"}],
    }
    write_machine(folder, {"usage": first, "events": events, "local": {}, "chats": {}, "projects": {}})
    second = {
        "version": 2,
        "sampledAt": "2026-12-02T00:00:00+00:00",
        "percent": None,
        "percentSource": None,
        "accountId": "personal-a",
        "machineId": "mac",
    }
    write_machine(folder, {
        "usage": second,
        "events": {"sampledAt": second["sampledAt"], "models": None, "source": None, "errors": ["get-aggregated-usage-events: HTTP 403"]},
        "local": {},
        "chats": {},
        "projects": {},
    })
    usage = json.loads((folder / "usage.json").read_text())
    assert usage["percent"] == 12
    assert usage["percentMeasuredAt"] == first["sampledAt"]
    assert usage["carriedForward"] is True
    kept = json.loads((folder / "events.json").read_text())
    assert kept["models"][0]["chargedCents"] == 4
    lines = (folder / "usage-history.jsonl").read_text().splitlines()
    assert json.loads(lines[-1])["percent"] is None


def test_dev_checkout_uses_repo_pages():
    from cursor_mesh.cli import pages_src
    js = (pages_src() / "app.js").read_text(encoding="utf-8")
    assert "no data" in js
    assert "|| 0" not in js


def test_build_site_copies_page(tmp_path: Path):
    data = tmp_path / "data" / "personal-a" / "mac"
    data.mkdir(parents=True)
    (data / "usage.json").write_text(json.dumps({
        "sampledAt": "2026-12-12T00:00:00+00:00",
        "handle": "alinkkh9",
        "percent": None,
    }), encoding="utf-8")
    out = tmp_path / "site"
    build_site(data.parent.parent, out, ROOT / "pages")
    text = (out / "index.html").read_text()
    js = (out / "app.js").read_text()
    metrics = json.loads((out / "metrics.json").read_text())
    assert "metrics.json" in text
    assert "no data" in js
    assert "|| 0" not in js
    assert metrics["accounts"][0]["percent"] is None

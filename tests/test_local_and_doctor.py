"""Local SQLite stats and doctor redaction."""

import json
import sqlite3
from pathlib import Path

from cursor_mesh.api import probe_account
from cursor_mesh.doctor import render_doctor
from cursor_mesh.localstats import collect_ai_tracking, collect_chats
from cursor_mesh.planmath import build_plan_fields
from cursor_mesh.redact import redact


SECRET_EMAIL = "unique-secret-user@hidden.example"
SECRET_TOKEN_TAIL = "uniqueTokenValueNotARealJwt"


def _jwt(sub: str = "user_abc") -> str:
    import base64

    def b64(obj: dict) -> str:
        raw = json.dumps(obj).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    return f"{b64({'alg': 'none'})}.{b64({'sub': sub})}.{SECRET_TOKEN_TAIL}"


def test_redact_strips_email_and_jwt():
    token = _jwt()
    text = redact(f"boom {token} for {SECRET_EMAIL} WorkosCursorSessionToken=abc")
    assert SECRET_EMAIL not in text
    assert token not in text
    assert "WorkosCursorSessionToken" not in text


def test_chats_count_composer_data_without_titles(tmp_path: Path):
    db = tmp_path / "state.vscdb"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cursorDiskKV (key TEXT UNIQUE, value BLOB)")
    title = "Super Secret Chat Title"
    blob = json.dumps({
        "name": title,
        "text": "message body should never leave the machine",
        "richText": "also secret",
        "subtitle": "Edited secret.ts",
        "createdAt": 1765497600000,
        "unifiedMode": "agent",
        "modelConfig": {"modelName": "composer-2.5"},
        "totalLinesAdded": 12,
        "totalLinesRemoved": 3,
        "workspaceIdentifier": {"uri": {"fsPath": "/Users/someone/secret-project"}},
        "fullConversationHeadersOnly": [{"bubbleId": "x", "type": 1}],
    }).encode()
    con.execute("INSERT INTO cursorDiskKV (key, value) VALUES (?, ?)", ("composerData:abc", blob))
    con.execute(
        "INSERT INTO cursorDiskKV (key, value) VALUES (?, ?)",
        ("bubbleId:abc:m1", json.dumps({"text": "do not read this bubble"}).encode()),
    )
    con.commit()
    con.close()
    chats = collect_chats(db)
    assert chats["totalChats"] == 1
    assert chats["byModel"][0]["model"] == "composer-2.5"
    assert chats["byModel"][0]["chats"] == 1
    assert chats["byModel"][0]["linesAdded"] == 12
    assert chats["projects"][0]["project"] == "secret-project"
    dumped = json.dumps(chats)
    assert title not in dumped
    assert "message body" not in dumped
    assert "do not read" not in dumped
    assert "/Users/" not in dumped
    assert "Edited secret" not in dumped


def test_ai_tracking_groups_by_model_and_day(tmp_path: Path):
    db = tmp_path / "ai-code-tracking.db"
    con = sqlite3.connect(db)
    con.execute(
        """CREATE TABLE ai_code_hashes (
            hash TEXT, source TEXT, fileName TEXT, model TEXT, createdAt INTEGER, timestamp INTEGER
        )"""
    )
    con.execute(
        """CREATE TABLE scored_commits (
            commitHash TEXT, branchName TEXT, commitMessage TEXT, scoredAt INTEGER,
            linesAdded INTEGER, composerLinesAdded INTEGER, tabLinesAdded INTEGER
        )"""
    )
    con.execute(
        "INSERT INTO ai_code_hashes VALUES (?, ?, ?, ?, ?, ?)",
        ("hash", "composer", "/Users/someone/file.py", "grok-4.7", 1765497600000, 1765497600000),
    )
    con.execute(
        "INSERT INTO scored_commits VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("abc", "main", "secret commit message", 1765497600000, 10, 8, 2),
    )
    con.execute("CREATE TABLE tracked_file_content (body TEXT)")
    con.execute("INSERT INTO tracked_file_content VALUES (?)", ("full file contents stay here",))
    con.commit()
    con.close()
    stats = collect_ai_tracking(db)
    dumped = json.dumps(stats)
    from datetime import datetime, timezone
    assert stats["aiCode"][0]["model"] == "grok-4.7"
    assert stats["aiCode"][0]["records"] == 1
    assert stats["aiCode"][0]["day"] == datetime.fromtimestamp(1765497600, timezone.utc).strftime("%Y-%m-%d")
    assert stats["commits"][0]["commits"] == 1
    assert stats["commits"][0]["composerLinesAdded"] == 8
    assert "secret commit" not in dumped
    assert "full file contents" not in dumped
    assert "/Users/" not in dumped
    assert "file.py" not in dumped


def test_token_account_wins_when_cached_email_differs():
    from cursor_mesh.config import AccountConfig, MeshConfig
    from cursor_mesh.identity import account_for_sample, compare_emails

    cfg = MeshConfig(accounts=[
        AccountConfig(id="personal-a", handle="alinkkh9", match_email="cached@example.com"),
        AccountConfig(id="work-shared", handle="work", match_email="token@example.com"),
    ])
    assert compare_emails("cached@example.com", "token@example.com") == "no match"
    account, source = account_for_sample(cfg, "cached@example.com", "token@example.com")
    assert account is not None and account.id == "work-shared"
    assert source == "token"
    missing, _source = account_for_sample(cfg, "cached@example.com", "nobody@example.com")
    assert missing is None


def test_doctor_output_has_status_shape_and_no_secrets():
    token = _jwt("user_token_owner")
    seen = {}

    def transport(method, url, body, headers):
        seen.setdefault("calls", []).append((method, url, headers.get("Origin"), "Authorization" in headers))
        if url.endswith("/api/auth/me"):
            return 200, {"email": SECRET_EMAIL, "id": 7, "sub": "user_token_owner"}, None
        if url.endswith("/api/usage-summary"):
            return 200, {
                "membershipType": "premium",
                "billingCycleStart": "2026-12-01T00:00:00.000Z",
                "billingCycleEnd": "2027-01-01T00:00:00.000Z",
                "individualUsage": {"plan": {"used": 0, "limit": 4615, "totalPercentUsed": 0, "autoPercentUsed": 0, "apiPercentUsed": 0}},
            }, None
        if url.endswith("/get-current-period-usage"):
            return 200, {
                "billingCycleStart": "2026-12-05T00:00:00.000Z",
                "billingCycleEnd": "2026-12-12T00:00:00.000Z",
                "planUsage": {"totalPercentUsed": 11.5, "autoPercentUsed": 11.5, "apiPercentUsed": 0, "includedSpend": 80, "limit": 2000},
                "displayMessage": "You've used 4% of your included usage",
            }, None
        if url.endswith("/GetCurrentPeriodUsage"):
            return 500, None, "HTTP 500: upstream"
        if "aggregated" in url or "Aggregated" in url:
            return 403, {"error": "Invalid origin for state-changing request"}, "HTTP 403: Invalid origin for state-changing request"
        if url.endswith("/get-filtered-usage-events"):
            return 200, {
                "totalUsageEventsCount": 1,
                "usageEventsDisplay": [{
                    "timestamp": "1765497600000",
                    "model": "composer-2.5",
                    "chargedCents": 12.5,
                    "tokenUsage": {"inputTokens": 10, "outputTokens": 2, "totalCents": 12.5},
                    "owningUser": "999",
                }],
            }, None
        return 404, None, "HTTP 404"

    probe = probe_account(token, transport=transport, max_pages=1)
    assert probe.token_email == SECRET_EMAIL
    posts = [c for c in seen["calls"] if c[0] == "POST" and "cursor.com" in c[1]]
    assert posts and all(c[2] == "https://cursor.com" for c in posts)
    plan = build_plan_fields(probe.summary, probe.period, period_ok=probe.period_ok, summary_ok=probe.summary_ok)
    assert plan["percent"] == 11.5
    text = render_doctor(probe, plan, match="no match", config_account="unmatched")
    assert SECRET_EMAIL not in text
    assert token not in text
    assert SECRET_TOKEN_TAIL not in text
    assert "999" not in text
    assert "token vs cached email: no match" in text
    assert "get-aggregated-usage-events" in text
    assert "403" in text
    assert "computed percent:" in text
    assert "11.5" in text
    # The error is surfaced, not dropped.
    assert any("get-aggregated-usage-events" in e for e in probe.errors)

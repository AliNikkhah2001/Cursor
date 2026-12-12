"""Failed ticks leave a status.json that the page shows."""

import json
from pathlib import Path

from cursor_mesh.aggregate import build_metrics
from cursor_mesh.secretscan import scan_tree
from cursor_mesh.store import write_status


def test_failure_record_reaches_metrics(tmp_path):
    folder = tmp_path / "data" / "personal-a" / "mac-personal"
    write_status(folder, {"version": 1, "attemptedAt": "2026-12-12T17:00:00+00:00", "machineId": "mac-personal",
                          "ok": False, "stage": "usage", "error": "Could not read Cursor Safe Storage from macOS Keychain.",
                          "chatSync": {"exported": 3, "pendingImport": 2, "error": None}})
    m = build_metrics(tmp_path / "data")
    row = m["syncStatus"][0]
    assert row["ok"] is False and row["stage"] == "usage" and "Keychain" in row["error"]
    assert row["chatsExported"] == 3 and row["chatsPendingImport"] == 2
    assert not scan_tree(tmp_path / "data")

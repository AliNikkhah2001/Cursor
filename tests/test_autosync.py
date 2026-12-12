"""Automatic cycle: import only when safe, prompt only when needed, back off after Later."""

import gzip
import json
import sqlite3
from pathlib import Path

import pytest

from cursor_mesh import autosync, chatsync
from cursor_mesh.config import MeshConfig
from tests.test_chatsync import _machine  # fake Cursor user dir


class FakeUI(autosync.SystemUI):
    def __init__(self, running=True, answer="close", quits=True):
        self.running = running
        self.answer = answer
        self.quits = quits
        self.calls = []

    def cursor_running(self):
        return self.running

    def ask(self, count, timeout):
        self.calls.append(("ask", count, timeout))
        return self.answer

    def quit_cursor(self, timeout):
        self.calls.append(("quit", timeout))
        if self.quits:
            self.running = False
        return self.quits

    def reopen(self):
        self.calls.append(("reopen",))

    def notify(self, text):
        self.calls.append(("notify", text))


@pytest.fixture()
def world(tmp_path, monkeypatch):
    proj_a = tmp_path / "mac" / "proj"
    proj_b = tmp_path / "linux" / "proj"
    proj_a.mkdir(parents=True)
    proj_b.mkdir(parents=True)
    a = _machine(tmp_path / "A", proj_a, {"c1": 100, "c2": 200})
    b = _machine(tmp_path / "B", proj_b, {"c9": 50})
    store = tmp_path / "store"
    store.mkdir()
    chatsync.export_chats(store, "personal-a", "mac", global_db=a[0], ws_storage=a[1])
    cfg = MeshConfig(private_dir=store, private_remote="")
    monkeypatch.setattr(chatsync, "is_cursor_running", lambda: False)
    state = tmp_path / "state.json"
    return cfg, store, b, state, tmp_path


def run(world, ui, **kw):
    cfg, _store, (gdb, wss), state, tmp = world
    return autosync.import_step(cfg, "linux", ui=ui, state_path=state, global_db=gdb, ws_storage=wss,
                                backup_dir=tmp / "bk", push=False, **kw)


def count(gdb, prefix):
    con = sqlite3.connect(str(gdb))
    n = con.execute("SELECT count(*) FROM cursorDiskKV WHERE key LIKE ?", (prefix + "%",)).fetchone()[0]
    con.close()
    return n


def test_cursor_closed_imports_without_prompt(world):
    ui = FakeUI(running=False)
    info = run(world, ui)
    assert info["importState"] == "imported" and info["importedCount"] == 2 and info["pendingImport"] == 0
    assert not any(c[0] in ("ask", "quit", "reopen") for c in ui.calls)
    assert count(world[2][0], "composerData:c1") == 1
    assert list((world[4] / "bk").iterdir())


def test_nothing_to_import_never_prompts(world):
    ui = FakeUI(running=True)
    run(world, FakeUI(running=False))  # import everything first
    info = run(world, ui)
    assert info["importState"] == "up_to_date" and info["pendingImport"] == 0
    assert ui.calls == []


def test_open_cursor_close_and_sync_quits_imports_reopens(world):
    ui = FakeUI(running=True, answer="close")
    info = run(world, ui)
    kinds = [c[0] for c in ui.calls]
    assert kinds[:2] == ["ask", "quit"] and "reopen" in kinds
    assert ui.calls[0][1] == 2  # N in the dialog
    assert info["importState"] == "imported" and info["importedCount"] == 2


def test_later_skips_and_backs_off(world):
    ui = FakeUI(running=True, answer="later")
    info = run(world, ui, now=1000.0)
    assert info["importState"] == "deferred" and info["pendingImport"] == 2 and info["deferredUntil"]
    assert count(world[2][0], "composerData:c1") == 0
    assert [c[0] for c in ui.calls] == ["ask"]
    # next hourly run, 1 h later: no new prompt
    ui2 = FakeUI(running=True, answer="close")
    info2 = run(world, ui2, now=1000.0 + 3600)
    assert info2["importState"] == "deferred" and ui2.calls == []
    # 3 h later: asks again
    ui3 = FakeUI(running=True, answer="later")
    run(world, ui3, now=1000.0 + 3 * 3600 + 5)
    assert [c[0] for c in ui3.calls] == ["ask"]


def test_backoff_is_configurable(world):
    cfg = world[0]
    cfg.raw = {"import_prompt_backoff_hours": 1}
    run(world, FakeUI(answer="later"), now=0.0)
    ui = FakeUI(answer="later")
    run(world, ui, now=3601.0)
    assert [c[0] for c in ui.calls] == ["ask"]


def test_no_answer_retries_next_run(world):
    info = run(world, FakeUI(running=True, answer="timeout"), now=0.0)
    assert info["importState"] == "no_answer" and info["pendingImport"] == 2
    ui = FakeUI(running=True, answer="timeout")
    run(world, ui, now=60.0)  # no backoff after a mere timeout
    assert [c[0] for c in ui.calls] == ["ask"]


def test_quit_timeout_skips_and_never_imports(world):
    ui = FakeUI(running=True, answer="close", quits=False)
    info = run(world, ui)
    assert info["importState"] == "quit_timeout" and info["pendingImport"] == 2
    assert "reopen" not in [c[0] for c in ui.calls]
    assert count(world[2][0], "composerData:c1") == 0


def test_prompt_unavailable_is_logged_not_fatal(world):
    info = run(world, FakeUI(running=True, answer="unavailable"))
    assert info["importState"] == "prompt_unavailable" and info["pendingImport"] == 2


def test_auto_import_can_be_disabled(world):
    world[0].raw = {"auto_import": False}
    info = run(world, FakeUI(running=False))
    assert info["importState"] == "disabled" and info["pendingImport"] == 2


def test_race_cursor_started_after_check(world, monkeypatch):
    monkeypatch.setattr(chatsync, "is_cursor_running", lambda: True)  # apply_import's own guard
    info = run(world, FakeUI(running=False))
    assert info["importState"] == "waiting_cursor_open" and info["pendingImport"] == 2


def test_run_lock_blocks_second_run(tmp_path):
    lock = tmp_path / "run.lock"
    with autosync.RunLock(lock) as first:
        assert first
        with autosync.RunLock(lock) as second:
            assert second is False
    with autosync.RunLock(lock) as again:
        assert again


def test_ask_parses_osascript(monkeypatch):
    import subprocess

    def fake(out, rc=0):
        return lambda *a, **k: subprocess.CompletedProcess(a, rc, stdout=out, stderr="")

    ui = autosync.SystemUI("Darwin")
    monkeypatch.setattr(subprocess, "run", fake("button returned:Close Cursor & Sync, gave up:false\n"))
    assert ui.ask(3, 5) == "close"
    monkeypatch.setattr(subprocess, "run", fake("button returned:Later, gave up:false\n"))
    assert ui.ask(3, 5) == "later"
    monkeypatch.setattr(subprocess, "run", fake("button returned:, gave up:true\n"))
    assert ui.ask(3, 5) == "timeout"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout="", stderr="execution error: User canceled. (-128)"))
    assert ui.ask(3, 5) == "later"


def test_dialog_text_and_buttons(monkeypatch):
    import subprocess
    seen = {}

    def cap(cmd, **k):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="button returned:Later, gave up:false", stderr="")

    monkeypatch.setattr(subprocess, "run", cap)
    autosync.SystemUI("Darwin").ask(1, 120)
    script = seen["cmd"][2]
    assert "Cursor Mesh has 1 new chat to import. Close Cursor to sync?" in script
    assert '{"Later", "Close Cursor & Sync"}' in script and "giving up after 120" in script


def test_linux_without_zenity_or_notify_skips(monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert autosync.SystemUI("Linux").ask(2, 5) == "unavailable"

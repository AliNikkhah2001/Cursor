"""Hourly automatic cycle: tick, then import other machines' chats when it is safe.

Safety rules for the import step:
  * Cursor closed        -> import now (backup + add-only, see chatsync.apply_import).
  * Cursor open + pending -> ask the user (macOS dialog / Linux zenity). Close & Sync quits
                             Cursor gracefully, waits, imports, reopens. Later or no answer skips.
  * Cursor is never killed with SIGKILL; a quit that times out just skips this run.
  * After an explicit "Later", the prompt backs off (default 3 h) and is not shown again.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import chatsync
from .config import DEFAULT_DATA_DIR, MeshConfig

STATE_PATH = DEFAULT_DATA_DIR / "state.json"
LOCK_PATH = DEFAULT_DATA_DIR / "run.lock"


@dataclass
class Settings:
    auto_import: bool = True
    prompt_backoff_hours: float = 3.0
    prompt_timeout_seconds: int = 120
    quit_timeout_seconds: int = 60
    reopen_cursor: bool = True

    @classmethod
    def from_cfg(cls, cfg: MeshConfig) -> "Settings":
        raw = cfg.raw or {}
        d = cls()
        d.auto_import = bool(raw.get("auto_import", d.auto_import))
        d.prompt_backoff_hours = float(raw.get("import_prompt_backoff_hours", d.prompt_backoff_hours))
        d.prompt_timeout_seconds = int(raw.get("import_prompt_timeout_seconds", d.prompt_timeout_seconds))
        d.quit_timeout_seconds = int(raw.get("import_quit_timeout_seconds", d.quit_timeout_seconds))
        d.reopen_cursor = bool(raw.get("reopen_cursor", d.reopen_cursor))
        return d


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── state (backoff memory) ─────────────────────────────────────────────

def load_state(path: Path = STATE_PATH) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict[str, Any], path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


# ── user interface: real (macOS / Linux) ───────────────────────────────

class SystemUI:
    """Talks to the desktop. Replaced by a fake in tests."""

    def __init__(self, system: Optional[str] = None):
        self.system = system or platform.system()

    # -- is Cursor running?
    def cursor_running(self) -> bool:
        if self.system == "Darwin":
            try:
                r = subprocess.run(["pgrep", "-f", "Cursor.app/Contents/MacOS/Cursor"],
                                   capture_output=True, text=True)
                for pid in r.stdout.split():
                    cmd = subprocess.run(["ps", "-p", pid, "-o", "args="], capture_output=True, text=True).stdout
                    if "Helper" not in cmd and "Frameworks" not in cmd and "--type=" not in cmd:
                        return True
            except FileNotFoundError:
                pass
        return chatsync.is_cursor_running()

    # -- ask
    def ask(self, count: int, timeout: int) -> str:
        """Returns close | later | timeout | unavailable."""
        text = f"Cursor Mesh has {count} new chat{'s' if count != 1 else ''} to import. Close Cursor to sync?"
        if self.system == "Darwin":
            script = (
                'display dialog "' + text.replace('"', "'") + '" with title "Cursor Mesh" '
                'buttons {"Later", "Close Cursor & Sync"} default button "Close Cursor & Sync" '
                f'cancel button "Later" with icon note giving up after {int(timeout)}'
            )
            try:
                r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout + 30)
            except (FileNotFoundError, subprocess.TimeoutExpired):
                return "unavailable"
            out = (r.stdout or "") + (r.stderr or "")
            if r.returncode != 0:
                return "later" if "-128" in out or "User canceled" in out else "unavailable"
            if "gave up:true" in out:
                return "timeout"
            if "Close Cursor & Sync" in out:
                return "close"
            return "later"
        if shutil.which("zenity"):
            try:
                r = subprocess.run(["zenity", "--question", "--title=Cursor Mesh", f"--text={text}",
                                    "--ok-label=Close Cursor & Sync", "--cancel-label=Later",
                                    f"--timeout={int(timeout)}"], capture_output=True, text=True, timeout=timeout + 30)
            except subprocess.TimeoutExpired:
                return "timeout"
            return {0: "close", 5: "timeout"}.get(r.returncode, "later")
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "Cursor Mesh", f"{count} chat(s) waiting. Quit Cursor, then run: cursor-mesh chats import --apply"],
                           capture_output=True)
        return "unavailable"

    # -- quit / reopen
    def quit_cursor(self, timeout: int) -> bool:
        """Ask Cursor to quit and wait for it. Never SIGKILL."""
        if self.system == "Darwin":
            subprocess.run(["osascript", "-e", 'tell application "Cursor" to quit'], capture_output=True, text=True)
        else:
            for pid in _linux_main_pids():
                try:
                    os.kill(pid, 15)  # SIGTERM = normal window close/quit
                except OSError:
                    pass
        end = time.time() + timeout
        while time.time() < end:
            if not self.cursor_running():
                time.sleep(3)  # let state.vscdb flush its WAL
                return True
            time.sleep(1)
        return False

    def reopen(self) -> None:
        if self.system == "Darwin":
            subprocess.run(["open", "-a", "Cursor"], capture_output=True)
        else:
            exe = shutil.which("cursor")
            if exe:
                subprocess.Popen([exe], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def notify(self, text: str) -> None:
        if self.system == "Darwin":
            subprocess.run(["osascript", "-e", f'display notification "{text}" with title "Cursor Mesh"'], capture_output=True)
        elif shutil.which("notify-send"):
            subprocess.run(["notify-send", "Cursor Mesh", text], capture_output=True)


def _linux_main_pids() -> list[int]:
    out = subprocess.run(["ps", "-axo", "pid=,args="], capture_output=True, text=True).stdout
    pids = []
    for line in out.splitlines():
        pid, _, args = line.strip().partition(" ")
        if "--type=" in args or "Helper" in args:
            continue
        exe = args.split(" ", 1)[0]
        if exe.endswith("/cursor") or exe.endswith("/Cursor"):
            if pid.isdigit() and int(pid) != os.getpid():
                pids.append(int(pid))
    return pids


# ── the import step ────────────────────────────────────────────────────

def _info(state: str, pending: int, **extra: Any) -> dict[str, Any]:
    out = {"importState": state, "pendingImport": pending, "importCheckedAt": now_iso()}
    out.update(extra)
    return out


def import_step(cfg: MeshConfig, machine_id: str, *, ui: Optional[SystemUI] = None,
                settings: Optional[Settings] = None, state_path: Path = STATE_PATH,
                opts: Optional[dict] = None, now: Optional[float] = None,
                global_db: Optional[Path] = None, ws_storage: Optional[Path] = None,
                backup_dir: Optional[Path] = None, push: bool = True) -> dict[str, Any]:
    ui = ui or SystemUI()
    st = settings or Settings.from_cfg(cfg)
    now = time.time() if now is None else now
    store = cfg.private_dir
    kw: dict[str, Any] = dict(opts or {})
    if global_db:
        kw["global_db"] = global_db
    if ws_storage:
        kw["ws_storage"] = ws_storage
    plan = chatsync.plan_import(store, machine_id, **kw)
    n = len(plan.plan)
    if n == 0:
        return _info("up_to_date", 0)
    if not st.auto_import:
        return _info("disabled", n)

    def do_import(reopen: bool) -> dict[str, Any]:
        try:
            res = chatsync.apply_import(store, machine_id, plan, global_db=global_db, ws_storage=ws_storage,
                                        backup_dir=backup_dir, check_running=True)
        except RuntimeError as e:
            return _info("waiting_cursor_open", n, importError=str(e)[:160])
        finally:
            if reopen and st.reopen_cursor:
                ui.reopen()
        pushed = None
        if push and cfg.private_remote:
            pushed = chatsync.push_private(store, cfg.private_remote, f"projects: import on {machine_id}")
        left = n - res.applied
        info = _info("imported" if not res.errors else "import_errors", left,
                     importedCount=res.applied, importedAt=now_iso(), backup=res.backup,
                     keptOlderCopies=res.conflicts_kept)
        if res.errors:
            info["importError"] = "; ".join(res.errors[:3])[:240]
        if pushed:
            info["importPush"] = pushed
        if res.applied:
            ui.notify(f"Imported {res.applied} chat(s) from your other machines.")
        return info

    if not ui.cursor_running():
        return do_import(reopen=False)

    state = load_state(state_path)
    later_at = float(state.get("laterAt") or 0)
    until = later_at + st.prompt_backoff_hours * 3600
    if later_at and now < until:
        return _info("deferred", n, deferredUntil=datetime.fromtimestamp(until, timezone.utc).isoformat())

    answer = ui.ask(n, st.prompt_timeout_seconds)
    if answer == "later":
        state["laterAt"] = now
        save_state(state, state_path)
        until = now + st.prompt_backoff_hours * 3600
        return _info("deferred", n, deferredUntil=datetime.fromtimestamp(until, timezone.utc).isoformat())
    if answer == "timeout":
        return _info("no_answer", n)
    if answer != "close":
        return _info("prompt_unavailable", n)
    if not ui.quit_cursor(st.quit_timeout_seconds):
        return _info("quit_timeout", n)
    state.pop("laterAt", None)
    save_state(state, state_path)
    return do_import(reopen=True)


# ── single-run lock ───────────────────────────────────────────────────

class RunLock:
    """Only one cycle at a time (launchd + a manual run, or a slow push)."""

    def __init__(self, path: Path = LOCK_PATH):
        self.path = path
        self.fh = None

    def __enter__(self) -> bool:
        import fcntl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "w")
        try:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.fh.close()
            self.fh = None
            return False
        return True

    def __exit__(self, *a: Any) -> None:
        if self.fh:
            import fcntl
            fcntl.flock(self.fh, fcntl.LOCK_UN)
            self.fh.close()

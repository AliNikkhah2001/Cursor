"""Wrap cursaves for chat checkpoint/sync."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from .config import MeshConfig
from . import gitutil


def _cursaves_cmd() -> list[str]:
    exe = shutil.which("cursaves")
    if exe:
        return [exe]
    # fallback to local clone
    local = Path.home() / "src" / "cursaves"
    if (local / "cursor_saves").exists():
        env_python = sys.executable
        return [env_python, "-m", "cursor_saves"]
    raise RuntimeError(
        "cursaves not found on PATH. Install with: "
        "uv tool install git+https://github.com/Callum-Ward/cursaves.git"
    )


def run_cursaves(cfg: MeshConfig, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["CURSAVES_HOME"] = str(cfg.cursaves_home)
    # Ensure local clone importable if using python -m
    local = Path.home() / "src" / "cursaves"
    if local.exists():
        env["PYTHONPATH"] = f"{local}{os.pathsep}{env.get('PYTHONPATH', '')}"
    cmd = _cursaves_cmd() + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, env=env, check=check)


def ensure_cursaves_init(cfg: MeshConfig) -> None:
    cfg.cursaves_home.mkdir(parents=True, exist_ok=True)
    if not (cfg.cursaves_home / ".git").exists():
        r = run_cursaves(cfg, "init", *(["--remote", cfg.private_remote] if cfg.private_remote else []))
        if r.returncode != 0 and "already initialized" not in (r.stdout + r.stderr):
            # soft-fail: create bare structure
            gitutil.ensure_repo(cfg.cursaves_home, remote=cfg.private_remote)
            (cfg.cursaves_home / "snapshots").mkdir(exist_ok=True)


def sync_chats(cfg: MeshConfig, mode: str = "sync") -> str:
    """mode: sync | push | pull"""
    ensure_cursaves_init(cfg)
    if mode == "push":
        r = run_cursaves(cfg, "push", "--ahead")
    elif mode == "pull":
        r = run_cursaves(cfg, "pull", "--force")
    else:
        r = run_cursaves(cfg, "sync")
    out = (r.stdout or "") + (r.stderr or "")
    return out.strip() or f"cursaves {mode} exit={r.returncode}"

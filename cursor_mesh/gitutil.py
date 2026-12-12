"""Small git helpers for private/public store repos."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional


def run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=check,
        env=env,
    )


def ensure_repo(path: Path, remote: str = "", branch: str = "main") -> None:
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        run_git(path, "init", "-b", branch)
        (path / ".gitignore").write_text(".DS_Store\n")
        run_git(path, "add", ".gitignore")
        run_git(path, "commit", "-m", "Initialize cursor-mesh store", check=False)
    if remote:
        remotes = run_git(path, "remote", check=False).stdout.strip().splitlines()
        if "origin" in remotes:
            run_git(path, "remote", "set-url", "origin", remote, check=False)
        else:
            run_git(path, "remote", "add", "origin", remote, check=False)


def commit_all(path: Path, message: str) -> bool:
    run_git(path, "add", "-A", check=False)
    staged = run_git(path, "diff", "--cached", "--quiet", check=False)
    if staged.returncode == 0:
        return False
    run_git(path, "commit", "-m", message, check=False)
    return True


def push(path: Path, branch: str = "main") -> bool:
    r = run_git(path, "push", "-u", "origin", branch, check=False)
    return r.returncode == 0


def pull(path: Path, branch: str = "main") -> bool:
    r = run_git(path, "pull", "--rebase", "origin", branch, check=False)
    if r.returncode == 0:
        return True
    # empty remote / first push
    return False

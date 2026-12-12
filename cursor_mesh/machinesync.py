"""Push one machine folder to origin/main.

Fetch, commit only that folder, rebase, push. On a non-fast-forward race,
retry. If main still cannot take the commit, push machine/<id> and warn.
Other paths in the repo are not staged.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import gitutil


@dataclass
class SyncResult:
    ok: bool
    branch: Optional[str]
    committed: bool
    warning: Optional[str]


def _retryable(stderr: str) -> bool:
    """Push races and remote lock contention. A content conflict is not retryable."""
    text = (stderr or "").lower()
    needles = (
        "rejected",
        "non-fast-forward",
        "fetch first",
        "unable to create",
        "cannot lock",
        "failed to lock",
        "index.lock",
        "packed-refs",
        "remote hung up",
        "early eof",
        "connection reset",
    )
    return any(n in text for n in needles)


def _conflict(stderr: str) -> bool:
    text = (stderr or "").lower()
    return "conflict" in text or "could not apply" in text


def sync_folder(
    repo: Path,
    rel: str,
    machine_id: str,
    message: str,
    *,
    retries: int = 3,
) -> SyncResult:
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        raise ValueError(f"refusing to commit {rel}")
    if not (repo / ".git").exists():
        return SyncResult(False, None, False, "public dir is not a git checkout")

    remotes = gitutil.run_git(repo, "remote", check=False).stdout.split()
    has_origin = "origin" in remotes
    if has_origin:
        gitutil.run_git(repo, "fetch", "origin", "main", check=False)

    gitutil.run_git(repo, "add", "--", rel, check=False)
    staged = gitutil.run_git(repo, "diff", "--cached", "--quiet", "--", rel, check=False)
    committed = False
    if staged.returncode != 0:
        commit = gitutil.run_git(repo, "commit", "-m", message, "--", rel, check=False)
        committed = commit.returncode == 0
        if commit.returncode != 0:
            detail = (commit.stderr or commit.stdout or "commit failed").strip().splitlines()
            return SyncResult(False, None, False, detail[-1][:200] if detail else "commit failed")

    if not has_origin:
        return SyncResult(True, None, committed, None)

    branch = gitutil.run_git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False).stdout.strip()
    if branch != "main":
        warning = f"checkout is on {branch}, not main; pushing machine/{machine_id}"
        return _fallback(repo, machine_id, committed, warning)

    last_err = "push failed"
    attempts = max(retries, 1)
    for _attempt in range(attempts):
        fetched = gitutil.run_git(repo, "fetch", "origin", "main", check=False)
        if fetched.returncode != 0 and _retryable(fetched.stderr or fetched.stdout):
            continue
        rebase = gitutil.run_git(repo, "rebase", "origin/main", check=False)
        if rebase.returncode != 0:
            gitutil.run_git(repo, "rebase", "--abort", check=False)
            detail = (rebase.stderr or rebase.stdout or "rebase failed").strip()
            if _conflict(detail):
                return _fallback(repo, machine_id, committed, f"rebase hit a conflict; pushed machine/{machine_id} instead")
            if _retryable(detail) and _attempt + 1 < attempts:
                continue
            return _fallback(repo, machine_id, committed, f"rebase failed; pushed machine/{machine_id} instead")
        push = gitutil.run_git(repo, "push", "origin", "HEAD:main", check=False)
        if push.returncode == 0:
            return SyncResult(True, "main", committed, None)
        detail = (push.stderr or push.stdout or "push failed").strip()
        last_err = detail.splitlines()[-1] if detail else "push failed"
        if _retryable(detail) and _attempt + 1 < attempts:
            continue
        if _retryable(detail):
            break
        return _fallback(repo, machine_id, committed, f"push to main failed ({last_err[:160]}); pushed machine/{machine_id} instead")
    return _fallback(repo, machine_id, committed, f"main stayed busy after {attempts} tries ({last_err[:160]}); pushed machine/{machine_id} instead")


def _fallback(repo: Path, machine_id: str, committed: bool, warning: str) -> SyncResult:
    branch = f"machine/{machine_id}"
    push = gitutil.run_git(repo, "push", "-f", "origin", f"HEAD:refs/heads/{branch}", check=False)
    if push.returncode != 0:
        detail = (push.stderr or push.stdout or "fallback push failed").strip().splitlines()
        extra = detail[-1][:160] if detail else "fallback push failed"
        return SyncResult(False, None, committed, f"{warning} ({extra})")
    return SyncResult(True, branch, committed, warning)

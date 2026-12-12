"""Two machines can push different folders without a merge conflict."""

import json
import os
import subprocess
import threading
from pathlib import Path

from cursor_mesh.machinesync import sync_folder
from cursor_mesh.secretscan import scan_tree


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = "Test"
    env["GIT_AUTHOR_EMAIL"] = "dev@example.com"
    env["GIT_COMMITTER_NAME"] = "Test"
    env["GIT_COMMITTER_EMAIL"] = "dev@example.com"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=check,
    )


def _init_pair(tmp: Path) -> tuple[Path, Path, Path]:
    origin = tmp / "origin.git"
    git(tmp, "init", "--bare", "-b", "main", str(origin))
    seed = tmp / "seed"
    seed.mkdir()
    git(seed, "init", "-b", "main")
    git(seed, "config", "user.email", "dev@example.com")
    git(seed, "config", "user.name", "Test")
    (seed / "README.md").write_text("seed\n", encoding="utf-8")
    git(seed, "add", "README.md")
    git(seed, "commit", "-m", "seed")
    git(seed, "remote", "add", "origin", str(origin))
    git(seed, "push", "-u", "origin", "main")
    clones = []
    for name in ("a", "b"):
        dest = tmp / name
        git(tmp, "clone", str(origin), str(dest))
        git(dest, "config", "user.email", "dev@example.com")
        git(dest, "config", "user.name", "Test")
        git(dest, "config", "commit.gpgsign", "false")
        clones.append(dest)
    return origin, clones[0], clones[1]


def _write_usage(repo: Path, account: str, machine: str, marker: str) -> str:
    folder = repo / "data" / account / machine
    folder.mkdir(parents=True)
    (folder / "usage.json").write_text(json.dumps({
        "sampledAt": "2026-12-12T00:00:00+00:00",
        "accountId": account,
        "machineId": machine,
        "percent": None,
        "marker": marker,
    }), encoding="utf-8")
    return f"data/{account}/{machine}"


def test_two_accounts_two_machines_rebase_without_conflict(tmp_path: Path):
    _origin, a, b = _init_pair(tmp_path)
    rel_a = _write_usage(a, "personal-a", "mac-personal", "from-a")
    rel_b = _write_usage(b, "work-shared", "ubuntu-work", "from-b")
    # B commits first so A's push is the one that has to rebase, deterministically.
    assert sync_folder(b, rel_b, "ubuntu-work", "data: work").ok
    result_a = sync_folder(a, rel_a, "mac-personal", "data: personal")
    assert result_a.ok
    assert result_a.branch == "main"
    assert result_a.warning is None
    check = tmp_path / "check"
    git(tmp_path, "clone", str(tmp_path / "origin.git"), str(check))
    assert (check / rel_a / "usage.json").exists()
    assert (check / rel_b / "usage.json").exists()
    assert json.loads((check / rel_a / "usage.json").read_text())["marker"] == "from-a"
    assert json.loads((check / rel_b / "usage.json").read_text())["marker"] == "from-b"
    assert not scan_tree(check / "data")
    log = git(check, "log", "--merges", "--oneline").stdout
    assert log.strip() == ""


def test_concurrent_writers_do_not_conflict(tmp_path: Path):
    _origin, a, b = _init_pair(tmp_path)
    rel_a = _write_usage(a, "personal-a", "mac-personal", "from-a")
    rel_b = _write_usage(b, "work-shared", "ubuntu-work", "from-b")
    barrier = threading.Barrier(2)
    results = {}

    def run(name, repo, rel, machine):
        barrier.wait()
        results[name] = sync_folder(repo, rel, machine, f"data: {name}", retries=5)

    threads = [
        threading.Thread(target=run, args=("a", a, rel_a, "mac-personal")),
        threading.Thread(target=run, args=("b", b, rel_b, "ubuntu-work")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results["a"].ok and results["b"].ok
    assert results["a"].branch == "main" and results["b"].branch == "main"
    check = tmp_path / "check2"
    git(tmp_path, "clone", str(tmp_path / "origin.git"), str(check))
    assert (check / "data" / "personal-a" / "mac-personal" / "usage.json").exists()
    assert (check / "data" / "work-shared" / "ubuntu-work" / "usage.json").exists()


def test_conflict_falls_back_to_machine_branch(tmp_path: Path):
    origin, a, b = _init_pair(tmp_path)
    rel = _write_usage(a, "personal-a", "mac-personal", "from-a")
    assert sync_folder(a, rel, "mac-personal", "data: a").branch == "main"
    # B still has the seed commit and writes the same file.
    folder = b / "data" / "personal-a" / "mac-personal"
    folder.mkdir(parents=True)
    (folder / "usage.json").write_text(json.dumps({"marker": "from-b", "percent": None}), encoding="utf-8")
    result = sync_folder(b, rel, "mac-personal", "data: b")
    assert result.branch == "machine/mac-personal"
    assert result.warning
    main = git(b, "ls-tree", "-r", "--name-only", "origin/main").stdout
    assert "data/personal-a/mac-personal/usage.json" in main
    branch = git(origin, "ls-tree", "-r", "--name-only", "refs/heads/machine/mac-personal").stdout
    assert "usage.json" in branch


def test_rejected_main_falls_back(tmp_path: Path):
    origin, a, _b = _init_pair(tmp_path)
    hook = origin / "hooks" / "pre-receive"
    hook.write_text(
        "#!/bin/sh\n"
        "while read old new ref; do\n"
        "  if [ \"$ref\" = \"refs/heads/main\" ]; then echo rejected main >&2; exit 1; fi\n"
        "done\n",
        encoding="utf-8",
    )
    hook.chmod(0o755)
    rel = _write_usage(a, "personal-a", "mac-personal", "kept")
    result = sync_folder(a, rel, "mac-personal", "data: blocked", retries=2)
    assert result.branch == "machine/mac-personal"
    assert result.warning
    assert "machine/mac-personal" in result.warning or "pushed" in result.warning

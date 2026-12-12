"""Fail if data/ contains an email, a token, or a secret-like string."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*")
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", EMAIL_RE),
    ("jwt", JWT_RE),
    ("safe-storage", re.compile(r"cursor-safe-storage:", re.I)),
    ("session-cookie", re.compile(r"WorkosCursorSessionToken", re.I)),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github-token", re.compile(r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}")),
    ("cursor-api-key", re.compile(r"crsr_[A-Za-z0-9]{10,}")),
    ("secret-key", re.compile(r"sk-[A-Za-z0-9]{10,}")),
    ("slack-token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("aws-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("home-path", re.compile(r"(?:/Users|/home)/[A-Za-z0-9._\-]+/")),
]


class SecretsFound(RuntimeError):
    def __init__(self, findings: list["Finding"]):
        self.findings = findings
        locs = ", ".join(f"{f.path}:{f.line} ({f.kind})" for f in findings[:8])
        super().__init__(f"secret-like string in data/: {locs}")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str


def scan_text(text: str, label: str = "<text>") -> list[Finding]:
    found: list[Finding] = []
    for lineno, line in enumerate(text.splitlines() or [""], start=1):
        for kind, pat in PATTERNS:
            if pat.search(line):
                found.append(Finding(label, lineno, kind))
                break
    return found


def scan_tree(root: Path) -> list[Finding]:
    """Scan files under root. Missing root is clean (nothing to publish)."""
    if not root.exists():
        return []
    found: list[Finding] = []
    files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
    for path in files:
        if path.name.startswith("."):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            found.append(Finding(str(path), 1, "binary-or-unreadable"))
            continue
        rel = str(path)
        found.extend(scan_text(text, rel))
    return found


def assert_clean(root: Path) -> None:
    found = scan_tree(root)
    if found:
        raise SecretsFound(found)

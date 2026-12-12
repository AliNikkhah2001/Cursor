"""Allowlisted skills / rules / preference sync into the private store."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Iterable

from . import gitutil
from .config import MeshConfig


def _expand_globs(patterns: Iterable[str]) -> list[Path]:
    files: list[Path] = []
    for pattern in patterns:
        p = Path(pattern).expanduser()
        # Path.glob only works relative to a parent; handle absolute globs
        if "*" in str(p) or "?" in str(p):
            parts = p.parts
            # find first part with wildcard
            base_parts = []
            rest = []
            hit = False
            for part in parts:
                if not hit and ("*" in part or "?" in part or "[" in part):
                    hit = True
                    rest.append(part)
                elif hit:
                    rest.append(part)
                else:
                    base_parts.append(part)
            base = Path(*base_parts) if base_parts else Path("/")
            rel = str(Path(*rest)) if rest else "*"
            files.extend(sorted(base.glob(rel)))
        elif p.exists():
            files.append(p)
    # unique
    seen = set()
    out = []
    for f in files:
        if f.is_file() and f not in seen:
            seen.add(f)
            out.append(f)
    return out


def _rel_under_home(path: Path) -> Path:
    try:
        return path.expanduser().resolve().relative_to(Path.home().resolve())
    except ValueError:
        # outside home — store under external/
        return Path("external") / path.name


def sync_dotcursor_push(cfg: MeshConfig) -> list[str]:
    """Copy allowlisted files into private_dir/dotcursor and commit."""
    gitutil.ensure_repo(cfg.private_dir, remote=cfg.private_remote)
    dest_root = cfg.private_dir / "dotcursor"
    dest_root.mkdir(parents=True, exist_ok=True)

    copied: list[str] = []
    patterns = list(cfg.dotcursor.skills_globs) + list(cfg.dotcursor.rules_globs)
    for src in _expand_globs(patterns):
        rel = _rel_under_home(src)
        dest = dest_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        copied.append(str(rel))

    # curated settings subset
    settings_path = Path.home() / ".config" / "Cursor" / "User" / "settings.json"
    if not settings_path.exists():
        # macOS
        settings_path = (
            Path.home() / "Library" / "Application Support" / "Cursor" / "User" / "settings.json"
        )
    if settings_path.exists() and cfg.dotcursor.settings_keys:
        try:
            data = json.loads(settings_path.read_text())
        except json.JSONDecodeError:
            data = {}
        subset = {k: data[k] for k in cfg.dotcursor.settings_keys if k in data}
        out = dest_root / "prefs" / "settings.subset.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(subset, indent=2))
        copied.append("prefs/settings.subset.json")

    manifest = {
        "files": copied,
        "settings_keys": cfg.dotcursor.settings_keys,
    }
    (dest_root / "manifest.json").write_text(json.dumps(manifest, indent=2))
    gitutil.commit_all(cfg.private_dir, "sync dotcursor allowlist")
    if cfg.private_remote:
        gitutil.push(cfg.private_dir)
    return copied


def sync_dotcursor_pull(cfg: MeshConfig) -> list[str]:
    """Restore allowlisted files from private store onto this machine."""
    gitutil.ensure_repo(cfg.private_dir, remote=cfg.private_remote)
    if cfg.private_remote:
        gitutil.pull(cfg.private_dir)
    dest_root = cfg.private_dir / "dotcursor"
    if not dest_root.exists():
        return []
    restored = []
    for src in dest_root.rglob("*"):
        if not src.is_file() or src.name == "manifest.json":
            continue
        rel = src.relative_to(dest_root)
        if rel.parts[0] == "prefs":
            continue  # settings merge is manual/safe subset — skip overwrite by default
        if rel.parts[0] == "external":
            continue
        dest = Path.home() / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        restored.append(str(rel))
    return restored

"""Load and validate ~/.config/cursor-mesh/config.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "cursor-mesh" / "config.yaml"
DEFAULT_DATA_DIR = Path.home() / ".cursor-mesh"


@dataclass
class MachineConfig:
    id: str
    label: str


@dataclass
class AccountConfig:
    id: str
    handle: str
    role: str = "personal"
    match_email: str = ""
    match_auth_id: str = ""


@dataclass
class CategoryConfig:
    share: float


@dataclass
class ProjectRule:
    category: str
    match_remote: str = ""
    match_path: str = ""


@dataclass
class DotCursorSync:
    skills_globs: list[str] = field(default_factory=lambda: [
        str(Path.home() / ".cursor" / "skills-cursor" / "**" / "SKILL.md"),
        str(Path.home() / ".cursor" / "skills" / "**" / "SKILL.md"),
    ])
    rules_globs: list[str] = field(default_factory=list)
    settings_keys: list[str] = field(default_factory=lambda: [
        "editor.fontSize",
        "editor.fontFamily",
        "workbench.colorTheme",
    ])


@dataclass
class MeshConfig:
    poll_interval_minutes: int = 60
    private_remote: str = ""
    public_pages_remote: str = ""
    private_dir: Path = field(default_factory=lambda: DEFAULT_DATA_DIR / "private")
    public_dir: Path = field(default_factory=lambda: DEFAULT_DATA_DIR / "pages")
    pages_subdir: str = "docs"  # GitHub Pages folder inside public_dir
    cursaves_home: Path = field(default_factory=lambda: Path.home() / ".cursaves")
    manual_usage_path: Path = field(default_factory=lambda: DEFAULT_DATA_DIR / "manual-usage.json")
    billing_week_anchor: Optional[str] = None  # ISO date; else use API cycle end
    machines: dict[str, MachineConfig] = field(default_factory=dict)
    accounts: list[AccountConfig] = field(default_factory=list)
    categories: dict[str, CategoryConfig] = field(default_factory=dict)
    project_rules: list[ProjectRule] = field(default_factory=list)
    dashboard_show: list[str] = field(default_factory=lambda: [
        "accounts", "machines", "categories", "models", "pace",
    ])
    dotcursor: DotCursorSync = field(default_factory=DotCursorSync)
    raw: dict[str, Any] = field(default_factory=dict)


def _require_mapping(data: Any, label: str) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{label} must be a mapping")
    return data


def load_config(path: Optional[Path] = None) -> MeshConfig:
    cfg_path = path or DEFAULT_CONFIG_PATH
    if not cfg_path.exists():
        raise FileNotFoundError(
            f"Config not found: {cfg_path}\n"
            f"Run: cursor-mesh init"
        )
    raw = yaml.safe_load(cfg_path.read_text()) or {}
    raw = _require_mapping(raw, "config")

    machines: dict[str, MachineConfig] = {}
    for host, meta in (raw.get("machines") or {}).items():
        meta = _require_mapping(meta, f"machines.{host}")
        machines[host] = MachineConfig(
            id=str(meta["id"]),
            label=str(meta.get("label", meta["id"])),
        )

    accounts: list[AccountConfig] = []
    for entry in raw.get("accounts") or []:
        entry = _require_mapping(entry, "accounts[]")
        accounts.append(AccountConfig(
            id=str(entry["id"]),
            handle=str(entry["handle"]),
            role=str(entry.get("role", "personal")),
            match_email=str(entry.get("match_email", "")),
            match_auth_id=str(entry.get("match_auth_id", "")),
        ))

    categories: dict[str, CategoryConfig] = {}
    for name, meta in (raw.get("categories") or {}).items():
        if isinstance(meta, (int, float)):
            categories[name] = CategoryConfig(share=float(meta))
        else:
            meta = _require_mapping(meta, f"categories.{name}")
            categories[name] = CategoryConfig(share=float(meta["share"]))

    share_sum = sum(c.share for c in categories.values())
    if categories and abs(share_sum - 1.0) > 0.01:
        raise ValueError(f"categories.share must sum to 1.0 (got {share_sum})")

    rules: list[ProjectRule] = []
    for entry in raw.get("project_rules") or []:
        entry = _require_mapping(entry, "project_rules[]")
        rules.append(ProjectRule(
            category=str(entry["category"]),
            match_remote=str(entry.get("match_remote", "")),
            match_path=str(entry.get("match_path", "")),
        ))

    dash = raw.get("dashboard") or {}
    if isinstance(dash, dict):
        show = list(dash.get("show") or [
            "accounts", "machines", "categories", "models", "pace",
        ])
    else:
        show = ["accounts", "machines", "categories", "models", "pace"]

    dc_raw = raw.get("dotcursor") or {}
    dc = DotCursorSync()
    if isinstance(dc_raw, dict):
        if "skills_globs" in dc_raw:
            dc.skills_globs = list(dc_raw["skills_globs"])
        if "rules_globs" in dc_raw:
            dc.rules_globs = list(dc_raw["rules_globs"])
        if "settings_keys" in dc_raw:
            dc.settings_keys = list(dc_raw["settings_keys"])

    return MeshConfig(
        poll_interval_minutes=int(raw.get("poll_interval_minutes", 60)),
        private_remote=str(raw.get("private_remote", "")),
        public_pages_remote=str(raw.get("public_pages_remote", "")),
        private_dir=Path(raw.get("private_dir", DEFAULT_DATA_DIR / "private")).expanduser(),
        public_dir=Path(raw.get("public_dir", DEFAULT_DATA_DIR / "pages")).expanduser(),
        pages_subdir=str(raw.get("pages_subdir", "docs")),
        cursaves_home=Path(raw.get("cursaves_home", Path.home() / ".cursaves")).expanduser(),
        manual_usage_path=Path(raw.get("manual_usage_path", DEFAULT_DATA_DIR / "manual-usage.json")).expanduser(),
        billing_week_anchor=raw.get("billing_week_anchor"),
        machines=machines,
        accounts=accounts,
        categories=categories,
        project_rules=rules,
        dashboard_show=show,
        dotcursor=dc,
        raw=raw,
    )


def write_example_config(path: Path, hostname: str) -> None:
    """Write a starter config with placeholders for the three accounts."""
    path.parent.mkdir(parents=True, exist_ok=True)
    content = f"""# cursor-mesh config — edit handles/emails/remotes; never commit secrets here.
poll_interval_minutes: 60

# Private git remote for chats, skills, rules, usage reports
private_remote: ""   # e.g. git@github.com:YOU/cursor-mesh-private.git
# Public git remote for GitHub Pages (aggregate metrics only)
public_pages_remote: "https://github.com/AliNikkhah2001/Cursor.git"
pages_subdir: docs

private_dir: ~/.cursor-mesh/private
# Clone of public_pages_remote (tool repo). publish writes into pages_subdir/
public_dir: ~/src/Cursor
cursaves_home: ~/.cursaves

machines:
  {hostname}:
    id: {"mac-personal" if __import__("platform").system() == "Darwin" else "ubuntu-work"}
    label: "{"Mac personal" if __import__("platform").system() == "Darwin" else "Ubuntu work"}"
  # Your-MacBook.local:
  #   id: mac-personal
  #   label: "Mac personal"

accounts:
  - id: work-shared
    handle: meysamaghili
    role: work
    match_email: ""          # fill with that account's cursorAuth/cachedEmail
  - id: personal-a
    handle: alinkkh9
    role: personal
    match_email: "alinkkh9@gmail.com"
  - id: personal-b
    handle: alinikkhahiyan
    role: personal
    match_email: ""

categories:
  work: {{ share: 0.50 }}
  personal: {{ share: 0.30 }}
  research: {{ share: 0.20 }}

project_rules:
  # - {{ match_remote: "github.com/acme/", category: work }}
  # - {{ match_path: "*/personal/*", category: personal }}

dashboard:
  theme: ascii-terminal
  show: [accounts, machines, categories, models, pace]

dotcursor:
  skills_globs:
    - ~/.cursor/skills-cursor/**/SKILL.md
    - ~/.cursor/skills/**/SKILL.md
  rules_globs: []
  settings_keys:
    - editor.fontSize
    - editor.fontFamily
    - workbench.colorTheme
"""
    path.write_text(content)

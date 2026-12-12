"""Read-only local Cursor stats.

AI-written code and scored commits come from ~/.cursor/ai-tracking/ai-code-tracking.db.
Chat counts come from composerData rows in the global state.vscdb cursorDiskKV
table. Per-workspace allComposers lists are empty on current builds, so they
are not used.

Databases are opened immutable, and if that fails from a temporary copy.
File contents, chat titles, and message text are never read into the result.
"""

from __future__ import annotations

import json
import platform
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import unquote

from .identity import cursor_user_dir


def ai_tracking_db() -> Path:
    return Path.home() / ".cursor" / "ai-tracking" / "ai-code-tracking.db"


def global_state_db() -> Path:
    return cursor_user_dir() / "globalStorage" / "state.vscdb"


@contextmanager
def open_readonly(path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a read-only connection. Caller must not write."""
    if not path.exists():
        raise FileNotFoundError(path)
    tmp: Optional[Path] = None
    con: Optional[sqlite3.Connection] = None
    try:
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        try:
            con = sqlite3.connect(uri, uri=True)
            con.execute("SELECT 1 FROM sqlite_master LIMIT 1")
        except sqlite3.Error:
            if con is not None:
                con.close()
                con = None
            tmp = Path(tempfile.mkdtemp(prefix="cursor-mesh-"))
            dest = tmp / path.name
            shutil.copy2(path, dest)
            for suffix in ("-wal", "-shm"):
                side = Path(str(path) + suffix)
                if side.exists():
                    shutil.copy2(side, Path(str(dest) + suffix))
            con = sqlite3.connect(dest.resolve().as_uri() + "?mode=ro", uri=True)
        yield con
    finally:
        if con is not None:
            con.close()
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


def _tables(con: sqlite3.Connection) -> set[str]:
    rows = con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(r[0]) for r in rows}


def _columns(con: sqlite3.Connection, table: str) -> set[str]:
    if not table.replace("_", "").isalnum():
        return set()
    return {str(r[1]) for r in con.execute(f"PRAGMA table_info({table})")}


def _day(n: Optional[float]) -> Optional[str]:
    if n is None:
        return None
    if n > 1e12:
        n = n / 1000.0
    try:
        return datetime.fromtimestamp(n, timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def _project_base(value: Optional[str]) -> Optional[str]:
    if not value or not isinstance(value, str):
        return None
    v = value.strip()
    if v.startswith("{"):
        try:
            obj = json.loads(v)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            for key in ("fsPath", "path", "external", "uri"):
                inner = obj.get(key)
                if isinstance(inner, dict):
                    got = _project_base(inner.get("fsPath") or inner.get("path") or inner.get("external"))
                    if got:
                        return got
                elif isinstance(inner, str):
                    got = _project_base(inner)
                    if got:
                        return got
            ident = obj.get("id")
            if isinstance(ident, str) and ident and "@" not in ident and "/" not in ident:
                return ident[:80]
        return None
    if v.startswith("file://"):
        v = unquote(v[len("file://"):])
    v = v.replace("\\", "/")
    base = v.rstrip("/").split("/")[-1]
    if not base or base in {".", ".."} or "@" in base:
        return None
    return base[:80]


def _workspace_names() -> dict[str, str]:
    """Map workspaceStorage hash → folder basename. Paths are not returned."""
    root = cursor_user_dir() / "workspaceStorage"
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for path in root.glob("*/workspace.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        folder = data.get("folder") if isinstance(data, dict) else None
        base = _project_base(folder if isinstance(folder, str) else None)
        if base:
            out[path.parent.name] = base
    return out


def _add(slot: dict[str, Any], key: str, value: Optional[float]) -> None:
    if value is None:
        return
    if slot.get(key) is None:
        slot[key] = value
    else:
        slot[key] = float(slot[key]) + float(value)


def collect_ai_tracking(path: Optional[Path] = None) -> dict[str, Any]:
    db = path or ai_tracking_db()
    if not db.exists():
        return {"aiCode": None, "commits": None, "errors": [f"ai-code-tracking.db not found"]}
    try:
        with open_readonly(db) as con:
            return _read_ai(con)
    except sqlite3.Error as e:
        return {"aiCode": None, "commits": None, "errors": [f"ai-code-tracking.db: {type(e).__name__}"]}


def _read_ai(con: sqlite3.Connection) -> dict[str, Any]:
    tables = _tables(con)
    errors: list[str] = []
    ai_code = None
    commits = None
    if "ai_code_hashes" in tables:
        cols = _columns(con, "ai_code_hashes")
        time_col = "createdAt" if "createdAt" in cols else ("timestamp" if "timestamp" in cols else None)
        if time_col and "model" in cols:
            max_row = con.execute(f"SELECT MAX({time_col}) FROM ai_code_hashes").fetchone()
            div = 1000 if max_row and max_row[0] and max_row[0] > 10_000_000_000 else 1
            ai_code = []
            q = (
                f"SELECT COALESCE(NULLIF(model, ''), 'unknown'), "
                f"date({time_col} / {div}, 'unixepoch'), COUNT(*) "
                f"FROM ai_code_hashes WHERE {time_col} IS NOT NULL "
                f"GROUP BY 1, 2"
            )
            for model, day, count in con.execute(q):
                if not day:
                    continue
                ai_code.append({
                    "day": str(day),
                    "model": str(model)[:120],
                    "records": int(count),
                    "source": "local",
                })
            ai_code.sort(key=lambda r: (r["day"], r["model"]))
        else:
            errors.append("ai_code_hashes missing model or timestamp column")
            ai_code = None
    else:
        ai_code = None
        errors.append("ai_code_hashes table not found")

    if "scored_commits" in tables:
        cols = _columns(con, "scored_commits")
        time_col = "commitDate" if "commitDate" in cols else ("scoredAt" if "scoredAt" in cols else None)
        if time_col:
            max_row = con.execute(f"SELECT MAX({time_col}) FROM scored_commits").fetchone()
            div = 1000 if max_row and isinstance(max_row[0], (int, float)) and max_row[0] > 10_000_000_000 else 1
            line_cols = [
                c for c in (
                    "linesAdded", "linesDeleted", "composerLinesAdded", "composerLinesDeleted",
                    "tabLinesAdded", "tabLinesDeleted",
                ) if c in cols
            ]
            selects = ", ".join(f"SUM({c})" for c in line_cols)
            extra = f", {selects}" if selects else ""
            q = (
                f"SELECT date({time_col} / {div}, 'unixepoch'), COUNT(*){extra} "
                f"FROM scored_commits WHERE {time_col} IS NOT NULL GROUP BY 1"
            )
            commits = []
            for row in con.execute(q):
                day = row[0]
                if not day:
                    continue
                item: dict[str, Any] = {"day": str(day), "commits": int(row[1]), "source": "local"}
                for i, col in enumerate(line_cols):
                    val = row[2 + i]
                    item[col] = None if val is None else int(val)
                commits.append(item)
            commits.sort(key=lambda r: r["day"])
        else:
            commits = None
            errors.append("scored_commits missing a date column")
    else:
        commits = None
        errors.append("scored_commits table not found")
    return {"aiCode": ai_code, "commits": commits, "errors": errors}


def collect_chats(path: Optional[Path] = None) -> dict[str, Any]:
    db = path or global_state_db()
    if not db.exists():
        empty = {
            "totalChats": None,
            "byModel": None,
            "byDay": None,
            "byProject": None,
            "byMode": None,
            "projects": None,
            "errors": ["state.vscdb not found"],
        }
        return empty
    try:
        with open_readonly(db) as con:
            return _read_chats(con)
    except sqlite3.Error as e:
        return {
            "totalChats": None,
            "byModel": None,
            "byDay": None,
            "byProject": None,
            "byMode": None,
            "projects": None,
            "errors": [f"state.vscdb: {type(e).__name__}"],
        }


def _read_chats(con: sqlite3.Connection) -> dict[str, Any]:
    tables = _tables(con)
    if "cursorDiskKV" not in tables:
        return {
            "totalChats": None,
            "byModel": None,
            "byDay": None,
            "byProject": None,
            "byMode": None,
            "projects": None,
            "errors": ["cursorDiskKV table not found"],
        }
    names = _workspace_names()
    # Only metadata columns. `name`, richText, and conversation text are not selected.
    rows = con.execute(
        """
        SELECT
          json_extract(CAST(value AS TEXT), '$.createdAt'),
          json_extract(CAST(value AS TEXT), '$.lastUpdatedAt'),
          json_extract(CAST(value AS TEXT), '$.modelConfig.modelName'),
          json_extract(CAST(value AS TEXT), '$.unifiedMode'),
          json_extract(CAST(value AS TEXT), '$.totalLinesAdded'),
          json_extract(CAST(value AS TEXT), '$.totalLinesRemoved'),
          json_extract(CAST(value AS TEXT), '$.workspaceIdentifier'),
          json_extract(CAST(value AS TEXT), '$.workspaceIdentifier.id'),
          json_extract(CAST(value AS TEXT), '$.workspaceIdentifier.uri.fsPath'),
          json_extract(CAST(value AS TEXT), '$.workspaceIdentifier.uri.path'),
          json_extract(CAST(value AS TEXT), '$.workspaceId')
        FROM cursorDiskKV
        WHERE key LIKE 'composerData:%'
        """
    )
    by_model: dict[str, dict[str, Any]] = {}
    by_day: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    by_project: dict[str, dict[str, Any]] = {}
    by_mode: dict[str, int] = {}
    total = 0
    for created, updated, model, mode, added, removed, ws_obj, ws_id, fs_path, uri_path, workspace_id in rows:
        total += 1
        model_name = str(model).strip()[:120] if isinstance(model, str) and model.strip() else "unknown"
        mode_name = str(mode).strip()[:40] if isinstance(mode, str) and mode.strip() else "unknown"
        project = (
            _project_base(fs_path if isinstance(fs_path, str) else None)
            or _project_base(uri_path if isinstance(uri_path, str) else None)
            or _project_base(ws_obj if isinstance(ws_obj, str) else None)
        )
        ident = ws_id if isinstance(ws_id, str) else (workspace_id if isinstance(workspace_id, str) else None)
        if not project and ident and ident in names:
            project = names[ident]
        elif not project and ident and "@" not in ident and "/" not in ident and len(ident) <= 80:
            # Storage hash with no folder mapping is an id, not a path.
            project = None
        day = _day(float(created) if isinstance(created, (int, float)) else None)
        if day is None:
            day = _day(float(updated) if isinstance(updated, (int, float)) else None)
        lines_added = float(added) if isinstance(added, (int, float)) else None
        lines_removed = float(removed) if isinstance(removed, (int, float)) else None

        slot = by_model.setdefault(model_name, {
            "model": model_name, "chats": 0, "linesAdded": None, "linesRemoved": None, "source": "local",
        })
        slot["chats"] += 1
        _add(slot, "linesAdded", lines_added)
        _add(slot, "linesRemoved", lines_removed)
        by_mode[mode_name] = by_mode.get(mode_name, 0) + 1
        if project:
            ps = by_project.setdefault(project, {
                "project": project, "chats": 0, "linesAdded": None, "linesRemoved": None,
                "models": set(), "source": "local",
            })
            ps["chats"] += 1
            _add(ps, "linesAdded", lines_added)
            _add(ps, "linesRemoved", lines_removed)
            ps["models"].add(model_name)
        if day:
            key = (day, model_name, project or "", mode_name)
            ds = by_day.setdefault(key, {
                "day": day,
                "model": model_name,
                "project": project,
                "mode": mode_name,
                "chats": 0,
                "linesAdded": None,
                "linesRemoved": None,
                "source": "local",
            })
            ds["chats"] += 1
            _add(ds, "linesAdded", lines_added)
            _add(ds, "linesRemoved", lines_removed)

    projects = []
    for item in by_project.values():
        models = sorted(item.pop("models"))
        item["models"] = models
        projects.append(item)
    projects.sort(key=lambda r: (-r["chats"], r["project"]))
    return {
        "totalChats": total,
        "byModel": sorted(by_model.values(), key=lambda r: (-r["chats"], r["model"])),
        "byDay": sorted(by_day.values(), key=lambda r: (r["day"], r["model"], r.get("project") or "")),
        "byProject": projects,
        "byMode": [{"mode": k, "chats": v, "source": "local"} for k, v in sorted(by_mode.items())],
        "projects": projects,
        "errors": [],
    }


def platform_note() -> str:
    return platform.system()

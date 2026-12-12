"""Two-way chat and project sync through a PRIVATE git repo.

Layout of the private store (cfg.private_dir, remote cfg.private_remote):

    chats/<account>/<composerId>.json.gz      full chat (cursaves v3 snapshot + convHeaders)
    chats/<account>/<composerId>.meta.json    small index entry: times, counts, machine, project
    chats/<account>/<composerId>.conflict-<machine>-<ms>.json.gz   older copy kept on overwrite
    projects.json                             project key -> name, git remote, path per machine

Export reads Cursor's global state.vscdb read-only and can run while Cursor is open.
Import writes Cursor's databases, so it refuses while Cursor is running, checks free
space, backs up first, and only adds or replaces with a newer copy (never deletes).

Agent state blobs (agentKv:blob:*) are not exported: on this Mac they are 7.6 GB.
Imported chats show their messages; continuing an imported agent run may need a
fresh turn. Public data/ never receives anything from this module.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import unquote

from . import identity

MAX_FILE_BYTES = 90 * 1024 * 1024  # GitHub rejects files over 100 MB
SAFE = re.compile(r"[^A-Za-z0-9._-]+")
HOLDING_DEFAULT = Path.home() / "CursorMesh" / "holding"


# ── cursaves reuse (optional) ──────────────────────────────────────────

def _cursaves_importer():
    try:
        import cursor_saves.importer as imp  # type: ignore
        return imp
    except Exception:
        return None


def rewrite_paths(data: Any, old: str, new: str) -> Any:
    imp = _cursaves_importer()
    if imp is not None:
        return imp.rewrite_paths(data, old, new)
    if isinstance(data, str):
        return data.replace(old, new) if old in data else data
    if isinstance(data, dict):
        return {k: (v if k == "conversationState" else rewrite_paths(v, old, new)) for k, v in data.items()}
    if isinstance(data, list):
        return [rewrite_paths(x, old, new) for x in data]
    return data


def _header_entry(cid: str, cd: dict) -> dict:
    imp = _cursaves_importer()
    if imp is not None:
        return imp._build_composer_header_entry(cid, cd)
    return {
        "type": "head", "composerId": cid,
        "lastUpdatedAt": cd.get("lastUpdatedAt", cd.get("createdAt", 0)),
        "createdAt": cd.get("createdAt", 0),
        "unifiedMode": cd.get("unifiedMode", "agent"), "forceMode": cd.get("forceMode", ""),
        "hasUnreadMessages": False, "isArchived": False, "isDraft": False,
        "name": cd.get("name", "Imported conversation"),
    }


def is_cursor_running() -> bool:
    """macOS app binary or a Linux cursor main process (not helpers)."""
    imp = _cursaves_importer()
    if imp is not None and imp.is_cursor_running():
        return True
    try:
        out = subprocess.run(["ps", "-axo", "args"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return False
    for line in out.splitlines():
        if "Helper" in line or "--type=" in line or "Frameworks" in line:
            continue
        if "Cursor.app/Contents/MacOS/Cursor" in line:
            return True
        exe = line.split(" ", 1)[0]
        if exe.endswith("/cursor") and ("/opt/" in exe or "/usr/" in exe or "AppImage" in line or ".mount_" in exe):
            return True
    return False


# ── small helpers ──────────────────────────────────────────────────────

def _ro(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


def _range(con: sqlite3.Connection, prefix: str, keys_only: bool = False) -> Iterator[tuple]:
    end = prefix[:-1] + chr(ord(prefix[-1]) + 1)
    cols = "key" if keys_only else "key, value"
    return con.execute(f"SELECT {cols} FROM cursorDiskKV WHERE key >= ? AND key < ?", (prefix, end))


def _txt(v: Any) -> str:
    return v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else v


def _json(v: Any) -> Any:
    try:
        return json.loads(_txt(v))
    except (TypeError, ValueError):
        return None


def normalize_remote(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    u = re.sub(r"^[a-z+]+://", "", u)
    u = re.sub(r"^[^@/]+@", "", u)
    u = u.replace(":", "/", 1) if re.match(r"^[^/]+:[^/]", u) else u
    u = u[:-4] if u.endswith(".git") else u
    return u.rstrip("/").lower()


def git_remote(path: str) -> str:
    if not path or not os.path.isdir(path):
        return ""
    try:
        r = subprocess.run(["git", "-C", path, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    return normalize_remote(r.stdout) if r.returncode == 0 else ""


def project_key(path: str, remote: str = "") -> str:
    if remote:
        return "git:" + remote
    base = os.path.basename(os.path.normpath(path)) if path else ""
    return "name:" + base if base else "none"


def _uri_to_path(uri: str) -> str:
    if uri.startswith("file://"):
        return unquote(uri[len("file://"):])
    return ""


def workspace_map(ws_storage: Path) -> dict[str, str]:
    """workspace hash -> local folder path."""
    out: dict[str, str] = {}
    if not ws_storage.exists():
        return out
    for wj in ws_storage.glob("*/workspace.json"):
        try:
            data = json.loads(wj.read_text())
        except (OSError, ValueError):
            continue
        p = _uri_to_path(data.get("folder") or "")
        if p:
            out[wj.parent.name] = p
    return out


def chat_project_path(cd: dict, wsmap: dict[str, str]) -> str:
    wi = cd.get("workspaceIdentifier") or {}
    uri = wi.get("uri") or {}
    if isinstance(uri, dict) and uri.get("fsPath"):
        return str(uri["fsPath"])
    return wsmap.get(str(wi.get("id") or ""), "")


def _paths(global_db: Optional[Path], ws_storage: Optional[Path]) -> tuple[Path, Path]:
    g = global_db or identity.global_db_path()
    w = ws_storage or (identity.cursor_user_dir() / "workspaceStorage")
    return g, w


def load_projects(store: Path) -> dict[str, Any]:
    p = store / "projects.json"
    if p.exists():
        try:
            data = json.loads(p.read_text())
            if isinstance(data, dict):
                data.setdefault("projects", {})
                return data
        except ValueError:
            pass
    return {"version": 1, "projects": {}}


def save_projects(store: Path, data: dict[str, Any]) -> None:
    (store / "projects.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _chat_dir(store: Path, account: str) -> Path:
    d = store / "chats" / SAFE.sub("_", account)
    d.mkdir(parents=True, exist_ok=True)
    return d


def iter_metas(store: Path) -> Iterator[tuple[Path, dict]]:
    root = store / "chats"
    if not root.exists():
        return
    for meta in sorted(root.glob("*/*.meta.json")):
        data = _json(meta.read_bytes())
        if isinstance(data, dict) and data.get("composerId"):
            yield meta, data


# ── export ─────────────────────────────────────────────────────────────

@dataclass
class ExportResult:
    written: int = 0
    unchanged: int = 0
    empty: int = 0
    remote_newer: int = 0
    too_large: int = 0
    bytes: int = 0
    projects: int = 0
    errors: list[str] = field(default_factory=list)


def build_snapshot(con: sqlite3.Connection, cid: str, cd: dict, content_keys: list[str],
                   project_path: str, pkey: str, machine_id: str) -> dict:
    bubbles = {}
    pre = f"bubbleId:{cid}:"
    for k, v in _range(con, pre):
        j = _json(v)
        if j is not None:
            bubbles[k[len(pre):]] = j
    headers = {}
    pre = f"composerConvHeaders:{cid}:"
    for k, v in _range(con, pre):
        j = _json(v)
        if j is not None:
            headers[k[len(pre):]] = j
    checkpoints = {}
    pre = f"checkpointId:{cid}:"
    for k, v in _range(con, pre):
        j = _json(v)
        if j is not None:
            checkpoints[k[len(pre):]] = j
    contexts = {}
    pre = f"messageRequestContext:{cid}:"
    for k, v in _range(con, pre):
        j = _json(v)
        if j is not None:
            contexts[k[len(pre):]] = j
    conv_json = json.dumps(cd)
    blobs = {}
    for key in content_keys:
        h = key[len("composer.content."):]
        if h and h in conv_json:
            row = con.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (key,)).fetchone()
            if row:
                blobs[h] = _txt(row[0])
    return {
        "version": 3,
        "meshVersion": 1,
        "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sourceMachine": machine_id,
        "sourceHost": socket.gethostname(),
        "sourceProjectPath": os.path.normpath(project_path) if project_path else "",
        "projectIdentifier": pkey,
        "composerId": cid,
        "composerData": cd,
        "contentBlobs": blobs,
        "bubbleEntries": bubbles,
        "convHeaders": headers,
        "checkpoints": checkpoints,
        "agentBlobs": {},
        "messageContexts": contexts,
        "transcript": None,
    }


def _gz(obj: dict) -> bytes:
    return gzip.compress(json.dumps(obj, ensure_ascii=False).encode("utf-8"), compresslevel=6, mtime=0)


def export_chats(store: Path, account: str, machine_id: str, *, global_db: Optional[Path] = None,
                 ws_storage: Optional[Path] = None, only_ids: Optional[set[str]] = None,
                 limit: Optional[int] = None) -> ExportResult:
    gdb, wss = _paths(global_db, ws_storage)
    res = ExportResult()
    wsmap = workspace_map(wss)
    projects = load_projects(store)
    remote_cache: dict[str, str] = {}
    out_dir = _chat_dir(store, account)
    existing = {m["composerId"]: (p, m) for p, m in iter_metas(store)}
    con = _ro(gdb)
    try:
        content_keys = [k for (k,) in _range(con, "composer.content.", keys_only=True)]
        rows = list(_range(con, "composerData:", keys_only=True))
        for n, (key,) in enumerate(rows):
            if limit is not None and res.written >= limit:
                break
            cid = key.split(":", 1)[1]
            if only_ids and cid not in only_ids:
                continue
            row = con.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (key,)).fetchone()
            cd = _json(row[0]) if row else None
            if not isinstance(cd, dict):
                continue
            last = int(cd.get("lastUpdatedAt") or cd.get("createdAt") or 0)
            nb = con.execute("SELECT count(*) FROM cursorDiskKV WHERE key >= ? AND key < ?",
                             (f"bubbleId:{cid}:", f"bubbleId:{cid};")).fetchone()[0]
            if nb == 0:
                res.empty += 1
                continue
            prev = existing.get(cid)
            if prev:
                pm = prev[1]
                if int(pm.get("lastUpdatedAt") or 0) > last:
                    res.remote_newer += 1
                    continue
                if int(pm.get("lastUpdatedAt") or 0) == last and int(pm.get("bubbles") or 0) == nb:
                    res.unchanged += 1
                    continue
            ppath = chat_project_path(cd, wsmap)
            if ppath not in remote_cache:
                remote_cache[ppath] = git_remote(ppath)
            pkey = project_key(ppath, remote_cache[ppath])
            if ppath:
                entry = projects["projects"].setdefault(pkey, {
                    "key": pkey, "name": os.path.basename(os.path.normpath(ppath)),
                    "remote": remote_cache[ppath], "paths": {}})
                entry.setdefault("paths", {})[machine_id] = ppath
                if remote_cache[ppath] and not entry.get("remote"):
                    entry["remote"] = remote_cache[ppath]
            snap = build_snapshot(con, cid, cd, content_keys, ppath, pkey, machine_id)
            data = _gz(snap)
            trimmed = False
            if len(data) > MAX_FILE_BYTES:
                snap["checkpoints"] = {}
                snap["messageContexts"] = {}
                data = _gz(snap)
                trimmed = True
            target_dir = prev[0].parent if prev else out_dir
            meta = {
                "composerId": cid,
                "accountId": account,
                "sourceMachine": machine_id,
                "sourceHost": socket.gethostname(),
                "sourceProjectPath": snap["sourceProjectPath"],
                "projectKey": pkey,
                "projectName": os.path.basename(os.path.normpath(ppath)) if ppath else "",
                "name": cd.get("name") or "",
                "createdAt": int(cd.get("createdAt") or 0),
                "lastUpdatedAt": last,
                "bubbles": nb,
                "headerPages": len(snap["convHeaders"]),
                "checkpointsDropped": trimmed,
                "agentStateIncluded": False,
                "exportedAt": snap["exportedAt"],
            }
            if len(data) > MAX_FILE_BYTES:
                meta["tooLarge"] = True
                meta["bytes"] = len(data)
                res.too_large += 1
            else:
                (target_dir / f"{cid}.json.gz").write_bytes(data)
                meta["bytes"] = len(data)
                meta["sha256"] = hashlib.sha256(data).hexdigest()
                res.written += 1
                res.bytes += len(data)
            (target_dir / f"{cid}.meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    finally:
        con.close()
    res.projects = len(projects["projects"])
    save_projects(store, projects)
    return res


# ── import ─────────────────────────────────────────────────────────────

@dataclass
class ImportPlanItem:
    composerId: str
    action: str  # new | incoming_newer
    meta_path: Path
    target_path: str
    holding: bool


@dataclass
class ImportResult:
    plan: list[ImportPlanItem] = field(default_factory=list)
    skipped: int = 0
    too_large: int = 0
    applied: int = 0
    conflicts_kept: int = 0
    backup: Optional[str] = None
    errors: list[str] = field(default_factory=list)


def _local_index(gdb: Path) -> dict[str, int]:
    con = _ro(gdb)
    try:
        out = {}
        for k, v in _range(con, "composerData:"):
            cd = _json(v)
            if isinstance(cd, dict):
                out[k.split(":", 1)[1]] = int(cd.get("lastUpdatedAt") or cd.get("createdAt") or 0)
        return out
    finally:
        con.close()


def map_project(meta: dict, projects: dict[str, Any], machine_id: str, wsmap: dict[str, str],
                holding_root: Path, overrides: Optional[dict[str, str]] = None) -> tuple[str, bool]:
    """Local folder for a chat's project.

    Order: config project_paths override (by project key or project name), this
    machine's path in projects.json, a local folder with the same git remote,
    a local folder with the same name, else a holding folder.
    """
    entry = projects.get("projects", {}).get(meta.get("projectKey") or "", {})
    for k in (meta.get("projectKey") or "", entry.get("name") or meta.get("projectName") or ""):
        if k and overrides and overrides.get(k):
            return os.path.expanduser(str(overrides[k])), False
    mine = (entry.get("paths") or {}).get(machine_id)
    if mine and os.path.isdir(mine) and not entry.get("holding", {}).get(machine_id):
        return mine, False
    remote = entry.get("remote") or ""
    local_folders = sorted(set(wsmap.values()))
    if remote:
        for p in local_folders:
            if os.path.isdir(p) and git_remote(p) == remote:
                return p, False
    name = entry.get("name") or meta.get("projectName") or ""
    if name:
        for p in local_folders:
            if os.path.basename(os.path.normpath(p)) == name and os.path.isdir(p):
                return p, False
    if not meta.get("sourceProjectPath"):
        return str(holding_root / "_no-project"), True
    return str(holding_root / (SAFE.sub("_", name) or "unknown")), True


def plan_import(store: Path, machine_id: str, *, global_db: Optional[Path] = None,
                ws_storage: Optional[Path] = None, holding_root: Optional[Path] = None,
                overrides: Optional[dict[str, str]] = None) -> ImportResult:
    gdb, wss = _paths(global_db, ws_storage)
    holding_root = holding_root or HOLDING_DEFAULT
    res = ImportResult()
    local = _local_index(gdb)
    projects = load_projects(store)
    wsmap = workspace_map(wss)
    for meta_path, meta in iter_metas(store):
        cid = meta["composerId"]
        if meta.get("tooLarge") or not (meta_path.parent / f"{cid}.json.gz").exists():
            res.too_large += 1
            continue
        incoming = int(meta.get("lastUpdatedAt") or 0)
        if cid not in local:
            action = "new"
        elif incoming > local[cid]:
            action = "incoming_newer"
        else:
            res.skipped += 1
            continue
        target, holding = map_project(meta, projects, machine_id, wsmap, holding_root, overrides)
        res.plan.append(ImportPlanItem(cid, action, meta_path, target, holding))
    return res


def _free_bytes(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free


def backup_global(gdb: Path, backup_dir: Path) -> Path:
    """Copy state.vscdb (+ -wal/-shm). Never prunes older backups."""
    size = gdb.stat().st_size + sum((gdb.parent / (gdb.name + s)).stat().st_size
                                    for s in ("-wal", "-shm") if (gdb.parent / (gdb.name + s)).exists())
    need = size + 2 * 1024 ** 3
    free = _free_bytes(backup_dir)
    if free < need:
        raise RuntimeError(f"not enough free disk for a backup: need {need // 1024**3} GB, have {free // 1024**3} GB")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = backup_dir / f"state.vscdb.{stamp}"
    shutil.copy2(gdb, dest)
    for s in ("-wal", "-shm"):
        src = gdb.parent / (gdb.name + s)
        if src.exists():
            shutil.copy2(src, backup_dir / (dest.name + s))
    return dest


def _ensure_workspace(ws_storage: Path, wsmap: dict[str, str], folder: str) -> Path:
    for h, p in wsmap.items():
        if os.path.normpath(p) == os.path.normpath(folder):
            return ws_storage / h
    ws_dir = ws_storage / uuid.uuid4().hex
    ws_dir.mkdir(parents=True, exist_ok=True)
    (ws_dir / "workspace.json").write_text(json.dumps({"folder": "file://" + os.path.normpath(folder)}))
    c = sqlite3.connect(str(ws_dir / "state.vscdb"))
    c.execute("CREATE TABLE IF NOT EXISTS ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    c.execute("CREATE TABLE IF NOT EXISTS cursorDiskKV (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    c.commit()
    c.close()
    wsmap[ws_dir.name] = folder
    return ws_dir


def _register_workspace(ws_dir: Path, cid: str, cd: dict) -> None:
    c = sqlite3.connect(str(ws_dir / "state.vscdb"))
    try:
        c.execute("CREATE TABLE IF NOT EXISTS ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
        row = c.execute("SELECT value FROM ItemTable WHERE key = 'composer.composerData'").fetchone()
        data = _json(row[0]) if row else None
        if not isinstance(data, dict):
            data = {"selectedComposerIds": []}
        if "allComposers" in data:
            ids = {x.get("composerId") for x in data["allComposers"]}
            if cid not in ids:
                data["allComposers"].append(_header_entry(cid, cd))
        sel = data.setdefault("selectedComposerIds", [])
        if cid not in sel:
            sel.append(cid)
        data.setdefault("hasMigratedComposerData", True)
        data.setdefault("hasMigratedMultipleComposers", True)
        c.execute("INSERT OR REPLACE INTO ItemTable (key, value) VALUES ('composer.composerData', ?)", (json.dumps(data),))
        c.commit()
    finally:
        c.close()


def _keep_local_copy(con: sqlite3.Connection, store: Path, meta_path: Path, cid: str, machine_id: str,
                     local_last: int) -> None:
    row = con.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (f"composerData:{cid}",)).fetchone()
    cd = _json(row[0]) if row else None
    if not isinstance(cd, dict):
        return
    content_keys = [k for (k,) in _range(con, "composer.content.", keys_only=True)]
    snap = build_snapshot(con, cid, cd, content_keys, "", "", machine_id)
    data = _gz(snap)
    if len(data) <= MAX_FILE_BYTES:
        (meta_path.parent / f"{cid}.conflict-{machine_id}-{local_last}.json.gz").write_bytes(data)


def apply_import(store: Path, machine_id: str, plan: ImportResult, *, global_db: Optional[Path] = None,
                 ws_storage: Optional[Path] = None, backup_dir: Optional[Path] = None,
                 check_running: bool = True) -> ImportResult:
    gdb, wss = _paths(global_db, ws_storage)
    if check_running and is_cursor_running():
        raise RuntimeError("Cursor is running. Quit Cursor (Cmd+Q on macOS) and run the import again.")
    if not plan.plan:
        return plan
    backup_dir = backup_dir or (Path.home() / ".cursor-mesh" / "backups")
    plan.backup = str(backup_global(gdb, backup_dir))
    wsmap = workspace_map(wss)
    projects = load_projects(store)
    local = _local_index(gdb)
    touched_ws: set[Path] = set()
    con = sqlite3.connect(str(gdb))
    try:
        hdr_row = con.execute("SELECT value FROM ItemTable WHERE key = 'composer.composerHeaders'").fetchone()
        global_headers = _json(hdr_row[0]) if hdr_row else None
        for item in plan.plan:
            try:
                snap = _json(gzip.decompress((item.meta_path.parent / f"{item.composerId}.json.gz").read_bytes()))
                if not isinstance(snap, dict):
                    raise ValueError("unreadable snapshot")
                cid = item.composerId
                src = snap.get("sourceProjectPath") or ""
                dst = os.path.normpath(item.target_path)
                rw = (lambda x: rewrite_paths(x, src, dst)) if src and src != dst else (lambda x: x)
                if item.action == "incoming_newer":
                    _keep_local_copy(con, store, item.meta_path, cid, machine_id, local.get(cid, 0))
                    plan.conflicts_kept += 1
                if item.holding:
                    Path(dst).mkdir(parents=True, exist_ok=True)
                cd = rw(snap["composerData"])
                ws_dir = _ensure_workspace(wss, wsmap, dst)
                touched_ws.add(ws_dir)
                cd.setdefault("workspaceIdentifier", {})
                cd["workspaceIdentifier"] = {"id": ws_dir.name, "uri": {"$mid": 1, "fsPath": dst, "path": dst,
                                                                          "external": "file://" + dst, "scheme": "file"}}
                rows = [(f"composerData:{cid}", json.dumps(cd))]
                rows += [(f"bubbleId:{cid}:{b}", json.dumps(rw(v))) for b, v in (snap.get("bubbleEntries") or {}).items()]
                rows += [(f"composerConvHeaders:{cid}:{p}", json.dumps(v)) for p, v in (snap.get("convHeaders") or {}).items()]
                rows += [(f"checkpointId:{cid}:{k}", json.dumps(rw(v))) for k, v in (snap.get("checkpoints") or {}).items()]
                rows += [(f"messageRequestContext:{cid}:{k}", json.dumps(v)) for k, v in (snap.get("messageContexts") or {}).items()]
                rows += [(f"composer.content.{h}", v) for h, v in (snap.get("contentBlobs") or {}).items()]
                con.executemany("INSERT OR REPLACE INTO cursorDiskKV (key, value) VALUES (?, ?)", rows)
                if isinstance(global_headers, dict):
                    allc = global_headers.setdefault("allComposers", [])
                    if cid not in {x.get("composerId") for x in allc}:
                        e = _header_entry(cid, cd)
                        e["workspaceIdentifier"] = cd["workspaceIdentifier"]
                        allc.append(e)
                con.commit()
                _register_workspace(ws_dir, cid, cd)
                entry = projects["projects"].setdefault(snap.get("projectIdentifier") or item.meta_path.stem, {
                    "key": snap.get("projectIdentifier"), "name": os.path.basename(dst), "remote": "", "paths": {}})
                entry.setdefault("paths", {})[machine_id] = dst
                if item.holding:
                    entry.setdefault("holding", {})[machine_id] = True
                plan.applied += 1
            except Exception as e:  # keep going; report per chat
                con.rollback()
                plan.errors.append(f"{item.composerId[:8]}: {e}")
        if isinstance(global_headers, dict):
            con.execute("INSERT OR REPLACE INTO ItemTable (key, value) VALUES ('composer.composerHeaders', ?)",
                        (json.dumps(global_headers),))
            con.commit()
    finally:
        con.close()
    save_projects(store, projects)
    return plan


# ── private repo sync ─────────────────────────────────────────────────

def _git(store: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(store), capture_output=True, text=True)


def pull_private(store: Path, remote: str) -> str:
    if not remote:
        return "no private_remote set"
    if not (store / ".git").exists():
        _git(store, "init", "-b", "main")
    remotes = _git(store, "remote").stdout.split()
    _git(store, "remote", "set-url" if "origin" in remotes else "add", "origin", remote)
    f = _git(store, "fetch", "origin", "main")
    if f.returncode != 0:
        return "remote empty or unreachable"
    if _git(store, "rev-parse", "--verify", "HEAD").returncode != 0:
        _git(store, "reset", "--keep", "origin/main")
        return "checked out origin/main"
    r = _git(store, "rebase", "-X", "theirs", "origin/main")
    if r.returncode != 0:
        _git(store, "rebase", "--abort")
        return "rebase failed: " + (r.stderr or r.stdout).strip().splitlines()[-1][:160]
    return "up to date with origin/main"


def push_private(store: Path, remote: str, message: str, retries: int = 3) -> str:
    if not remote:
        return "no private_remote set"
    _git(store, "add", "-A", "chats", "projects.json")
    if _git(store, "diff", "--cached", "--quiet").returncode != 0:
        _git(store, "commit", "-q", "-m", message)
    last = ""
    for _ in range(retries):
        p = _git(store, "push", "-u", "origin", "HEAD:main")
        if p.returncode == 0:
            return "pushed"
        last = (p.stderr or p.stdout).strip().splitlines()[-1][:200] if (p.stderr or p.stdout) else "push failed"
        pull_private(store, remote)
    return "push failed: " + last

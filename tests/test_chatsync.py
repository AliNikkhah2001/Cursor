"""Chat export/import on throwaway COPIES of a Cursor-shaped state.vscdb."""

import gzip
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from cursor_mesh import chatsync


def _db(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE IF NOT EXISTS ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    con.execute("CREATE TABLE IF NOT EXISTS cursorDiskKV (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    return con


def _put(con, key, value):
    con.execute("INSERT OR REPLACE INTO cursorDiskKV (key, value) VALUES (?, ?)",
                (key, value if isinstance(value, str) else json.dumps(value)))


def _machine(root: Path, project: Path, chats: dict[str, int]) -> tuple[Path, Path]:
    """A fake Cursor user dir: global db + one workspace for project."""
    user = root / "User"
    (user / "globalStorage").mkdir(parents=True)
    ws = user / "workspaceStorage" / "abc123"
    ws.mkdir(parents=True)
    (ws / "workspace.json").write_text(json.dumps({"folder": "file://" + str(project)}))
    _db(ws / "state.vscdb").close()
    gdb = user / "globalStorage" / "state.vscdb"
    con = _db(gdb)
    for cid, last in chats.items():
        _put(con, f"composerData:{cid}", {
            "composerId": cid, "name": f"chat {cid}", "createdAt": 1, "lastUpdatedAt": last,
            "fullConversationHeadersOnly": [], "workspaceIdentifier": {"id": "abc123"},
            "context": {"file": str(project / "main.py")}, "conversationState": str(project) + "-opaque",
        })
        _put(con, f"bubbleId:{cid}:b1", {"bubbleId": "b1", "type": 1, "text": f"hello from {project}/main.py"})
        _put(con, f"bubbleId:{cid}:b2", {"bubbleId": "b2", "type": 2, "text": "answer"})
        _put(con, f"composerConvHeaders:{cid}:000000", [{"bubbleId": "b1", "type": 1}, {"bubbleId": "b2", "type": 2}])
    _put(con, "composerData:empty", {"composerId": "empty", "lastUpdatedAt": 5})
    con.commit()
    con.close()
    return gdb, user / "workspaceStorage"


@pytest.fixture()
def two_machines(tmp_path):
    proj_a = tmp_path / "mac" / "proj"
    proj_b = tmp_path / "linux" / "home" / "proj"
    proj_a.mkdir(parents=True)
    proj_b.mkdir(parents=True)
    a = _machine(tmp_path / "A", proj_a, {"c1": 100, "c2": 200})
    b = _machine(tmp_path / "B", proj_b, {"c2": 150, "c3": 300})
    store = tmp_path / "store"
    store.mkdir()
    return tmp_path, store, a, b, proj_a, proj_b


def _count(gdb: Path, prefix: str) -> int:
    con = sqlite3.connect(str(gdb))
    n = con.execute("SELECT count(*) FROM cursorDiskKV WHERE key LIKE ?", (prefix + "%",)).fetchone()[0]
    con.close()
    return n


def test_export_writes_one_file_per_chat_and_projects(two_machines):
    _tmp, store, (gdb, wss), _b, proj_a, _pb = two_machines
    res = chatsync.export_chats(store, "personal-a", "mac", global_db=gdb, ws_storage=wss)
    assert res.written == 2 and res.empty == 1
    files = sorted(p.name for p in (store / "chats" / "personal-a").iterdir())
    assert files == ["c1.json.gz", "c1.meta.json", "c2.json.gz", "c2.meta.json"]
    snap = json.loads(gzip.decompress((store / "chats/personal-a/c1.json.gz").read_bytes()))
    assert snap["version"] == 3 and len(snap["bubbleEntries"]) == 2 and "000000" in snap["convHeaders"]
    projects = json.loads((store / "projects.json").read_text())["projects"]
    assert projects["name:proj"]["paths"]["mac"] == str(proj_a)
    again = chatsync.export_chats(store, "personal-a", "mac", global_db=gdb, ws_storage=wss)
    assert again.written == 0 and again.unchanged == 2


def test_import_on_db_copy_adds_remaps_and_keeps_older(two_machines, monkeypatch):
    tmp, store, (gdb_a, wss_a), (gdb_b, wss_b), proj_a, proj_b = two_machines
    chatsync.export_chats(store, "personal-a", "mac", global_db=gdb_a, ws_storage=wss_a)
    # Import into a COPY of machine B's database, never the original.
    copy = tmp / "copy" / "state.vscdb"
    copy.parent.mkdir()
    shutil.copy2(gdb_b, copy)
    before = _count(copy, "composerData:")
    plan = chatsync.plan_import(store, "linux", global_db=copy, ws_storage=wss_b, holding_root=tmp / "hold")
    actions = {i.composerId: i.action for i in plan.plan}
    assert actions == {"c1": "new", "c2": "incoming_newer"}  # c2: 200 on mac beats 150 here
    # project matched by folder name -> B's own folder, not a holding folder
    assert all(i.target_path == str(proj_b) and not i.holding for i in plan.plan)
    monkeypatch.setattr(chatsync, "is_cursor_running", lambda: False)
    res = chatsync.apply_import(store, "linux", plan, global_db=copy, ws_storage=wss_b, backup_dir=tmp / "bk")
    assert res.applied == 2 and not res.errors
    assert list((tmp / "bk").iterdir()), "backup was written first"
    assert _count(copy, "composerData:") == before + 1  # add-only: c3 and the empty stub still there
    con = sqlite3.connect(str(copy))
    b1 = json.loads(con.execute("SELECT value FROM cursorDiskKV WHERE key='bubbleId:c1:b1'").fetchone()[0])
    cd = json.loads(con.execute("SELECT value FROM cursorDiskKV WHERE key='composerData:c1'").fetchone()[0])
    con.close()
    assert str(proj_b) in b1["text"] and str(proj_a) not in b1["text"]
    assert cd["conversationState"] == str(proj_a) + "-opaque"  # opaque blob untouched
    kept = list((store / "chats" / "personal-a").glob("c2.conflict-linux-150.json.gz"))
    assert kept, "older local copy of c2 kept"
    ws = sqlite3.connect(str(wss_b / "abc123" / "state.vscdb"))
    reg = json.loads(ws.execute("SELECT value FROM ItemTable WHERE key='composer.composerData'").fetchone()[0])
    ws.close()
    assert {"c1", "c2"} <= set(reg["selectedComposerIds"])
    assert _count(gdb_b, "composerData:c1") == 0, "original DB untouched"


def test_missing_project_goes_to_holding(two_machines, monkeypatch):
    tmp, store, (gdb_a, wss_a), (gdb_b, wss_b), _pa, proj_b = two_machines
    chatsync.export_chats(store, "personal-a", "mac", global_db=gdb_a, ws_storage=wss_a)
    shutil.rmtree(proj_b)
    copy = tmp / "copy2.vscdb"
    shutil.copy2(gdb_b, copy)
    plan = chatsync.plan_import(store, "linux", global_db=copy, ws_storage=wss_b, holding_root=tmp / "hold")
    assert plan.plan and all(i.holding and i.target_path.startswith(str(tmp / "hold")) for i in plan.plan)


def test_import_refuses_while_cursor_runs(two_machines, monkeypatch):
    tmp, store, (gdb_a, wss_a), (gdb_b, wss_b), _pa, _pb = two_machines
    chatsync.export_chats(store, "personal-a", "mac", global_db=gdb_a, ws_storage=wss_a)
    plan = chatsync.plan_import(store, "linux", global_db=gdb_b, ws_storage=wss_b)
    monkeypatch.setattr(chatsync, "is_cursor_running", lambda: True)
    with pytest.raises(RuntimeError, match="Cursor is running"):
        chatsync.apply_import(store, "linux", plan, global_db=gdb_b, ws_storage=wss_b, backup_dir=tmp / "bk")
    assert not (tmp / "bk").exists()


def test_backup_refuses_without_disk(tmp_path, monkeypatch):
    db = tmp_path / "state.vscdb"
    db.write_bytes(b"x" * 10)
    monkeypatch.setattr(chatsync, "_free_bytes", lambda p: 1)
    with pytest.raises(RuntimeError, match="not enough free disk"):
        chatsync.backup_global(db, tmp_path / "bk")


def test_normalize_remote():
    assert chatsync.normalize_remote("git@github.com:Ali/Repo.git") == "github.com/ali/repo"
    assert chatsync.normalize_remote("https://github.com/Ali/Repo") == "github.com/ali/repo"

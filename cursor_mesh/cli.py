"""cursor-mesh CLI."""

from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

from . import __version__, autosync, chatsync, scheduler, gitutil, identity, machinesync, pace, sync_chats, sync_dotcursor, usage
from .aggregate import build_site
from .config import DEFAULT_CONFIG_PATH, MeshConfig, load_config, write_example_config
from .migrate import migrate_reports
from .redact import redact
from .secretscan import SecretsFound, assert_clean
from .store import machine_dir, now_iso, write_status


def pages_src() -> Path:
    """Repo `pages/` when developing; the packaged copy after install."""
    here = Path(__file__).resolve().parent
    repo_pages = here.parent / "pages"
    packaged = here / "pages"
    if (here.parent / "pyproject.toml").exists() and (repo_pages / "index.html").exists():
        return repo_pages
    if (packaged / "index.html").exists():
        return packaged
    return repo_pages


def _cfg(args: argparse.Namespace) -> MeshConfig:
    return load_config(Path(args.config).expanduser() if args.config else None)


def cmd_init(args: argparse.Namespace) -> int:
    path = Path(args.config).expanduser() if args.config else DEFAULT_CONFIG_PATH
    if path.exists() and not args.force:
        print(f"Config already exists: {path}")
        print("Use --force to overwrite.")
        return 0
    write_example_config(path, hostname=socket.gethostname())
    cfg = load_config(path)
    cfg.private_dir.mkdir(parents=True, exist_ok=True)
    cfg.public_dir.mkdir(parents=True, exist_ok=True)
    gitutil.ensure_repo(cfg.private_dir, remote=cfg.private_remote)
    print(f"Wrote {path}")
    print(f"Private store: {cfg.private_dir}")
    print(f"Public checkout: {cfg.public_dir}")
    print("Each machine writes only data/<account>/<machine>/ inside the public checkout.")
    print("GitHub Actions builds the page. Run: cursor-mesh doctor")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg = _cfg(args)
    ident = identity.detect_identity(cfg)
    print("=== identity ===")
    print(identity.format_identity(ident))
    if not ident.known_machine:
        print("\nWARNING: add this hostname under machines: in config.yaml")
    if not ident.known_account:
        print("\nWARNING: set match_email for the logged-in account in config.yaml")
    print("\nRun cursor-mesh doctor to compare the token's account with the cached email.")
    return 0


def _push_folder(cfg: MeshConfig, folder: Path, machine_id: str) -> int:
    rel = str(folder.relative_to(cfg.public_dir))
    result = machinesync.sync_folder(
        cfg.public_dir,
        rel,
        machine_id,
        f"data: {rel} {time.strftime('%Y-%m-%d %H:%MZ', time.gmtime())}",
    )
    if result.warning:
        print(f"WARNING: {result.warning}", file=sys.stderr)
    if result.ok and result.branch == "main":
        print(f"sync: pushed {rel} to main")
    elif result.ok and result.branch:
        print(f"sync: pushed {rel} to {result.branch}")
    elif result.ok:
        print(f"sync: committed {rel} locally")
    else:
        print(f"sync failed: {result.warning}", file=sys.stderr)
        return 1
    return 0


def cmd_sample(args: argparse.Namespace) -> int:
    cfg = _cfg(args)
    ident = identity.detect_identity(cfg)
    folder, _probe, doc, _match = usage.collect_sample(cfg, ident)
    print(f"Wrote {folder}")
    print(usage.format_sample_line(doc))
    if not args.no_push:
        return _push_folder(cfg, folder, ident.machine.id if ident.machine else "unknown")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = None
    if args.config or DEFAULT_CONFIG_PATH.exists():
        try:
            cfg = _cfg(args)
        except FileNotFoundError:
            cfg = None
    return usage.run_doctor(cfg)


def cmd_pace(args: argparse.Namespace) -> int:
    cfg = _cfg(args)
    from .aggregate import build_metrics
    metrics = build_metrics(cfg.public_dir / "data")
    print(json_pace(metrics))
    return 0


def json_pace(metrics: dict) -> str:
    import json
    pace_block = metrics.get("pace")
    if not pace_block:
        return "pace: no data"
    return json.dumps(pace_block, indent=2)


def cmd_build(args: argparse.Namespace) -> int:
    data = Path(args.data).expanduser() if args.data else _default_data(args)
    out = Path(args.out).expanduser() if args.out else Path("site")
    built = build_site(data, out, pages_src())
    print(f"Built {built}")
    print("This directory is not committed. GitHub Actions publishes the page.")
    return 0


def _default_data(args: argparse.Namespace) -> Path:
    if args.config or DEFAULT_CONFIG_PATH.exists():
        try:
            cfg = _cfg(args)
            return cfg.public_dir / "data"
        except FileNotFoundError:
            pass
    return Path("data")


def cmd_scan(args: argparse.Namespace) -> int:
    data = Path(args.data).expanduser() if args.data else _default_data(args)
    assert_clean(data)
    print(f"clean: {data}")
    return 0


def cmd_migrate(args: argparse.Namespace) -> int:
    root = Path(args.root).expanduser() if args.root else Path.cwd()
    reports = Path(args.reports).expanduser() if args.reports else root / "docs" / "reports"
    data = Path(args.data).expanduser() if args.data else root / "data"
    written = migrate_reports(reports, data)
    print(f"migrated {len(written)} machine folder(s) into {data}")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    print("Machines do not publish the page. Use cursor-mesh tick to push data/,")
    print("and cursor-mesh build to preview the page locally.")
    if args.no_push:
        return cmd_build(args)
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    cfg = _cfg(args)
    if args.what in ("chats", "all"):
        print("=== chats ===")
        print(sync_chats.sync_chats(cfg, mode=args.mode))
    if args.what in ("dotcursor", "all"):
        print("=== dotcursor ===")
        if args.mode == "pull":
            files = sync_dotcursor.sync_dotcursor_pull(cfg)
            print(f"restored {len(files)} file(s)")
        else:
            files = sync_dotcursor.sync_dotcursor_push(cfg)
            print(f"pushed {len(files)} file(s)")
    return 0


def _import_opts(cfg: MeshConfig) -> dict:
    raw = cfg.raw or {}
    opts: dict = {}
    if raw.get("project_paths"):
        opts["overrides"] = {str(k): str(v) for k, v in dict(raw["project_paths"]).items()}
    if raw.get("holding_dir"):
        opts["holding_root"] = Path(str(raw["holding_dir"])).expanduser()
    return opts


def _chat_cycle(cfg: MeshConfig, ident: identity.Identity) -> dict:
    """Export this machine's chats to the private repo and count pending imports."""
    info: dict = {"privateRemote": bool(cfg.private_remote), "exported": None, "pendingImport": None, "error": None}
    if not cfg.private_remote:
        info["error"] = "private_remote not set"
        return info
    if not ident.account or not ident.machine:
        info["error"] = "machine or account not configured"
        return info
    store = cfg.private_dir
    store.mkdir(parents=True, exist_ok=True)
    pulled = chatsync.pull_private(store, cfg.private_remote)
    res = chatsync.export_chats(store, ident.account.id, ident.machine.id)
    pushed = chatsync.push_private(store, cfg.private_remote,
                                   f"chats: {ident.machine.id} {time.strftime('%Y-%m-%d %H:%MZ', time.gmtime())}")
    plan = chatsync.plan_import(store, ident.machine.id, **_import_opts(cfg))
    info.update({
        "exported": res.written, "changed": res.written, "unchanged": res.unchanged,
        "exportedTotal": res.written + res.unchanged, "pendingImport": len(plan.plan),
        "pull": pulled, "push": pushed,
    })
    if pushed.startswith("push failed"):
        info["error"] = redact(pushed)
    print(f"chats: exported {res.written}, unchanged {res.unchanged}, empty {res.empty}, "
          f"too large {res.too_large}; private repo {pushed}; {len(plan.plan)} chat(s) waiting to import "
          f"(quit Cursor, then run: cursor-mesh chats import --apply)")
    return info


def cmd_tick(args: argparse.Namespace) -> int:
    """Sample usage, export chats, write this machine's folder + status.json, push.

    A failed usage sample no longer stops the tick: local stats are still written
    and status.json records the failure so the page shows it.
    """
    cfg = _cfg(args)
    ident = identity.detect_identity(cfg)
    print(identity.format_identity(ident))
    if not ident.machine:
        print("tick: this hostname is not in config.machines", file=sys.stderr)
        return 1
    status: dict = {"version": 1, "attemptedAt": now_iso(), "machineId": ident.machine.id,
                    "ok": True, "stage": None, "error": None}
    folder = None
    try:
        folder, _probe, doc, match = usage.collect_sample(cfg, ident)
        print(usage.format_sample_line(doc))
        print(f"wrote {folder}")
        status["accountId"] = doc.get("accountId")
        status["tokenEmailMatch"] = match
        if match == "no match":
            print("WARNING: token and cached email do not match; labeled from the token.", file=sys.stderr)
    except Exception as e:
        status.update({"ok": False, "stage": "usage", "error": redact(str(e))[:300]})
        print(f"usage: {e}", file=sys.stderr)
        try:
            folder = usage.write_local_only(cfg, ident, str(e))
        except Exception as e2:
            print(f"local stats: {e2}", file=sys.stderr)
        if ident.account:
            status["accountId"] = ident.account.id

    try:
        status["chatSync"] = _chat_cycle(cfg, ident)
        if getattr(args, "auto_import", False) and status["chatSync"].get("privateRemote") \
                and not status["chatSync"].get("error") and ident.machine:
            imp = autosync.import_step(cfg, ident.machine.id, opts=_import_opts(cfg))
            status["chatSync"].update(imp)
            print(f"import: {imp.get('importState')} (pending {imp.get('pendingImport')}, "
                  f"imported {imp.get('importedCount', 0)})")
    except Exception as e:
        status["chatSync"] = {**(status.get("chatSync") or {}), "error": redact(str(e))[:300]}
        print(f"chats: {e}", file=sys.stderr)

    try:
        files = sync_dotcursor.sync_dotcursor_push(cfg)
        print(f"dotcursor: {len(files)} file(s)")
    except Exception as e:
        print(f"dotcursor: {e}", file=sys.stderr)

    if folder is None and ident.account:
        folder = machine_dir(cfg.public_dir / "data", ident.account.id, ident.machine.id)
    if folder is None:
        print("tick: no account matched; nothing written", file=sys.stderr)
        return 1
    write_status(folder, status)
    code = _push_folder(cfg, folder, ident.machine.id)
    return code if status["ok"] else 1


def cmd_chats(args: argparse.Namespace) -> int:
    cfg = _cfg(args)
    ident = identity.detect_identity(cfg)
    if not ident.machine:
        print("this hostname is not in config.machines", file=sys.stderr)
        return 1
    store = cfg.private_dir
    store.mkdir(parents=True, exist_ok=True)
    if args.action == "export":
        if not ident.account:
            print("logged-in Cursor account is not in config.accounts", file=sys.stderr)
            return 1
        print(chatsync.pull_private(store, cfg.private_remote))
        res = chatsync.export_chats(store, ident.account.id, ident.machine.id)
        print(f"exported {res.written}, unchanged {res.unchanged}, empty {res.empty}, newer elsewhere "
              f"{res.remote_newer}, too large {res.too_large}, {res.bytes // 1024**2} MB, {res.projects} project(s)")
        if not args.no_push:
            print(chatsync.push_private(store, cfg.private_remote,
                                        f"chats: {ident.machine.id} {time.strftime('%Y-%m-%d %H:%MZ', time.gmtime())}"))
        return 0
    if args.action == "status":
        print(chatsync.pull_private(store, cfg.private_remote) if not args.no_push else "offline")
        plan = chatsync.plan_import(store, ident.machine.id, **_import_opts(cfg))
        print(f"{len(plan.plan)} chat(s) to import, {plan.skipped} already here, {plan.too_large} too large")
        for item in plan.plan[:20]:
            print(f"  {item.action:15} {item.composerId[:8]}  -> {item.target_path}{' (holding)' if item.holding else ''}")
        return 0
    if args.action == "import":
        if cfg.private_remote and not args.no_push:
            print(chatsync.pull_private(store, cfg.private_remote))
        plan = chatsync.plan_import(store, ident.machine.id, **_import_opts(cfg))
        print(f"{len(plan.plan)} chat(s) to import ({sum(1 for i in plan.plan if i.holding)} into holding folders)")
        if not args.apply:
            print("dry run. Quit Cursor, then: cursor-mesh chats import --apply")
            return 0
        res = chatsync.apply_import(store, ident.machine.id, plan)
        print(f"imported {res.applied}, older local copies kept {res.conflicts_kept}, backup {res.backup}")
        for err in res.errors[:20]:
            print(f"  error: {err}", file=sys.stderr)
        if cfg.private_remote and not args.no_push:
            print(chatsync.push_private(store, cfg.private_remote, f"projects: import on {ident.machine.id}"))
        return 0 if not res.errors else 1
    return 1


def cmd_run(args: argparse.Namespace) -> int:
    """The whole automatic cycle: usage, stats, chat export, push, then import other machines' chats."""
    with autosync.RunLock() as got:
        if not got:
            print("run: another cursor-mesh run is in progress; skipping")
            return 0
        args.auto_import = not args.no_import
        print(f"--- cursor-mesh run {time.strftime('%Y-%m-%d %H:%M:%S')} ---")
        return cmd_tick(args)


def cmd_install_timer(args: argparse.Namespace) -> int:
    for line in scheduler.install(load=not args.no_load):
        print(line)
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    cfg = _cfg(args)
    interval = args.interval or cfg.poll_interval_minutes
    interval_s = max(int(interval), 1) * 60
    print(f"watching every {interval} minute(s). Ctrl+C to stop.")
    while True:
        print(f"\n--- tick {time.strftime('%Y-%m-%d %H:%M:%S')} ---")
        cmd_tick(args)
        time.sleep(interval_s)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="cursor-mesh",
        description="Per-machine Cursor usage sync and public dashboard",
    )
    parser.add_argument("--version", action="version", version=f"cursor-mesh {__version__}")
    parser.add_argument("--config", "-c", help="Path to config.yaml")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Write example config and create local stores")
    p_init.add_argument("--force", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_status = sub.add_parser("status", help="Show machine/account identity")
    p_status.set_defaults(func=cmd_status)

    p_doctor = sub.add_parser("doctor", help="Compare token identity and probe usage endpoints")
    p_doctor.set_defaults(func=cmd_doctor)

    p_sample = sub.add_parser("sample", help="Sample usage into this machine's data folder")
    p_sample.add_argument("--no-push", action="store_true")
    p_sample.set_defaults(func=cmd_sample)

    p_pace = sub.add_parser("pace", help="Show combined pace from data/ (no data if unmeasured)")
    p_pace.set_defaults(func=cmd_pace)

    p_build = sub.add_parser("build", help="Build the Pages site from data/ (does not commit)")
    p_build.add_argument("--data", help="data directory (default: ./data or public_dir/data)")
    p_build.add_argument("--out", help="output directory (default: ./site)")
    p_build.set_defaults(func=cmd_build)

    p_scan = sub.add_parser("scan", help="Fail if data/ contains an email, token, or secret")
    p_scan.add_argument("--data")
    p_scan.set_defaults(func=cmd_scan)

    p_mig = sub.add_parser("migrate", help="Import docs/reports into data/<account>/<machine>/")
    p_mig.add_argument("--root", help="Repo root (default: cwd)")
    p_mig.add_argument("--reports")
    p_mig.add_argument("--data")
    p_mig.set_defaults(func=cmd_migrate)

    p_pub = sub.add_parser("publish", help="Preview hint; the page is built by GitHub Actions")
    p_pub.add_argument("--no-push", action="store_true", help="Also write a local site/ preview")
    p_pub.add_argument("--data")
    p_pub.add_argument("--out")
    p_pub.set_defaults(func=cmd_publish)

    p_sync = sub.add_parser("sync", help="Sync chats and/or skills/rules to the private store")
    p_sync.add_argument("what", nargs="?", default="all", choices=["all", "chats", "dotcursor"])
    p_sync.add_argument("--mode", default="sync", choices=["sync", "push", "pull"])
    p_sync.set_defaults(func=cmd_sync)

    p_chats = sub.add_parser("chats", help="Export/import chats via the private repo")
    p_chats.add_argument("action", choices=["export", "import", "status"])
    p_chats.add_argument("--apply", action="store_true", help="import: write Cursor's DB (Cursor must be closed)")
    p_chats.add_argument("--no-push", action="store_true", help="do not pull/push the private repo")
    p_chats.set_defaults(func=cmd_chats)

    p_tick = sub.add_parser("tick", help="Sample, write this machine's folder, rebase, and push")
    p_tick.set_defaults(func=cmd_tick)

    p_run = sub.add_parser("run", help="Full automatic cycle (what launchd/systemd call): tick + import")
    p_run.add_argument("--no-import", action="store_true", help="export and push only")
    p_run.set_defaults(func=cmd_run)

    p_inst = sub.add_parser("install-timer", help="Install the hourly job (launchd on macOS, systemd --user on Linux)")
    p_inst.add_argument("--no-load", action="store_true", help="write files only")
    p_inst.set_defaults(func=cmd_install_timer)

    p_watch = sub.add_parser("watch", help="Run tick on an interval")
    p_watch.add_argument("--interval", type=int, help="Minutes between ticks")
    p_watch.set_defaults(func=cmd_watch)

    args = parser.parse_args(argv)
    try:
        raise SystemExit(args.func(args))
    except (SecretsFound, RuntimeError, ValueError, FileNotFoundError) as e:
        print(f"Error: {e}", file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print()
        raise SystemExit(130)


if __name__ == "__main__":
    main()

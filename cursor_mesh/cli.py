"""cursor-mesh CLI."""

from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

from . import __version__, gitutil, identity, machinesync, pace, sync_chats, sync_dotcursor, usage
from .aggregate import build_site
from .config import DEFAULT_CONFIG_PATH, MeshConfig, load_config, write_example_config
from .migrate import migrate_reports
from .secretscan import SecretsFound, assert_clean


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


def cmd_tick(args: argparse.Namespace) -> int:
    """Sample, write this machine's folder, commit, rebase, push."""
    cfg = _cfg(args)
    ident = identity.detect_identity(cfg)
    print(identity.format_identity(ident))
    code = 0
    folder = None
    try:
        folder, _probe, doc, match = usage.collect_sample(cfg, ident)
        print(usage.format_sample_line(doc))
        print(f"wrote {folder}")
        if match == "no match":
            print("WARNING: token and cached email do not match; labeled from the token.", file=sys.stderr)
    except Exception as e:
        print(f"usage: {e}", file=sys.stderr)
        return 1

    try:
        print(sync_chats.sync_chats(cfg, mode="sync"))
    except Exception as e:
        print(f"chats: {e}", file=sys.stderr)

    try:
        files = sync_dotcursor.sync_dotcursor_push(cfg)
        print(f"dotcursor: {len(files)} file(s)")
    except Exception as e:
        print(f"dotcursor: {e}", file=sys.stderr)

    if folder is not None and ident.machine:
        code = _push_folder(cfg, folder, ident.machine.id)
    return code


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

    p_tick = sub.add_parser("tick", help="Sample, write this machine's folder, rebase, and push")
    p_tick.set_defaults(func=cmd_tick)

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

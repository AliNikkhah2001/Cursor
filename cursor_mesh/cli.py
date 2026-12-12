"""cursor-mesh CLI."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from pathlib import Path

from . import __version__, gitutil, identity, pace, publish, sync_chats, sync_dotcursor, usage
from .config import DEFAULT_CONFIG_PATH, load_config, write_example_config


def pages_src() -> Path:
    """Prefer packaged pages/; fall back to repo-level pages/ for editable checkouts."""
    packaged = Path(__file__).resolve().parent / "pages"
    if (packaged / "index.html").exists():
        return packaged
    return Path(__file__).resolve().parent.parent / "pages"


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
    gitutil.ensure_repo(cfg.public_dir, remote=cfg.public_pages_remote)
    publish.seed_pages(cfg, pages_src())
    print(f"Wrote {path}")
    print(f"Private store: {cfg.private_dir}")
    print(f"Public pages:  {cfg.public_dir}")
    print("Edit accounts match_email / remotes, then run: cursor-mesh status")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config).expanduser() if args.config else None)
    ident = identity.detect_identity(cfg)
    print("=== identity ===")
    print(identity.format_identity(ident))
    if not ident.known_machine:
        print("\nWARNING: add this hostname under machines: in config.yaml")
    if not ident.known_account:
        print("\nWARNING: set match_email for the logged-in account in config.yaml")
    reports = publish.load_latest_reports(cfg)
    print(f"\n=== local reports ===\n{len(reports)} latest report(s) in {cfg.private_dir / 'usage' / 'latest'}")
    return 0


def cmd_sample(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config).expanduser() if args.config else None)
    ident = identity.detect_identity(cfg)
    report = usage.sample_usage(cfg, ident)
    path = usage.save_report(cfg, report)
    # also mirror into private git
    gitutil.ensure_repo(cfg.private_dir, remote=cfg.private_remote)
    gitutil.commit_all(cfg.private_dir, f"usage sample {report['handle']}@{report['machineId']}")
    if cfg.private_remote and not args.no_push:
        gitutil.push(cfg.private_dir)
    plan = report["plan"]
    print(f"Saved {path}")
    print(
        f"{report['handle']} on {report['machineId']}: "
        f"total={plan.get('totalPercentUsed')}% "
        f"auto={plan.get('autoPercentUsed')}% "
        f"api={plan.get('apiPercentUsed')}%"
    )
    return 0


def cmd_pace(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config).expanduser() if args.config else None)
    metrics = publish.build_metrics(cfg)
    print(pace.format_pace(metrics["pace"]))
    if args.json:
        print(json.dumps(metrics["pace"], indent=2))
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config).expanduser() if args.config else None)
    out = publish.publish_metrics(cfg, pages_src(), push_remote=not args.no_push)
    print(f"Published {out}")
    print(f"Pages dir: {cfg.public_dir}")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config).expanduser() if args.config else None)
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
    """One full cycle: sample -> chats sync -> dotcursor -> publish."""
    cfg = load_config(Path(args.config).expanduser() if args.config else None)
    ident = identity.detect_identity(cfg)
    print(identity.format_identity(ident))
    try:
        report = usage.sample_usage(cfg, ident)
        path = usage.save_report(cfg, report)
        print(f"usage: saved {path}")
        gitutil.ensure_repo(cfg.private_dir, remote=cfg.private_remote)
        gitutil.commit_all(cfg.private_dir, f"tick usage {report['handle']}@{report['machineId']}")
        if cfg.private_remote:
            gitutil.push(cfg.private_dir)
    except Exception as e:
        print(f"usage: skipped ({e})", file=sys.stderr)

    try:
        print(sync_chats.sync_chats(cfg, mode="sync"))
    except Exception as e:
        print(f"chats: skipped ({e})", file=sys.stderr)

    try:
        files = sync_dotcursor.sync_dotcursor_push(cfg)
        print(f"dotcursor: {len(files)} file(s)")
    except Exception as e:
        print(f"dotcursor: skipped ({e})", file=sys.stderr)

    try:
        out = publish.publish_metrics(cfg, pages_src(), push_remote=bool(cfg.public_pages_remote))
        print(f"publish: {out}")
    except Exception as e:
        print(f"publish: skipped ({e})", file=sys.stderr)
        return 1
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config).expanduser() if args.config else None)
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
        description="Multi-account Cursor sync, usage sampling, and ASCII dashboard",
    )
    parser.add_argument("--version", action="version", version=f"cursor-mesh {__version__}")
    parser.add_argument("--config", "-c", help="Path to config.yaml")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Write example config and create local stores")
    p_init.add_argument("--force", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_status = sub.add_parser("status", help="Show machine/account identity")
    p_status.set_defaults(func=cmd_status)

    p_sample = sub.add_parser("sample", help="Sample usage for the current account")
    p_sample.add_argument("--no-push", action="store_true")
    p_sample.set_defaults(func=cmd_sample)

    p_pace = sub.add_parser("pace", help="Show weekly combined pace / category budgets")
    p_pace.add_argument("--json", action="store_true")
    p_pace.set_defaults(func=cmd_pace)

    p_pub = sub.add_parser("publish", help="Build metrics.json and update public pages dir")
    p_pub.add_argument("--no-push", action="store_true")
    p_pub.set_defaults(func=cmd_publish)

    p_sync = sub.add_parser("sync", help="Sync chats and/or skills/rules")
    p_sync.add_argument(
        "what", nargs="?", default="all", choices=["all", "chats", "dotcursor"],
    )
    p_sync.add_argument(
        "--mode", default="sync", choices=["sync", "push", "pull"],
        help="chats: sync|push|pull; dotcursor: push|pull (sync=>push)",
    )
    p_sync.set_defaults(func=cmd_sync)

    p_tick = sub.add_parser("tick", help="One sample+sync+publish cycle")
    p_tick.set_defaults(func=cmd_tick)

    p_watch = sub.add_parser("watch", help="Run tick on an interval")
    p_watch.add_argument("--interval", type=int, help="Minutes between ticks (default: config)")
    p_watch.set_defaults(func=cmd_watch)

    args = parser.parse_args(argv)
    try:
        raise SystemExit(args.func(args))
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print()
        raise SystemExit(130)


if __name__ == "__main__":
    main()

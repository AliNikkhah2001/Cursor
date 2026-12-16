"""Install the hourly job: launchd on macOS, a systemd user timer on Linux."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Optional

LABEL = "com.cursor-mesh.tick"


def binary_path() -> str:
    return shutil.which("cursor-mesh") or str(Path.home() / ".local" / "bin" / "cursor-mesh")


def render_plist(binary: str, home: str, interval_seconds: int = 3600) -> str:
    path = f"{home}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array><string>{binary}</string><string>run</string></array>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>{path}</string></dict>
  <key>StartInterval</key><integer>{interval_seconds}</integer>
  <key>RunAtLoad</key><true/>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
  <key>StandardOutPath</key><string>{home}/Library/Logs/cursor-mesh.log</string>
  <key>StandardErrorPath</key><string>{home}/Library/Logs/cursor-mesh.err</string>
</dict>
</plist>
"""


def render_service(binary: str = "%h/.local/bin/cursor-mesh") -> str:
    return f"""# systemd --user unit: the full cursor-mesh cycle (usage, stats, chat export, push, import)
[Unit]
Description=cursor-mesh run (tick + chat import)

[Service]
Type=oneshot
ExecStart={binary} run
# GUI session for the keyring (token decrypt) and for the zenity / notify-send prompt.
# Adjust DISPLAY (or use WAYLAND_DISPLAY) if your session differs.
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
Environment=DISPLAY=:0
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
TimeoutStartSec=15min
"""


TIMER = """[Unit]
Description=Run cursor-mesh hourly

[Timer]
# Calendar schedule survives reboot; OnUnitActiveSec alone can stick at
# SubState=elapsed with no NEXT if the boot trigger was missed.
OnCalendar=hourly
Persistent=true
RandomizedDelaySec=90

[Install]
WantedBy=timers.target
"""


def install(load: bool = True, system: Optional[str] = None, home: Optional[Path] = None) -> list[str]:
    system = system or platform.system()
    home = home or Path.home()
    log: list[str] = []
    if system == "Darwin":
        agents = home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True, exist_ok=True)
        dest = agents / f"{LABEL}.plist"
        if dest.exists():
            bak = dest.with_suffix(".plist.bak")
            shutil.copy2(dest, bak)
            log.append(f"backed up old plist to {bak}")
        dest.write_text(render_plist(binary_path(), str(home)))
        log.append(f"wrote {dest}")
        if load:
            uid = str(os.getuid())
            subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
            r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(dest)], capture_output=True, text=True)
            log.append("launchctl bootstrap: " + ("ok" if r.returncode == 0 else (r.stderr or r.stdout).strip()))
        return log
    unit_dir = home / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "cursor-mesh.service").write_text(render_service())
    (unit_dir / "cursor-mesh.timer").write_text(TIMER)
    log.append(f"wrote {unit_dir}/cursor-mesh.service and .timer")
    if load:
        for cmd in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", "cursor-mesh.timer"]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            log.append(" ".join(cmd) + ": " + ("ok" if r.returncode == 0 else (r.stderr or r.stdout).strip()))
    return log

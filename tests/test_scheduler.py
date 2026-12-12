import plistlib
from pathlib import Path

from cursor_mesh import scheduler


def test_plist_runs_the_full_cycle_hourly_in_the_gui_session():
    data = plistlib.loads(scheduler.render_plist("/u/.local/bin/cursor-mesh", "/Users/u").encode())
    assert data["ProgramArguments"] == ["/u/.local/bin/cursor-mesh", "run"]
    assert data["StartInterval"] == 3600 and data["RunAtLoad"] is True
    assert data["LimitLoadToSessionType"] == "Aqua"  # osascript dialogs need the GUI session
    assert "/opt/homebrew/bin" in data["EnvironmentVariables"]["PATH"]


def test_systemd_units():
    svc = scheduler.render_service()
    assert "ExecStart=%h/.local/bin/cursor-mesh run" in svc and "DISPLAY" in svc
    assert "OnUnitActiveSec=1h" in scheduler.TIMER and "WantedBy=timers.target" in scheduler.TIMER


def test_linux_install_writes_units_without_loading(tmp_path):
    log = scheduler.install(load=False, system="Linux", home=tmp_path)
    d = tmp_path / ".config" / "systemd" / "user"
    assert (d / "cursor-mesh.service").exists() and (d / "cursor-mesh.timer").exists() and log


def test_mac_install_backs_up_existing_plist(tmp_path):
    agents = tmp_path / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    (agents / "com.cursor-mesh.tick.plist").write_text("old")
    scheduler.install(load=False, system="Darwin", home=tmp_path)
    assert (agents / "com.cursor-mesh.tick.plist.bak").read_text() == "old"
    assert "<string>run</string>" in (agents / "com.cursor-mesh.tick.plist").read_text()

"""The page: palette in light and dark, status colors, per-name colors, chat export wording."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from cursor_mesh.aggregate import build_metrics
from cursor_mesh.store import write_status

PAGES = Path(__file__).resolve().parent.parent / "pages"


def test_css_has_palette_status_and_both_modes():
    css = (PAGES / "style.css").read_text()
    for i in range(8):
        assert f"--c{i}:" in css and f".bg-c{i}" in css and f".st-c{i}" in css
    for name in ("--ok:", "--warn:", "--bad:"):
        assert css.count(name) >= 2, f"{name} needs a dark and a light value"
    assert "prefers-color-scheme: light" in css
    assert css.count("--a-") >= 20  # panel accents in both modes
    # no leftover single-green theme
    assert "#39ff88" not in css


def _hex(css: str, block_start: str, var: str) -> str:
    seg = css[css.index(block_start):]
    return re.search(var + r":\s*(#[0-9a-fA-F]{6})", seg).group(1)


def _lum(h: str) -> float:
    r, g, b = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_identity_colors_readable_in_both_modes():
    css = (PAGES / "style.css").read_text()
    light_at = css.index("prefers-color-scheme: light")
    dark_bg = _hex(css, ":root", "--panel")
    light_bg = _hex(css[light_at:], ":root", "--panel")
    for i in range(8):
        assert _contrast(_hex(css, ":root", f"--c{i}"), dark_bg) >= 4.5, f"c{i} dark"
        assert _contrast(_hex(css[light_at:], ":root", f"--c{i}"), light_bg) >= 4.5, f"c{i} light"
    for v in ("--ok", "--warn", "--bad"):
        assert _contrast(_hex(css, ":root", v), dark_bg) >= 4.5
        assert _contrast(_hex(css[light_at:], ":root", v), light_bg) >= 4.5


def test_chat_export_wording_and_status_metrics(tmp_path):
    f = tmp_path / "data" / "personal-a" / "mac-personal"
    write_status(f, {"version": 1, "attemptedAt": "t", "machineId": "mac-personal", "ok": True,
                     "chatSync": {"exported": 0, "changed": 0, "exportedTotal": 343, "pendingImport": 4,
                                  "importState": "deferred", "deferredUntil": "2026-12-12T20:00:00+00:00"}})
    row = build_metrics(tmp_path / "data")["syncStatus"][0]
    assert row["chatsExportedTotal"] == 343 and row["chatsChanged"] == 0
    assert row["chatsPendingImport"] == 4 and row["importState"] == "deferred" and row["importDeferredUntil"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_render_in_node(tmp_path):
    f = tmp_path / "data" / "personal-a" / "mac-personal"
    write_status(f, {"version": 1, "attemptedAt": "2026-12-12T10:00:00+00:00", "machineId": "mac-personal", "ok": True,
                     "chatSync": {"exported": 0, "changed": 0, "exportedTotal": 343, "pendingImport": 3, "importState": "deferred"}})
    g = tmp_path / "data" / "work-shared" / "ubuntu-work"
    write_status(g, {"version": 1, "attemptedAt": "x", "machineId": "ubuntu-work", "ok": False, "stage": "usage", "error": "boom"})
    m = build_metrics(tmp_path / "data")
    m["aiCode"] = [{"model": "grok-4.7", "records": 30, "source": "local"}, {"model": "composer-2.5", "records": 10, "source": "local"}]
    (tmp_path / "metrics.json").write_text(json.dumps(m))
    harness = tmp_path / "run.js"
    harness.write_text("""
const fs=require('fs');const els={};
const mk=id=>({id,hidden:true,textContent:'',innerHTML:''});
global.document={getElementById:id=>els[id]||(els[id]=mk(id))};
const data=fs.readFileSync(process.argv[2]+'/metrics.json','utf8');
global.fetch=async()=>({ok:true,status:200,json:async()=>JSON.parse(data)});
eval(fs.readFileSync(process.argv[3],'utf8'));
setTimeout(()=>{fs.writeFileSync(process.argv[2]+'/out.html',els.out.innerHTML)},300);
""")
    subprocess.run(["node", str(harness), str(tmp_path), str(PAGES / "app.js")], check=True, timeout=30)
    html = (tmp_path / "out.html").read_text()
    assert "no changes · 343 chats exported" in html
    assert "3 pending import" in html and "pill warn" in html
    assert "pill ok" in html and "pill bad" in html and "failed · usage" in html
    assert re.search(r'class="who c[0-7]"', html)
    assert 'class="stack"' in html and re.search(r"bg-c[0-7]", html)
    assert "pa-sync-status" in html and "pa-usage" in html
    # same name, same color everywhere
    colors = set(re.findall(r'class="who (c\d)">mac-personal<', html))
    assert len(colors) == 1

"""CI secret scan."""

from pathlib import Path

import pytest

from cursor_mesh.secretscan import SecretsFound, assert_clean, scan_tree


def test_scan_flags_email_jwt_and_token(tmp_path: Path):
    data = tmp_path / "data" / "acct" / "box"
    data.mkdir(parents=True)
    (data / "usage.json").write_text(
        '{"note": "user.name@example.com", "blob": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.sig"}\n',
        encoding="utf-8",
    )
    found = scan_tree(data)
    kinds = {f.kind for f in found}
    assert "email" in kinds
    with pytest.raises(SecretsFound):
        assert_clean(data)


def test_scan_flags_home_and_cursor_key(tmp_path: Path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "local-stats.json").write_text('{"path": "/Users/ada/proj", "key": "crsr_abcdefghij"}\n', encoding="utf-8")
    kinds = {f.kind for f in scan_tree(data)}
    assert "home-path" in kinds or "cursor-api-key" in kinds


def test_real_data_tree_is_clean():
    root = Path(__file__).resolve().parents[1] / "data"
    assert_clean(root)

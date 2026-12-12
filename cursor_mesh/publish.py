"""Local page preview.

Machines do not commit the built page or an aggregate. `cursor-mesh build`
writes `site/` for a preview. GitHub Actions is what deploys it.
"""

from __future__ import annotations

from pathlib import Path

from .aggregate import build_site


def preview(data_dir: Path, out_dir: Path, pages: Path) -> Path:
    return build_site(data_dir, out_dir, pages)

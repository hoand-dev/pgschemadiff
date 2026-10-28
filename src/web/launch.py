"""Launch the local web UI."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def run(*, config_path: Path | None, port: int, open_browser: bool) -> None:
    """Start the web server (implemented in the next web task)."""
    raise NotImplementedError

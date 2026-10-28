"""``pgsd web`` — start the local web UI."""

from __future__ import annotations

from typing import TYPE_CHECKING

import typer

if TYPE_CHECKING:
    from pathlib import Path

_INSTALL_HINT = "The web UI needs extra packages: pip install 'pgschemadiff[web]'"


def launch(*, config_path: Path | None, port: int, open_browser: bool) -> None:
    """Start the web UI, or exit 2 when the optional web dependencies are missing."""
    try:
        from presentation.web.launch import run  # noqa: PLC0415 - web dependencies stay optional
    except ModuleNotFoundError as error:
        if error.name in {"starlette", "uvicorn"}:
            typer.echo(_INSTALL_HINT, err=True)
            raise typer.Exit(code=2) from error
        raise
    run(config_path=config_path, port=port, open_browser=open_browser)

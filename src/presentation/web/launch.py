"""Launch the local web UI."""

from __future__ import annotations

import secrets
import socket
import webbrowser
from typing import TYPE_CHECKING

import typer
import uvicorn

from presentation.composition import create_tui_dependencies
from presentation.web.api import build_app
from presentation.web.server import ServerConfig

if TYPE_CHECKING:
    from pathlib import Path


def run(*, config_path: Path | None, port: int, open_browser: bool) -> None:
    """Start Uvicorn on loopback with one per-launch access token."""
    token = secrets.token_urlsafe(32)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        bound_port = sock.getsockname()[1]
        deps = create_tui_dependencies(config_path)
        app = build_app(deps, ServerConfig(token=token, port=bound_port))
        url = f"http://127.0.0.1:{bound_port}/overview?token={token}"
        typer.echo(f"pgsd web: {url}")
        if open_browser:
            webbrowser.open(url)
        # Bound SSE draining so shutdown reaches lifespan and cancels active applies.
        uvicorn.Server(
            uvicorn.Config(
                app,
                log_level="warning",
                lifespan="on",
                timeout_graceful_shutdown=1,
                # Uvicorn picks ProactorEventLoop on Windows, which Psycopg async rejects.
                loop="presentation.composition:EVENT_LOOP_FACTORY",
            )
        ).run(sockets=[sock])

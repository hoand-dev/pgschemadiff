"""Launch the local web UI."""

from __future__ import annotations

import secrets
import socket
import webbrowser
from typing import TYPE_CHECKING

import typer
import uvicorn

from presentation.composition import create_tui_dependencies
from presentation.web.server import ServerConfig, create_app

if TYPE_CHECKING:
    from pathlib import Path


def run(*, config_path: Path | None, port: int, open_browser: bool) -> None:
    """Start Uvicorn on loopback with one per-launch access token."""
    token = secrets.token_urlsafe(32)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", port))
        sock.listen(128)
        bound_port = sock.getsockname()[1]
        create_tui_dependencies(config_path)
        app = create_app(ServerConfig(token=token, port=bound_port))
        url = f"http://127.0.0.1:{bound_port}/overview?token={token}"
        typer.echo(f"pgsd web: {url}")
        if open_browser:
            webbrowser.open(url)
        uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on")).run(sockets=[sock])

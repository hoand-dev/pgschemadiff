from __future__ import annotations

import asyncio
import re
import webbrowser
from typing import TYPE_CHECKING

import uvicorn

from presentation.web import launch as web_launch

if TYPE_CHECKING:
    import socket
    from pathlib import Path

    import pytest


def test_run_binds_loopback_prints_token_url_and_opens_same_url(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    opened_urls: list[str] = []
    bound_addresses: list[tuple[str, int]] = []
    config_paths: list[Path | None] = []

    def fake_run(
        server: uvicorn.Server,
        sockets: list[socket.socket] | None = None,
    ) -> None:
        assert sockets is not None
        bound_addresses.extend(sock.getsockname()[:2] for sock in sockets)
        # Psycopg async cannot run on Windows' default ProactorEventLoop.
        assert server.config.get_loop_factory() is asyncio.SelectorEventLoop

    def fake_create_dependencies(config_path: Path | None) -> None:
        config_paths.append(config_path)

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    monkeypatch.setattr(webbrowser, "open", opened_urls.append)
    monkeypatch.setattr(
        web_launch,
        "create_tui_dependencies",
        fake_create_dependencies,
        raising=False,
    )
    config_path = tmp_path / "profiles.yaml"

    web_launch.run(config_path=config_path, port=0, open_browser=True)

    captured = capsys.readouterr()
    match = re.search(r"http://127\.0\.0\.1:(\d+)/overview\?token=([^\s]+)", captured.out)
    assert match is not None
    url = match.group(0)
    assert opened_urls == [url]
    assert config_paths == [config_path]
    assert len(bound_addresses) == 1
    assert bound_addresses[0][0] == "127.0.0.1"
    assert bound_addresses[0][1] == int(match.group(1))

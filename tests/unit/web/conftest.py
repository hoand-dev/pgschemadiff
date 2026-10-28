from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from starlette.testclient import TestClient

from presentation.web.server import ServerConfig, create_app

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def tmp_static(tmp_path: Path) -> Path:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>INDEX</html>", encoding="utf-8")
    return static_dir


@pytest.fixture
def client(tmp_static: Path) -> TestClient:
    app = create_app(ServerConfig(token="t", port=8000, static_dir=tmp_static))
    return TestClient(app, base_url="http://127.0.0.1:8000")


@pytest.fixture
def authed_client(client: TestClient) -> TestClient:
    response = client.get("/?token=t", follow_redirects=False)
    assert response.status_code == 303
    return client

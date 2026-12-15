from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.testclient import TestClient

from presentation.web.server import ServerConfig, create_app

if TYPE_CHECKING:
    from pathlib import Path


def test_api_without_cookie_returns_json_unauthorized(client: TestClient) -> None:
    response = client.get("/api/x")

    assert response.status_code == 401
    assert response.json() == {"error": "Unauthorized."}


def test_page_without_cookie_returns_instructions(client: TestClient) -> None:
    response = client.get("/overview")

    assert response.status_code == 401
    assert response.text == "Open the URL printed by `pgsd web` in your terminal."


def test_wrong_host_is_rejected(tmp_static: Path) -> None:
    app = create_app(ServerConfig(token="t", port=8000, static_dir=tmp_static))
    client = TestClient(app, base_url="http://evil.test:8000")

    response = client.get("/overview")

    assert response.status_code == 400
    assert response.text == "Bad host"


def test_token_exchange_redirects_without_token_and_sets_cookie(client: TestClient) -> None:
    response = client.get("/diff/d0001?token=t&mode=tree", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/diff/d0001?mode=tree"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie


def test_wrong_token_is_rejected(client: TestClient) -> None:
    response = client.get("/overview?token=wrong", follow_redirects=False)

    assert response.status_code == 401
    assert response.text == "Invalid token"


def test_post_with_foreign_origin_is_rejected(authed_client: TestClient) -> None:
    response = authed_client.post(
        "/api/x",
        json={},
        headers={"origin": "http://evil.test:8000"},
    )

    assert response.status_code == 403
    assert response.json() == {"error": "Forbidden."}


def test_post_with_non_json_content_type_is_rejected(authed_client: TestClient) -> None:
    response = authed_client.post(
        "/api/x",
        content="payload",
        headers={
            "content-type": "text/plain",
            "origin": "http://127.0.0.1:8000",
        },
    )

    assert response.status_code == 403
    assert response.json() == {"error": "Forbidden."}


def test_put_with_foreign_origin_is_rejected(authed_client: TestClient) -> None:
    response = authed_client.put("/api/x", json={}, headers={"origin": "http://evil.test:8000"})

    assert response.status_code == 403
    assert response.json() == {"error": "Forbidden."}


def test_put_with_non_json_content_type_is_rejected(authed_client: TestClient) -> None:
    response = authed_client.put(
        "/api/x",
        content="payload",
        headers={"content-type": "text/plain", "origin": "http://127.0.0.1:8000"},
    )

    assert response.status_code == 403
    assert response.json() == {"error": "Forbidden."}


def test_delete_with_foreign_origin_is_rejected(authed_client: TestClient) -> None:
    response = authed_client.delete("/api/x", headers={"origin": "http://evil.test:8000"})

    assert response.status_code == 403
    assert response.json() == {"error": "Forbidden."}


def test_delete_with_same_origin_does_not_require_json(authed_client: TestClient) -> None:
    response = authed_client.delete("/api/x", headers={"origin": "http://127.0.0.1:8000"})

    assert response.status_code != 403


def test_authenticated_spa_route_serves_index_and_unknown_api_is_json(
    authed_client: TestClient,
) -> None:
    page = authed_client.get("/diff/d0001")
    unknown_api = authed_client.get("/api/unknown")

    assert page.status_code == 200
    assert page.text == "<html>INDEX</html>"
    assert unknown_api.status_code == 404
    assert unknown_api.json() == {"error": "Not found."}


def test_security_and_api_cache_headers_are_present(authed_client: TestClient) -> None:
    page = authed_client.get("/overview")
    api = authed_client.get("/api/unknown")

    assert page.headers["content-security-policy"] == (
        "default-src 'self'; style-src 'self' 'unsafe-inline'"
    )
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["referrer-policy"] == "no-referrer"
    assert api.headers["cache-control"] == "no-store"
    # Pages and assets revalidate, so an upgraded server never runs stale JS.
    assert page.headers["cache-control"] == "no-cache"


def test_authenticated_real_static_assets_are_served() -> None:
    app = create_app(ServerConfig(token="t", port=8000))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.get("/?token=t", follow_redirects=False)

        script = client.get("/static/app.js")
        font = client.get("/static/fonts/JetBrainsMono-Regular.woff2")

    assert script.status_code == 200
    assert script.headers["content-type"].split(";", 1)[0] == "application/javascript"
    assert font.status_code == 200


def test_token_exchange_never_redirects_off_site(client: TestClient) -> None:
    response = client.get(
        "http://127.0.0.1:8000//example.com/overview?token=t", follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/example.com/overview"

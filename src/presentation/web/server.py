"""Starlette application and request guards for the local web UI."""

from __future__ import annotations

import mimetypes
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

if TYPE_CHECKING:
    from collections.abc import Sequence

    from starlette.responses import Response
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

COOKIE_NAME = "pgsd_session"
UNAUTHORIZED_PAGE = "Open the URL printed by `pgsd web` in your terminal."
_CSP = b"default-src 'self'; style-src 'self' 'unsafe-inline'"


@dataclass(frozen=True)
class ServerConfig:
    token: str
    port: int
    static_dir: Path = Path(__file__).parent / "static"


def _api_not_found(_request: Request) -> JSONResponse:
    return JSONResponse({"error": "Not found."}, status_code=404)


def create_app(config: ServerConfig, api_routes: Sequence[BaseRoute] = ()) -> Starlette:
    """Build the secured API/static app with a GET-only SPA fallback."""
    mimetypes.add_type("application/javascript", ".js")
    routes: list[BaseRoute] = [
        Mount(
            "/static",
            app=StaticFiles(directory=config.static_dir, check_dir=False),
            name="static",
        ),
        Mount(
            "/api",
            routes=[*api_routes, Route("/{path:path}", _api_not_found)],
            name="api",
        ),
        Route(
            "/{path:path}",
            lambda _request: FileResponse(config.static_dir / "index.html"),
            methods=["GET"],
            name="spa",
        ),
    ]
    app = Starlette(routes=routes)
    app.add_middleware(SecurityMiddleware, token=config.token, port=config.port)
    return app


class SecurityMiddleware:
    """Enforce loopback host, launch token, and same-origin unsafe requests."""

    def __init__(self, app: ASGIApp, *, token: str, port: int) -> None:
        self._app = app
        self._token = token
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self._hosts = hosts
        self._origins = {f"http://{host}" for host in hosts}

    def _token_matches(self, value: str) -> bool:
        return secrets.compare_digest(value.encode("utf-8"), self._token.encode("utf-8"))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        request = Request(scope)
        if request.headers.get("host") not in self._hosts:
            await PlainTextResponse("Bad host", status_code=400)(scope, receive, send)
            return

        supplied_token = request.query_params.get("token")
        if supplied_token is not None:
            if not self._token_matches(supplied_token):
                await PlainTextResponse("Invalid token", status_code=401)(scope, receive, send)
                return
            query = urlencode(
                [
                    (key, value)
                    for key, value in request.query_params.multi_items()
                    if key != "token"
                ]
            )
            # One leading slash: "//host" would be a protocol-relative off-site redirect.
            target = "/" + request.url.path.lstrip("/") + (f"?{query}" if query else "")
            response: Response = RedirectResponse(target, status_code=303)
            response.set_cookie(
                COOKIE_NAME,
                self._token,
                httponly=True,
                samesite="strict",
                path="/",
            )
            await response(scope, receive, send)
            return

        cookie = request.cookies.get(COOKIE_NAME, "")
        if not self._token_matches(cookie):
            if request.url.path.startswith("/api/"):
                response = JSONResponse({"error": "Unauthorized."}, status_code=401)
            else:
                response = PlainTextResponse(UNAUTHORIZED_PAGE, status_code=401)
            await response(scope, receive, send)
            return

        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("origin") not in self._origins:
                await JSONResponse({"error": "Forbidden."}, status_code=403)(scope, receive, send)
                return
            if request.method in {"POST", "PUT", "PATCH"}:
                content_type = (
                    request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                )
                if content_type != "application/json":
                    await JSONResponse({"error": "Forbidden."}, status_code=403)(
                        scope, receive, send
                    )
                    return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (b"content-security-policy", _CSP),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                ]
                if request.url.path.startswith("/api/"):
                    headers.append((b"cache-control", b"no-store"))
                else:
                    # Revalidate pages and assets so an upgraded server never runs stale JS.
                    headers.append((b"cache-control", b"no-cache"))
                message["headers"] = [*message.get("headers", []), *headers]
            await send(message)

        await self._app(scope, receive, send_with_headers)

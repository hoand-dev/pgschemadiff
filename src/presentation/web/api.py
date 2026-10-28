"""JSON API for the local web UI."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.responses import JSONResponse
from starlette.routing import Route

from application.sql_emit.risk import RiskLevel
from presentation import workflow
from presentation.composition import check_connectivity
from presentation.web.serialize import (
    CAPABILITIES,
    bundle_json,
    comparison_json,
    diff_json,
    history_json,
    migration_json,
    profiles_json,
)
from presentation.web.server import create_app
from presentation.web.session import Busy, WebSession

if TYPE_CHECKING:
    from starlette.applications import Starlette
    from starlette.requests import Request

    from domain.models.profile import Profile
    from presentation.composition import TuiDependencies
    from presentation.web.server import ServerConfig


@dataclass
class WebContext:
    deps: TuiDependencies
    session: WebSession
    runs: Any | None = None
    profiles_loaded: bool = False


def _error(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def _busy() -> JSONResponse:
    return _error("Another operation is running.", 409)


async def _body(request: Request) -> dict[str, object] | None:
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


async def _load_profiles(ctx: WebContext) -> None:
    if not ctx.profiles_loaded:
        ctx.session.profiles = tuple(await workflow.load_profiles(ctx.deps))
        ctx.profiles_loaded = True


def _profiles_named(ctx: WebContext, name: str) -> tuple[Profile, ...]:
    return tuple(profile for profile in ctx.session.profiles if profile.name == name)


def _config_path(ctx: WebContext) -> Path:
    return ctx.deps.profile_loader.config_path


def _expanduser(value: str) -> Path:
    return Path(value).expanduser()


async def _expanded_path(value: str) -> Path:
    return await asyncio.to_thread(_expanduser, value)


def routes(ctx: WebContext) -> list[Route]:  # noqa: PLR0915 - endpoint closures share one context
    async def get_profiles(_request: Request) -> JSONResponse:
        try:
            await _load_profiles(ctx)
        except workflow.WorkflowError as error:
            return _error(str(error))
        return JSONResponse(profiles_json(ctx.session, _config_path(ctx)))

    async def select_profile(request: Request) -> JSONResponse:
        if await _body(request) is None:
            return _error("Invalid request.")
        try:
            await _load_profiles(ctx)
        except workflow.WorkflowError as error:
            return _error(str(error))
        matches = _profiles_named(ctx, request.path_params["name"])
        if not matches:
            return _error("Profile not found.", 404)
        if len(matches) > 1:
            return _error("Profile name is ambiguous.", 409)
        if "apply" in ctx.session.active:
            return _busy()
        profile = matches[0]
        ctx.session.select_profile(profile)
        return JSONResponse(profiles_json(ctx.session, _config_path(ctx)))

    async def test_profile(request: Request) -> JSONResponse:
        if await _body(request) is None:
            return _error("Invalid request.")
        try:
            await _load_profiles(ctx)
        except workflow.WorkflowError as error:
            return _error(str(error))
        matches = _profiles_named(ctx, request.path_params["name"])
        if not matches:
            return _error("Profile not found.", 404)
        if len(matches) > 1:
            return _error("Profile name is ambiguous.", 409)
        profile = matches[0]
        source, target = await asyncio.gather(
            check_connectivity(profile.source.dsn()),
            check_connectivity(profile.target.dsn()),
            return_exceptions=True,
        )
        return JSONResponse(
            {
                "source": "failed" if isinstance(source, BaseException) else "ok",
                "target": "failed" if isinstance(target, BaseException) else "ok",
            }
        )

    async def compare(request: Request) -> JSONResponse:
        if await _body(request) is None:
            return _error("Invalid request.")
        profile = ctx.session.selected_profile
        if profile is None:
            return _error(workflow.MSG_NO_PROFILE)
        try:
            workflow.check_profile_supported(profile)
            with ctx.session.exclusive("compare"):
                comparison = await workflow.compare_profile(ctx.deps, profile)
                if ctx.session.selected_profile is not profile:
                    return _error("Session changed while operation was running.", 409)
                ctx.session.comparison = comparison
                ctx.session.clear_migration()
            return JSONResponse(comparison_json(ctx.session))
        except Busy:
            return _busy()
        except workflow.WorkflowError as error:
            return _error(str(error))

    async def get_comparison(_request: Request) -> JSONResponse:
        return JSONResponse(comparison_json(ctx.session))

    async def get_diff(request: Request) -> JSONResponse:
        result = diff_json(ctx.session, request.path_params["delta_id"])
        if result is None:
            return _error("Not found.", 404)
        return JSONResponse(result)

    async def generate_migration(request: Request) -> JSONResponse:
        body = await _body(request)
        risk_value = body.get("max_risk") if body is not None else None
        if not isinstance(risk_value, str):
            return _error("Invalid request.")
        try:
            max_risk = RiskLevel(risk_value)
        except ValueError:
            return _error(workflow.MSG_GENERATE_FAILED)
        if max_risk is RiskLevel.BLOCKED:
            return _error(workflow.MSG_GENERATE_FAILED)
        comparison = ctx.session.comparison
        profile = ctx.session.selected_profile
        if comparison is None:
            return _error("Compare schemas before generating a migration.")
        try:
            with ctx.session.exclusive("migration"):
                plan, rendered = await workflow.generate(
                    comparison,
                    profile,
                    max_risk,
                )
                if (
                    ctx.session.comparison is not comparison
                    or ctx.session.selected_profile is not profile
                ):
                    return _error("Session changed while operation was running.", 409)
                ctx.session.migration_plan = plan
                ctx.session.rendered_bundle = rendered
                ctx.session.written_bundle_path = None
                ctx.session.clear_apply()
            return JSONResponse(migration_json(ctx.session))
        except Busy:
            return _busy()
        except workflow.WorkflowError as error:
            return _error(str(error))

    async def write_migration(request: Request) -> JSONResponse:
        body = await _body(request)
        output_dir = body.get("output_dir") if body is not None else None
        if not isinstance(output_dir, str):
            return _error("Invalid request.")
        plan = ctx.session.migration_plan
        profile = ctx.session.selected_profile
        if plan is None or not output_dir:
            return _error(workflow.MSG_SAVE_FAILED)
        try:
            with ctx.session.exclusive("migration"):
                path = await workflow.write_bundle(
                    ctx.deps,
                    plan,
                    await _expanded_path(output_dir),
                )
                if (
                    ctx.session.migration_plan is not plan
                    or ctx.session.selected_profile is not profile
                ):
                    return _error("Session changed while operation was running.", 409)
                ctx.session.written_bundle_path = path
                ctx.session.clear_apply()
        except Busy:
            return _busy()
        except workflow.WorkflowError as error:
            return _error(str(error))
        return JSONResponse(migration_json(ctx.session))

    async def load_bundle(request: Request) -> JSONResponse:
        body = await _body(request)
        if body is None:
            return _error("Invalid request.")
        requested_path = body.get("path")
        if requested_path is not None and not isinstance(requested_path, str):
            return _error("Invalid request.")
        profile = ctx.session.selected_profile
        comparison = ctx.session.comparison
        migration_plan = ctx.session.migration_plan
        written_path = ctx.session.written_bundle_path
        path = await _expanded_path(requested_path) if requested_path else written_path
        if path is None:
            return _error("Save a bundle in Migration before applying.")
        try:
            with ctx.session.exclusive("bundle"):
                bundle = await workflow.load_bundle_from(ctx.deps, path)
                if (
                    ctx.session.selected_profile is not profile
                    or ctx.session.comparison is not comparison
                    or ctx.session.migration_plan is not migration_plan
                    or ctx.session.written_bundle_path != written_path
                ):
                    return _error("Session changed while operation was running.", 409)
                ctx.session.validated_bundle = bundle
                ctx.session.validated_bundle_path = path
            return JSONResponse(bundle_json(bundle, path))
        except Busy:
            return _busy()
        except workflow.WorkflowError as error:
            return _error(str(error))

    async def get_history(_request: Request) -> JSONResponse:
        profile = ctx.session.selected_profile
        if profile is None:
            return _error(workflow.MSG_NO_PROFILE)
        try:
            runs = await workflow.read_history(ctx.deps, profile, ctx.session.history_lock)
        except workflow.WorkflowError as error:
            return _error(str(error))
        if ctx.session.selected_profile is not profile:
            return _error("Session changed while operation was running.", 409)
        return JSONResponse(
            {
                "runs": history_json(runs),
                "status": workflow.MSG_HISTORY_EMPTY if not runs else "",
            }
        )

    async def get_settings(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "config_path": str(_config_path(ctx)),
                "theme_default": "mocha",
                "lock_timeout_ms_default": 5000,
                "statement_timeout_ms_default": 0,
                "capabilities": CAPABILITIES,
            }
        )

    async def get_capabilities(_request: Request) -> JSONResponse:
        return JSONResponse(CAPABILITIES)

    return [
        Route("/profiles", get_profiles, methods=["GET"]),
        Route("/profiles/{name}/select", select_profile, methods=["POST"], name="profile-select"),
        Route("/profiles/{name}/test", test_profile, methods=["POST"]),
        Route("/compare", compare, methods=["POST"]),
        Route("/comparison", get_comparison, methods=["GET"]),
        Route("/diff/{delta_id}", get_diff, methods=["GET"]),
        Route("/migration", generate_migration, methods=["POST"]),
        Route("/migration/write", write_migration, methods=["POST"]),
        Route("/apply/bundle", load_bundle, methods=["POST"]),
        Route("/history", get_history, methods=["GET"]),
        Route("/settings", get_settings, methods=["GET"]),
        Route("/capabilities", get_capabilities, methods=["GET"]),
    ]


def build_app(deps: TuiDependencies, config: ServerConfig) -> Starlette:
    """Build the secured web app with a fresh in-memory session."""
    return create_app(config, api_routes=routes(WebContext(deps, WebSession())))

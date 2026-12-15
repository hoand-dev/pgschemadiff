"""JSON API for the local web UI."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from pydantic import ValidationError
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from application.sql_emit.risk import RiskLevel
from domain.models.profile import Profile
from presentation import workflow
from presentation.composition import check_connectivity
from presentation.web.runs import TERMINAL, ApplyRun, RunRegistry, sse_format
from presentation.web.serialize import (
    CAPABILITIES,
    bundle_json,
    comparison_json,
    diff_json,
    event_json,
    history_json,
    migration_json,
    profiles_json,
    result_json,
)
from presentation.web.server import create_app
from presentation.web.session import Busy, WebSession

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from starlette.applications import Starlette
    from starlette.requests import Request

    from application.migration.bundle import ValidatedBundle
    from presentation.composition import TuiDependencies
    from presentation.web.server import ServerConfig


@dataclass
class WebContext:
    deps: TuiDependencies
    session: WebSession
    runs: RunRegistry | None = None
    profiles_loaded: bool = False


@dataclass(frozen=True)
class ApplyRequest:
    dry_run: bool
    approve_destructive: bool
    lock_timeout_ms: int
    statement_timeout_ms: int


def _apply_request(body: dict[str, object] | None) -> ApplyRequest | None:
    if body is None:
        return None
    dry_run = body.get("dry_run")
    approve = body.get("approve_destructive")
    lock = body.get("lock_timeout_ms")
    statement = body.get("statement_timeout_ms")
    if (
        not isinstance(dry_run, bool)
        or not isinstance(approve, bool)
        or type(lock) is not int
        or type(statement) is not int
        or not 0 <= lock <= 86_400_000
        or not 0 <= statement <= 86_400_000
    ):
        return None
    return ApplyRequest(dry_run, approve, lock, statement)


async def _apply_body(
    run: ApplyRun, ctx: WebContext, profile: Profile, bundle: ValidatedBundle, req: ApplyRequest
) -> None:
    try:
        guard = await workflow.verify_target_state(ctx.deps, profile, bundle, dry_run=req.dry_run)
        run.push(
            {"type": "status", "message": workflow.source_check_status(guard, dry_run=req.dry_run)}
        )
        if req.dry_run:
            run.push(
                {
                    "type": TERMINAL,
                    "status": "dry-run-passed",
                    "message": workflow.MSG_DRY_RUN_PASSED,
                    "result": None,
                }
            )
            return
        result = await workflow.run_apply(
            ctx.deps,
            profile,
            bundle,
            lock_timeout_ms=req.lock_timeout_ms,
            statement_timeout_ms=req.statement_timeout_ms,
            approve_destructive=req.approve_destructive,
            on_event=lambda event: run.push(event_json(event)),
            history_lock=ctx.session.history_lock,
        )
        run.push(
            {
                "type": TERMINAL,
                "status": result.status,
                "message": workflow.MSG_APPLY_FINISHED,
                "result": result_json(result),
            }
        )
    except asyncio.CancelledError:
        message = workflow.MSG_DRY_RUN_CANCELLED if req.dry_run else workflow.MSG_APPLY_CANCELLED
        run.push({"type": TERMINAL, "status": "cancelled", "message": message, "result": None})
        raise
    except workflow.ApplyFailed as error:
        run.push(
            {
                "type": TERMINAL,
                "status": "failed",
                "message": str(error),
                "result": result_json(error.result),
            }
        )
    except workflow.WorkflowError as error:
        run.push({"type": TERMINAL, "status": "error", "message": str(error), "result": None})
    except Exception:
        run.push(
            {
                "type": TERMINAL,
                "status": "error",
                "message": workflow.MSG_APPLY_FAILED,
                "result": None,
            }
        )
    finally:
        ctx.session.active.discard("apply")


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


async def _reload_profiles(ctx: WebContext) -> None:
    # Mutations save the whole list, so start from the file as it is now:
    # edits made outside the web UI after the first load would be lost.
    ctx.session.profiles = tuple(await workflow.load_profiles(ctx.deps))
    ctx.profiles_loaded = True


def _is_selected(ctx: WebContext, profile: Profile) -> bool:
    selected = ctx.session.selected_profile
    return selected is not None and selected.name == profile.name


def _profiles_named(ctx: WebContext, name: str) -> tuple[Profile, ...]:
    return tuple(profile for profile in ctx.session.profiles if profile.name == name)


def _config_path(ctx: WebContext) -> Path:
    return ctx.deps.profile_loader.config_path


def _expanduser(value: str) -> Path:
    return Path(value).expanduser()


async def _expanded_path(value: str) -> Path:
    return await asyncio.to_thread(_expanduser, value)


def _merge_profile_body(body: dict[str, object], existing: Profile | None) -> dict[str, object]:
    if existing is None:
        return dict(body)
    profile_body: dict[str, object] = existing.model_dump()
    for side in ("source", "target"):
        if side in body:
            current, submitted = profile_body[side], body[side]
            profile_body[side] = (
                {**current, **submitted}
                if isinstance(current, dict) and isinstance(submitted, dict)
                else submitted
            )
    return {
        **profile_body,
        **{key: value for key, value in body.items() if key not in {"source", "target"}},
    }


def _profile_input(
    body: dict[str, object] | None, existing: Profile | None = None
) -> tuple[Profile | None, list[dict[str, str]]]:
    if body is None:
        return None, [{"loc": "body", "msg": "Invalid request."}]
    profile_body = _merge_profile_body(body, existing)
    name_value = profile_body.get("name")
    name = name_value.strip() if isinstance(name_value, str) else ""
    errors: list[dict[str, str]] = []
    if not name:
        errors.append({"loc": "name", "msg": "Field required."})
    mode = profile_body.get("mode", "schema-only")
    if mode != "schema-only":
        errors.append({"loc": "mode", "msg": "Input should be 'schema-only'."})
    for side in ("source", "target"):
        conn = profile_body.get(side)
        if not isinstance(conn, dict):
            errors.append({"loc": side, "msg": "Field required."})
            continue
        port = conn.get("port", 5432)
        if type(port) is not int or not 1 <= port <= 65535:
            errors.append(
                {"loc": f"{side}.port", "msg": "Port must be an integer from 1 to 65535."}
            )
        if "password" in conn and not isinstance(conn["password"], str):
            errors.append({"loc": f"{side}.password", "msg": "Password must be a string."})
    if errors:
        return None, errors
    profile_body["name"] = name
    for side in ("source", "target"):
        conn = dict(cast("dict[str, object]", profile_body[side]))
        password = conn.get("password", "")
        clear_password = conn.get("clear_password") is True
        if clear_password:
            password = ""
        elif existing is not None and password == "":
            password = getattr(existing, side).password
        conn.pop("clear_password", None)
        conn["password"] = password
        profile_body[side] = conn
    try:
        return Profile.model_validate(profile_body), []
    except ValidationError as error:
        return None, [
            {"loc": ".".join(str(part) for part in item["loc"]), "msg": str(item["msg"])}
            for item in error.errors()
        ]


def _field_error_map(errors: list[dict[str, str]]) -> dict[str, str]:
    return {error["loc"]: error["msg"] for error in errors}


def routes(ctx: WebContext) -> list[Route]:  # noqa: PLR0915 - endpoint closures share one context
    if ctx.runs is None:
        ctx.runs = RunRegistry()
    registry = ctx.runs

    async def apply(request: Request) -> JSONResponse:
        req = _apply_request(await _body(request))
        if req is None:
            return _error("Invalid request.")
        if ctx.session.active:
            return _busy()
        profile = ctx.session.selected_profile
        if profile is None:
            return _error(workflow.MSG_NO_PROFILE)
        bundle = ctx.session.validated_bundle
        if bundle is None or (
            ctx.session.written_bundle_path is not None
            and ctx.session.validated_bundle_path != ctx.session.written_bundle_path
        ):
            return _error(workflow.MSG_BUNDLE_FAILED)
        if workflow.has_blocked_unit(bundle):
            return _error(workflow.MSG_BLOCKED_UNIT)
        if (
            not req.dry_run
            and not req.approve_destructive
            and workflow.has_destructive_unit(bundle)
        ):
            return _error("Bundle has DESTRUCTIVE units; approve_destructive is required.")
        ctx.session.active.add("apply")
        run = registry.start(
            lambda run: _apply_body(run, ctx, profile, bundle, req), dry_run=req.dry_run
        )
        return JSONResponse({"run_id": run.id})

    async def get_run(request: Request) -> JSONResponse:
        run = registry.get(request.path_params["run_id"])
        if run is None:
            return _error("Not found.", 404)
        return JSONResponse(
            {
                "run_id": run.id,
                "dry_run": run.dry_run,
                "finished": run.finished,
                "events": len(run.events),
                "last": run.events[-1] if run.events else None,
            }
        )

    async def run_events(request: Request) -> JSONResponse | StreamingResponse:
        run = registry.get(request.path_params["run_id"])
        if run is None:
            return _error("Not found.", 404)
        try:
            after = int(request.headers.get("Last-Event-ID", "0"))
        except ValueError:
            return _error("Invalid Last-Event-ID.")
        if after < 0:
            return _error("Invalid Last-Event-ID.")

        async def stream() -> AsyncIterator[str]:
            async for index, payload in run.stream(after):
                yield sse_format(index, payload)

        return StreamingResponse(stream(), media_type="text/event-stream")

    async def cancel_run(request: Request) -> JSONResponse:
        run = registry.get(request.path_params["run_id"])
        if run is None:
            return _error("Not found.", 404)
        if not await registry.cancel(run.id):
            return _error("Run has finished.", 409)
        return JSONResponse({"cancelled": True})

    async def get_profiles(_request: Request) -> JSONResponse:
        try:
            await _load_profiles(ctx)
        except workflow.WorkflowError as error:
            return _error(str(error))
        return JSONResponse(profiles_json(ctx.session, _config_path(ctx)))

    async def create_profile(request: Request) -> JSONResponse:
        try:
            with ctx.session.exclusive("profile-mutation"):
                await _reload_profiles(ctx)
                profile, errors = _profile_input(await _body(request))
                if errors:
                    return JSONResponse(
                        {"error": "Invalid profile.", "field_errors": _field_error_map(errors)},
                        status_code=400,
                    )
                assert profile is not None
                if any(
                    item.name.casefold() == profile.name.casefold() for item in ctx.session.profiles
                ):
                    return _error("Profile name already exists.", 409)
                next_profiles = [*ctx.session.profiles, profile]
                try:
                    await asyncio.to_thread(ctx.deps.profile_loader.save, next_profiles)
                except Exception:
                    return _error("Could not save profiles.", 500)
                ctx.session.profiles = tuple(next_profiles)
                return JSONResponse(profiles_json(ctx.session, _config_path(ctx)))
        except Busy:
            return _busy()
        except workflow.WorkflowError as error:
            return _error(str(error))

    async def update_profile(request: Request) -> JSONResponse:
        try:
            with ctx.session.exclusive("profile-mutation"):
                await _reload_profiles(ctx)
                old_name = request.path_params["name"]
                matches = [
                    i for i, item in enumerate(ctx.session.profiles) if item.name == old_name
                ]
                if not matches:
                    return _error("Profile not found.", 404)
                if len(matches) > 1:
                    return _error("Profile name is ambiguous.", 409)
                index = matches[0]
                current = ctx.session.profiles[index]
                profile, errors = _profile_input(await _body(request), current)
                if errors:
                    return JSONResponse(
                        {"error": "Invalid profile.", "field_errors": _field_error_map(errors)},
                        status_code=400,
                    )
                assert profile is not None
                if any(
                    i != index and item.name.casefold() == profile.name.casefold()
                    for i, item in enumerate(ctx.session.profiles)
                ):
                    return _error("Profile name already exists.", 409)
                next_profiles = list(ctx.session.profiles)
                next_profiles[index] = profile
                try:
                    await asyncio.to_thread(ctx.deps.profile_loader.save, next_profiles)
                except Exception:
                    return _error("Could not save profiles.", 500)
                ctx.session.profiles = tuple(next_profiles)
                if _is_selected(ctx, current):
                    ctx.session.selected_profile = profile
                    ctx.session.comparison = None
                    ctx.session.clear_migration()
                return JSONResponse(profiles_json(ctx.session, _config_path(ctx)))
        except Busy:
            return _busy()
        except workflow.WorkflowError as error:
            return _error(str(error))

    async def delete_profile(request: Request) -> JSONResponse:
        try:
            with ctx.session.exclusive("profile-mutation"):
                await _reload_profiles(ctx)
                name = request.path_params["name"]
                matches = [item for item in ctx.session.profiles if item.name == name]
                if not matches:
                    return _error("Profile not found.", 404)
                if len(matches) > 1:
                    return _error("Profile name is ambiguous.", 409)
                profile = matches[0]
                next_profiles = [item for item in ctx.session.profiles if item is not profile]
                try:
                    await asyncio.to_thread(ctx.deps.profile_loader.save, next_profiles)
                except Exception:
                    return _error("Could not save profiles.", 500)
                ctx.session.profiles = tuple(next_profiles)
                if _is_selected(ctx, profile):
                    ctx.session.select_profile(None)
                return JSONResponse(profiles_json(ctx.session, _config_path(ctx)))
        except Busy:
            return _busy()
        except workflow.WorkflowError as error:
            return _error(str(error))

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
            workflow.check_profile_supported(profile, allow_ignore_patterns=True)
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
        Route("/profiles", create_profile, methods=["POST"]),
        Route("/profiles/{name}", update_profile, methods=["PUT"]),
        Route("/profiles/{name}", delete_profile, methods=["DELETE"]),
        Route("/profiles/{name}/select", select_profile, methods=["POST"], name="profile-select"),
        Route("/profiles/{name}/test", test_profile, methods=["POST"]),
        Route("/compare", compare, methods=["POST"]),
        Route("/comparison", get_comparison, methods=["GET"]),
        Route("/diff/{delta_id}", get_diff, methods=["GET"]),
        Route("/migration", generate_migration, methods=["POST"]),
        Route("/migration/write", write_migration, methods=["POST"]),
        Route("/apply/bundle", load_bundle, methods=["POST"]),
        Route("/apply", apply, methods=["POST"]),
        Route("/apply/{run_id}", get_run, methods=["GET"]),
        Route("/apply/{run_id}/events", run_events, methods=["GET"]),
        Route("/apply/{run_id}/cancel", cancel_run, methods=["POST"]),
        Route("/history", get_history, methods=["GET"]),
        Route("/settings", get_settings, methods=["GET"]),
        Route("/capabilities", get_capabilities, methods=["GET"]),
    ]


def build_app(deps: TuiDependencies, config: ServerConfig) -> Starlette:
    """Build the secured web app with a fresh in-memory session."""
    ctx = WebContext(deps, WebSession())
    app = create_app(config, api_routes=routes(ctx))
    assert ctx.runs is not None
    registry = ctx.runs

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await registry.shutdown()

    app.router.lifespan_context = lifespan
    return app

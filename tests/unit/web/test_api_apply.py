from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
import uvicorn
from httpx import ASGITransport, AsyncClient

from application.migration.apply import (
    ApplyResult,
    RunFinished,
    RunStarted,
    UnitFinished,
    UnitStarted,
)
from application.migration.bundle import BundleUnit, ValidatedBundle
from application.sql_emit.risk import RiskLevel
from domain.models.profile import ConnectionInfo, Profile
from presentation import workflow
from presentation.web import api, launch
from presentation.web.server import ServerConfig, create_app
from presentation.web.session import WebSession

if TYPE_CHECKING:
    import socket
    from collections.abc import AsyncIterator, Callable

    from application.migration.apply import ApplyEvent
    from application.migration.ports import MigrationExecutor
    from presentation.composition import TuiDependencies

ORIGIN = "http://127.0.0.1:8000"
PASSWORD = "fixture-password-must-not-leak"
BODY: dict[str, object] = {
    "dry_run": False,
    "approve_destructive": False,
    "lock_timeout_ms": 5000,
    "statement_timeout_ms": 0,
}


@dataclass
class Harness:
    client: AsyncClient
    ctx: api.WebContext
    entered: asyncio.Event
    release: asyncio.Event
    executor_calls: list[tuple[int, int]]


@pytest.fixture
async def harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Harness]:
    connection = ConnectionInfo(host="localhost", database="db", user="user", password=PASSWORD)
    profile = Profile(name="local", source=connection, target=connection)
    session = WebSession()
    session.select_profile(profile)
    session.validated_bundle = ValidatedBundle(
        1,
        "test",
        "bundle",
        "test",
        "now",
        None,
        None,
        1,
        RiskLevel.SAFE,
        (),
        (BundleUnit(0, True, 1, 1, RiskLevel.SAFE, ("d1",), (), "hash"),),
        "hash",
    )
    entered, release = asyncio.Event(), asyncio.Event()
    release.set()
    calls: list[tuple[int, int]] = []

    @asynccontextmanager
    async def executor_factory(
        _dsn: str, *, lock_timeout_ms: int, statement_timeout_ms: int
    ) -> AsyncIterator[MigrationExecutor]:
        calls.append((lock_timeout_ms, statement_timeout_ms))
        yield cast("MigrationExecutor", object())

    async def fake_apply(
        bundle: ValidatedBundle,
        _executor: MigrationExecutor,
        *,
        approve_destructive: bool,
        on_event: Callable[[ApplyEvent], None],
    ) -> ApplyResult:
        assert bundle is session.validated_bundle
        assert session.history_lock.locked()
        on_event(RunStarted(bundle.id, 1, False, 0))
        entered.set()
        await release.wait()
        on_event(UnitStarted(0, 1, 1, ("d1",), (1, 1), 0))
        on_event(UnitFinished(0, 1, 1, ("d1",), (1, 1), 1))
        on_event(RunFinished(bundle.id, "applied", 1, 1, 1))
        return ApplyResult(bundle.id, "applied", 1, 1, False, 1)

    async def connectivity(_dsn: str) -> None:
        pass

    monkeypatch.setattr(workflow, "apply_migration", fake_apply)
    monkeypatch.setattr(workflow, "check_connectivity", connectivity)
    deps = cast("TuiDependencies", SimpleNamespace(executor_factory=executor_factory))
    ctx = api.WebContext(deps, session)
    app = create_app(ServerConfig("token", 8000, tmp_path), api_routes=api.routes(ctx))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"origin": ORIGIN}
    ) as client:
        await client.get("/?token=token", follow_redirects=False)
        yield Harness(client, ctx, entered, release, calls)
    if ctx.runs is not None:
        await ctx.runs.shutdown()


async def _start(harness: Harness, **changes: object) -> str:
    response = await harness.client.post("/api/apply", json={**BODY, **changes})
    assert response.status_code == 200, response.text
    return str(response.json()["run_id"])


async def _events(harness: Harness, run_id: str, after: str = "0") -> list[dict[str, object]]:
    response = await harness.client.get(
        f"/api/apply/{run_id}/events", headers={"Last-Event-ID": after}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert PASSWORD not in response.text
    profile = harness.ctx.session.selected_profile
    assert profile is not None
    assert profile.target.dsn() not in response.text
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


async def test_apply_order_replay_status_and_timeouts(harness: Harness) -> None:
    run_id = await _start(harness, lock_timeout_ms=0, statement_timeout_ms=86_400_000)
    events = await _events(harness, run_id)
    assert [event["type"] for event in events] == [
        "status",
        "RunStarted",
        "UnitStarted",
        "UnitFinished",
        "RunFinished",
        "done",
    ]
    assert events[-1]["status"] == "applied"
    assert await _events(harness, run_id, "2") == events[2:]
    assert await _events(harness, run_id, "100") == []
    status = (await harness.client.get(f"/api/apply/{run_id}")).json()
    assert status == {
        "run_id": run_id,
        "dry_run": False,
        "finished": True,
        "events": 6,
        "last": events[-1],
    }
    assert harness.executor_calls == [(0, 86_400_000)]
    assert not harness.ctx.session.active
    assert (await harness.client.post(f"/api/apply/{run_id}/cancel", json={})).status_code == 409


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("dry_run", 1),
        ("approve_destructive", "false"),
        ("lock_timeout_ms", True),
        ("statement_timeout_ms", False),
        ("lock_timeout_ms", -1),
        ("statement_timeout_ms", 86_400_001),
        ("lock_timeout_ms", 1.5),
        ("statement_timeout_ms", "0"),
        ("dry_run", None),
    ],
)
async def test_invalid_fields(harness: Harness, field: str, value: object) -> None:
    response = await harness.client.post("/api/apply", json={**BODY, field: value})
    assert response.status_code == 400
    assert not harness.ctx.session.active


@pytest.mark.parametrize("body", [[], {}, {"dry_run": False}])
async def test_invalid_body(harness: Harness, body: object) -> None:
    assert (await harness.client.post("/api/apply", json=body)).status_code == 400


@pytest.mark.parametrize("risk", [RiskLevel.BLOCKED, RiskLevel.DESTRUCTIVE])
async def test_risk_gate(harness: Harness, risk: RiskLevel) -> None:
    bundle = harness.ctx.session.validated_bundle
    assert bundle is not None
    harness.ctx.session.validated_bundle = replace(
        bundle, units=(replace(bundle.units[0], max_risk=risk),), overall_max_risk=risk
    )
    response = await harness.client.post("/api/apply", json=BODY)
    assert response.status_code == 400
    assert response.json()["error"] == (
        workflow.MSG_BLOCKED_UNIT
        if risk is RiskLevel.BLOCKED
        else "Bundle has DESTRUCTIVE units; approve_destructive is required."
    )
    if risk is RiskLevel.DESTRUCTIVE:
        run_id = await _start(harness, approve_destructive=True)
        assert (await _events(harness, run_id))[-1]["status"] == "applied"


async def test_dry_run_skips_executor_even_for_destructive(harness: Harness) -> None:
    bundle = harness.ctx.session.validated_bundle
    assert bundle is not None
    harness.ctx.session.validated_bundle = replace(
        bundle, units=(replace(bundle.units[0], max_risk=RiskLevel.DESTRUCTIVE),)
    )
    run_id = await _start(harness, dry_run=True)
    events = await _events(harness, run_id)
    assert events[-1] == {
        "type": "done",
        "status": "dry-run-passed",
        "message": workflow.MSG_DRY_RUN_PASSED,
        "result": None,
    }
    assert not harness.executor_calls


@pytest.mark.parametrize("missing", ["bundle", "profile", "stale"])
async def test_missing_or_stale_inputs(harness: Harness, missing: str) -> None:
    if missing == "bundle":
        harness.ctx.session.validated_bundle = None
    elif missing == "profile":
        harness.ctx.session.selected_profile = None
    else:
        harness.ctx.session.written_bundle_path = Path("new")
        harness.ctx.session.validated_bundle_path = Path("old")
    response = await harness.client.post("/api/apply", json=BODY)
    assert response.status_code == 400
    assert response.json()["error"] == (
        workflow.MSG_NO_PROFILE if missing == "profile" else workflow.MSG_BUNDLE_FAILED
    )


async def test_busy_and_cancel(harness: Harness) -> None:
    harness.release.clear()
    run_id = await _start(harness)
    await asyncio.wait_for(harness.entered.wait(), 1)
    assert (await harness.client.post("/api/apply", json=BODY)).status_code == 409
    response = await harness.client.post(f"/api/apply/{run_id}/cancel", json={})
    assert response.json() == {"cancelled": True}
    assert (await _events(harness, run_id))[-1] == {
        "type": "done",
        "status": "cancelled",
        "message": workflow.MSG_APPLY_CANCELLED,
        "result": None,
    }
    assert not harness.ctx.session.active
    assert not harness.ctx.session.history_lock.locked()


async def test_other_operation_busy(harness: Harness) -> None:
    harness.ctx.session.active.add("compare")
    assert (await harness.client.post("/api/apply", json=BODY)).status_code == 409


async def test_unknown_run_and_invalid_cursor(harness: Harness) -> None:
    assert (await harness.client.get("/api/apply/missing")).status_code == 404
    assert (await harness.client.get("/api/apply/missing/events")).status_code == 404
    assert (await harness.client.post("/api/apply/missing/cancel", json={})).status_code == 404
    run_id = await _start(harness)
    for cursor in ("invalid", "-1"):
        response = await harness.client.get(
            f"/api/apply/{run_id}/events", headers={"Last-Event-ID": cursor}
        )
        assert response.status_code == 400


@pytest.mark.parametrize("kind", ["unexpected", "workflow", "apply"])
async def test_failures_end_stream_safely(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    async def fail(*args: object, **kwargs: object) -> None:
        if kind == "workflow":
            raise workflow.WorkflowError(workflow.MSG_SOURCE_VERIFY_FAILED)
        if kind == "apply":
            raise workflow.ApplyFailed(workflow.MSG_APPLY_FAILED)
        raise RuntimeError(PASSWORD)

    monkeypatch.setattr(workflow, "verify_target_state", fail)
    run_id = await _start(harness)
    events = await _events(harness, run_id)
    assert events[-1]["type"] == "done"
    assert events[-1]["status"] == ("failed" if kind == "apply" else "error")
    assert not harness.ctx.session.active


async def test_build_app_shutdown_cancels_runs(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(api, "WebContext", lambda *_args: harness.ctx)
    app = api.build_app(harness.ctx.deps, ServerConfig("token", 8000, tmp_path))
    async with app.router.lifespan_context(app):
        harness.release.clear()
        run_id = await _start(harness)
        await asyncio.wait_for(harness.entered.wait(), 1)
    assert (await _events(harness, run_id))[-1]["status"] == "cancelled"


async def test_uvicorn_shutdown_with_idle_sse_cancels_apply(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[tuple[uvicorn.Server, socket.socket]] = []

    def capture_server(server: uvicorn.Server, sockets: list[socket.socket]) -> None:
        # Keep launch's actual config and listening socket, but serve on this test's loop.
        captured.append((server, sockets[0].dup()))

    monkeypatch.setattr(uvicorn.Server, "run", capture_server)
    monkeypatch.setattr(launch, "create_tui_dependencies", lambda _path: harness.ctx.deps)
    monkeypatch.setattr(api, "WebContext", lambda *_args: harness.ctx)
    monkeypatch.setattr("presentation.web.launch.secrets.token_urlsafe", lambda _size: "token")
    launch.run(config_path=None, port=0, open_browser=False)
    server, sock = captured[0]
    server.config.http = "h11"  # Exercise the incomplete-response shutdown path explicitly.
    origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
    harness.release.clear()
    serving = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(5):
            while not server.started:
                await asyncio.sleep(0.01)
        async with AsyncClient(base_url=origin, headers={"origin": origin}) as client:
            await client.get("/?token=token", follow_redirects=False)
            response = await client.post("/api/apply", json=BODY)
            assert response.status_code == 200
            run_id = response.json()["run_id"]
            async with client.stream("GET", f"/api/apply/{run_id}/events") as response:
                assert response.status_code == 200
                lines = response.aiter_lines()
                async with asyncio.timeout(5):
                    async for line in lines:
                        if '"type":"RunStarted"' in line:
                            break
                assert harness.ctx.runs is not None
                run = harness.ctx.runs.get(run_id)
                assert run is not None
                assert run.events[-1]["type"] == "RunStarted"
                assert run._waiters  # SSE is idle, awaiting another apply event.
                server.should_exit = True  # Same graceful-shutdown path as first Ctrl+C.
                await asyncio.wait_for(asyncio.shield(serving), timeout=4)
                assert run.finished
                assert run.events[-1]["status"] == "cancelled"
                assert run.events[-1]["message"] == workflow.MSG_APPLY_CANCELLED
                assert run.task is not None
                assert run.task.done()
                assert not harness.ctx.session.active
                assert not harness.ctx.session.history_lock.locked()
                assert server.config.timeout_graceful_shutdown == 1
    finally:
        # Also release the unpatched server after the expected RED timeout.
        harness.release.set()
        server.should_exit = True
        await asyncio.wait_for(serving, timeout=5)
        sock.close()

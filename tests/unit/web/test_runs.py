from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from presentation.web.runs import ApplyRun, RunRegistry, sse_format

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


async def _collect(stream: AsyncIterator[tuple[int, dict[str, object]]]) -> list[int]:
    return [index async for index, _payload in stream]


async def test_replay_and_sse_ids() -> None:
    run = ApplyRun(id="test", dry_run=False)
    for kind in ("status", "start", "finish", "done"):
        run.push({"type": kind})
    assert await _collect(run.stream(after=2)) == [2, 3]
    assert sse_format(2, {"type": "finish"}) == 'id: 3\ndata: {"type":"finish"}\n\n'


async def test_live_stream_receives_terminal_and_ends() -> None:
    run = ApplyRun(id="test", dry_run=True)
    reader = asyncio.create_task(_collect(run.stream(after=0)))
    await asyncio.sleep(0)
    run.push({"type": "status"})
    run.push({"type": "done"})
    assert await asyncio.wait_for(reader, 1) == [0, 1]


async def test_disconnected_stream_removes_waiter() -> None:
    run = ApplyRun(id="test", dry_run=False)
    reader = asyncio.create_task(_collect(run.stream(after=0)))
    await asyncio.sleep(0)
    reader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reader
    assert not run._waiters


async def _running(run: ApplyRun) -> None:
    try:
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        run.push({"type": "done", "status": "cancelled"})
        raise


async def test_cancel_immediately_starts_body_and_preserves_log() -> None:
    registry = RunRegistry()
    run = registry.start(_running, dry_run=False)
    assert len(run.id) == 16
    assert registry.current() is run
    assert await registry.cancel(run.id)
    assert run.finished
    assert run.events[-1]["status"] == "cancelled"
    assert registry.current() is None
    assert registry.get(run.id) is run
    assert not await registry.cancel(run.id)
    assert not await registry.cancel("unknown")


async def test_shutdown_cancels_and_awaits_all_runs() -> None:
    registry = RunRegistry()
    runs = [registry.start(_running, dry_run=value) for value in (True, False)]
    await registry.shutdown()
    assert all(run.finished and run.task is not None and run.task.done() for run in runs)


async def test_registry_keeps_only_recent_finished_runs() -> None:
    registry = RunRegistry()

    async def finish(run: ApplyRun) -> None:
        run.push({"type": "done"})

    runs = []
    for _ in range(RunRegistry.KEEP_FINISHED + 3):
        run = registry.start(finish, dry_run=True)
        assert run.task is not None
        await run.task
        runs.append(run)

    # Pruning runs when a run starts: KEEP_FINISHED finished runs plus the newest stay.
    assert registry.get(runs[0].id) is None
    assert registry.get(runs[1].id) is None
    assert registry.get(runs[2].id) is runs[2]
    assert registry.get(runs[-1].id) is runs[-1]

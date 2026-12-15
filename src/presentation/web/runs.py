"""Process-local apply tasks and replayable server-sent event logs."""

from __future__ import annotations

import asyncio
import json
import secrets
from contextlib import suppress
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

TERMINAL = "done"


@dataclass
class ApplyRun:
    id: str
    dry_run: bool
    events: list[dict[str, object]] = field(default_factory=list)
    finished: bool = False
    task: asyncio.Task[None] | None = None
    _waiters: list[asyncio.Future[None]] = field(default_factory=list)

    def push(self, payload: dict[str, object]) -> None:
        """Append synchronously, preserving callback order."""
        self.events.append(payload)
        if payload["type"] == TERMINAL:
            self.finished = True
        for waiter in self._waiters:
            if not waiter.done():
                waiter.set_result(None)
        self._waiters.clear()

    async def stream(self, after: int) -> AsyncIterator[tuple[int, dict[str, object]]]:
        index = after
        while True:
            while index < len(self.events):
                yield index, self.events[index]
                index += 1
            if self.finished:
                return
            waiter = asyncio.get_running_loop().create_future()
            self._waiters.append(waiter)
            try:
                await waiter
            finally:
                if waiter in self._waiters:
                    self._waiters.remove(waiter)


class RunRegistry:
    """Retain recent completed logs for reconnects; older finished runs are dropped."""

    KEEP_FINISHED = 20

    def __init__(self) -> None:
        self._runs: dict[str, ApplyRun] = {}

    def start(
        self, coro_factory: Callable[[ApplyRun], Awaitable[None]], *, dry_run: bool
    ) -> ApplyRun:
        run = ApplyRun(id=secrets.token_hex(8), dry_run=dry_run)

        async def execute() -> None:
            await coro_factory(run)

        self._runs[run.id] = run
        finished = [run_id for run_id, item in self._runs.items() if item.finished]
        for run_id in finished[: -self.KEEP_FINISHED]:
            del self._runs[run_id]
        run.task = asyncio.create_task(execute())
        return run

    def get(self, run_id: str) -> ApplyRun | None:
        return self._runs.get(run_id)

    def current(self) -> ApplyRun | None:
        return next((run for run in reversed(self._runs.values()) if not run.finished), None)

    async def cancel(self, run_id: str) -> bool:
        run = self.get(run_id)
        if run is None or run.finished or run.task is None:
            return False
        # Let a newly created body enter its cancellation handler before cancelling it.
        await asyncio.sleep(0)
        if run.finished or run.task.done():
            return False
        if not run.task.cancelling():
            run.task.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.shield(run.task)
        return True

    async def shutdown(self) -> None:
        await asyncio.gather(*(self.cancel(run.id) for run in self._runs.values()))


def sse_format(index: int, payload: dict[str, object]) -> str:
    return f"id: {index + 1}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"

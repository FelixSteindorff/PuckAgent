"""What the scheduler starts and does not wait for.

The scheduler looks every half minute at what is due. Whatever can take longer than a moment, a
calendar on the internet or a model writing the Feed, runs here as a task of its own: at most
once under each name, and what goes wrong in it stays in it. A name that is still at work when
its turn comes again is left alone, so nothing piles up.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from typing import Any

from nanomuse.llm.budget import replied
from nanomuse.logger import logger

Work = Callable[[], Coroutine[Any, Any, Any]]


class SideWork:
    def __init__(self) -> None:
        self._tasks: dict[str, tuple[asyncio.Task[None], float]] = {}

    def start(self, name: str, work: Work, limit: float | None = None) -> bool:
        """Begin ``work`` unless the one before it under this name is still going on. With
        ``limit`` it is given up after so many seconds."""
        if self.busy(name):
            return False
        task = asyncio.create_task(self._run(name, work, limit), name=f"side-{name}")
        self._tasks[name] = (task, time.monotonic())
        return True

    def busy(self, name: str) -> bool:
        entry = self._tasks.get(name)
        return entry is not None and not entry[0].done()

    def busy_for(self, name: str) -> float:
        """Seconds the work under this name has taken so far; 0 when there is none."""
        return time.monotonic() - self._tasks[name][1] if self.busy(name) else 0.0

    async def _run(self, name: str, work: Work, limit: float | None) -> None:
        try:
            async with asyncio.timeout(limit):
                await work()
        except TimeoutError:
            logger.warning("{} took too long and was given up", name)
        except Exception as exc:  # noqa: BLE001 - nothing else waits for it or fails with it
            logger.warning("{} failed: {}: {}", name, type(exc).__name__, exc)

    def stop(self) -> list[asyncio.Task[None]]:
        """Cancel everything; the tasks to wait for."""
        tasks = [task for task, _ in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        self._tasks.clear()
        return tasks


async def while_it_moves(work: Coroutine[Any, Any, Any], still: float) -> None:
    """Wait for work with a model for as long as the model answers. A slow model at home may
    take its time over many requests; TimeoutError only after ``still`` seconds without a
    single reply."""
    last = time.monotonic()

    def beat() -> None:
        nonlocal last
        last = time.monotonic()

    token = replied.set(beat)
    try:
        task = asyncio.ensure_future(work)
    finally:
        replied.reset(token)
    try:
        while not task.done():
            left = last + still - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"no reply from the model for {still / 60:.0f} minutes")
            await asyncio.wait({task}, timeout=left)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    task.result()


__all__ = ["SideWork", "while_it_moves"]

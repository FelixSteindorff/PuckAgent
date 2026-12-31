"""Notifications for a program that keeps a line open: the desktop window.

Web Push needs a push service behind the browser, and an Electron window has none. So the
window opens a second socket, ``/ws/notices``, and gets the same notifications there that a
subscribed browser gets (:mod:`nanomuse.server.push`), plus the number of things that wait for
the person. It gets nothing else: no chats, no events.

Frames to the client: ``{"kind": "ready", "waiting": 2}`` once, ``{"kind": "waiting",
"waiting": 3}`` when the number changes, and ``{"kind": "notice", "title", "body", "tag",
"url", "badge", "about", "ts"}``, and ``{"kind": "settled", "tag"}`` when the question behind a
notice was answered or has run out, so the window takes it away. ``about`` is what push calls ``kind``: ``approval``,
``question``, ``background`` or ``answer``. The client sends nothing after its token.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nanomuse.server.events import EventBus

Send = Callable[[dict[str, Any]], Awaitable[None]]


class Notices:
    """The windows that listen right now."""

    def __init__(self) -> None:
        self._listeners: set[asyncio.Queue[dict[str, Any]]] = set()

    @property
    def listening(self) -> bool:
        return bool(self._listeners)

    def tell(self, payload: dict[str, Any]) -> None:
        self._hand({**payload, "kind": "notice", "about": payload.get("kind", "")})

    def settle(self, tag: str) -> None:
        self._hand({"kind": "settled", "tag": tag})

    def _hand(self, frame: dict[str, Any]) -> None:
        for queue in self._listeners:
            # a window that does not read loses the notification, never the others theirs
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(frame)

    async def serve(self, send: Send, bus: EventBus, waiting: Callable[[], int]) -> None:
        """Hand everything on until the socket goes (the caller cancels)."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=50)
        self._listeners.add(queue)
        try:
            await send({"kind": "ready", "waiting": waiting()})
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._count(send, bus))
                while True:
                    await send(await queue.get())
        finally:
            self._listeners.discard(queue)

    @staticmethod
    async def _count(send: Send, bus: EventBus) -> None:
        queue = bus.subscribe()
        try:
            while True:
                if not bus.subscribed(queue):  # it fell behind and was dropped
                    queue = bus.subscribe()
                message = await queue.get()
                if message.get("kind") == "rooms":
                    await send({"kind": "waiting", "waiting": int(message.get("waiting") or 0)})
        finally:
            bus.unsubscribe(queue)


__all__ = ["Notices"]

"""Asking the person: in the app on this computer and on the phones of the account. The first
answer counts, no answer is a no, and one question stands at a time."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from nanomuse.logger import logger

#: how long a question about a step stands, waiting for its turn included
STEP_S = 180
#: how long the one about a higher level stands
LEVEL_S = 600
#: more than this many waiting is not something a person can answer
WAITING_MAX = 5
#: how long an answer counts for its task
HOLDS_S = 3600
#: how long a command confirmed with the PIN may take to arrive
AGREED_S = 60
#: how long silence does
SILENCE_S = 600
#: what the relay lets a pushed card carry, with room for its frame
_CARD_BYTES = 14_000

Tell = Callable[[dict[str, Any]], None]
Push = Callable[[dict[str, Any]], Awaitable[bool]]


@dataclass
class _Open:
    id: str
    answer: asyncio.Future[tuple[bool, str]]
    pushed: bool = False


@dataclass
class Questions:
    #: to the app beside us
    tell: Tell
    #: to the phones, through the hub
    push: Push
    lang: str = "en"
    clock: Callable[[], float] = time.monotonic
    _open: _Open | None = None
    _waiting: int = 0
    _turn: asyncio.Lock = field(default_factory=asyncio.Lock)
    _held: dict[tuple[str, str], tuple[bool, float]] = field(default_factory=dict)
    _agreed: dict[tuple[str, str], float] = field(default_factory=dict)
    _asking: dict[tuple[str, str], asyncio.Lock] = field(default_factory=dict)

    # ------------------------------------------------------------------ what still counts
    def held(self, about: tuple[str, str] | None) -> bool | None:
        if about is None:
            return None
        said = self._held.get(about)
        if said is None:
            return None
        if said[1] <= self.clock():
            del self._held[about]
            return None
        return said[0]

    def agree(self, command: str, folder: str, yes: bool) -> None:
        """The person confirmed this very command with their PIN, in a window of the app beside
        us. It counts once and not for long; ``yes`` false takes it back."""
        if yes:
            self._agreed[command, folder] = self.clock() + AGREED_S
        else:
            self._agreed.pop((command, folder), None)

    def agreed_before(self, command: str, folder: str) -> bool:
        return self._agreed.pop((command, folder), 0.0) > self.clock()

    def forget(self) -> None:
        """No earlier answer counts any more: the level changed."""
        self._held.clear()
        self._agreed.clear()

    # ------------------------------------------------------------------ asking
    async def ask(
        self,
        words: Callable[[str], dict[str, str]],
        *,
        about: tuple[str, str] | None = None,
        seconds: float = STEP_S,
        app: str = "Puck",
    ) -> tuple[bool, str]:
        """Yes or no, and by whom: ``computer``, ``phone``, ``before``, ``nobody``, ``busy``."""
        if about is not None:
            # the steps of one task that ask the same thing wait for the one answer
            async with self._asking.setdefault(about, asyncio.Lock()):
                before = self.held(about)
                if before is not None:
                    return before, "before"
                allowed, who = await self._ask(words, seconds, app)
                if who != "busy":
                    lasts = SILENCE_S if who == "nobody" else HOLDS_S
                    now = self.clock()
                    self._held = {k: v for k, v in self._held.items() if v[1] > now}
                    self._held[about] = (allowed, now + lasts)
                    self._asking = {k: v for k, v in self._asking.items() if v.locked()}
                return allowed, who
        return await self._ask(words, seconds, app)

    async def _ask(
        self, words: Callable[[str], dict[str, str]], seconds: float, app: str
    ) -> tuple[bool, str]:
        if self._waiting >= WAITING_MAX:
            return False, "busy"
        until = self.clock() + seconds
        self._waiting += 1
        try:
            try:
                await asyncio.wait_for(self._turn.acquire(), seconds)
            except TimeoutError:
                return False, "nobody"
            try:
                left = until - self.clock()
                # not enough time to read it: nobody is asked rather than hurried
                if left < min(20.0, seconds / 2):
                    return False, "nobody"
                return await self._show(words, left, app)
            finally:
                self._turn.release()
        finally:
            self._waiting -= 1

    async def _show(
        self, words: Callable[[str], dict[str, str]], left: float, app: str
    ) -> tuple[bool, str]:
        here = words(self.lang)
        one = _Open(uuid.uuid4().hex, asyncio.get_running_loop().create_future())
        self._open = one
        status = "cancelled"
        try:
            self.tell({"type": "ask", "id": one.id, "seconds": int(left), **here})
            card = asyncio.create_task(self._to_phones(one, here, words("zh"), left, app))
            try:
                allowed, who = await asyncio.wait_for(asyncio.shield(one.answer), left)
            except TimeoutError:
                return False, "nobody"
            finally:
                if not card.done():
                    await asyncio.wait({card}, timeout=2)
                    card.cancel()
            status = "approved" if allowed else "denied"
            return allowed, who
        finally:
            self._open = None
            self.tell({"type": "closed", "id": one.id, "status": status})
            if one.pushed:
                body = {"stage": "approval_result", "approval_id": one.id, "status": status}
                try:
                    await self.push(body)
                except Exception:  # noqa: BLE001 - the phone's card runs out by itself
                    logger.exception("closing a card")

    async def _to_phones(
        self, one: _Open, here: dict[str, str], zh: dict[str, str], left: float, app: str
    ) -> None:
        def text(said: dict[str, str]) -> str:
            return "\n\n".join(p for p in (said["text"], said.get("scope", "")) if p)

        body = {
            "stage": "approval",
            "approval_id": one.id,
            "preview": text(here),
            "preview_zh": text(zh),
            "reason": here["note"],
            "app": app,
            "task": {"title": here["title"]},
            "scopes": ["once"],
            "timeout": int(left),
            "any_device": True,
        }
        if len(json.dumps(body, ensure_ascii=False).encode()) > _CARD_BYTES:
            return  # a card that shows half of it is no question; the app here shows it all
        one.pushed = await self.push(body)

    def answer(self, question: str, allow: bool, who: str) -> bool:
        """An answer from the app or a phone. False for a question that no longer stands."""
        one = self._open
        if one is None or one.id != question or one.answer.done():
            return False
        one.answer.set_result((allow, who))
        return True


__all__ = ["HOLDS_S", "LEVEL_S", "STEP_S", "WAITING_MAX", "Questions"]

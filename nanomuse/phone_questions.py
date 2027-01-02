"""What this server wants to know from the iPhone, and the phone fetches itself.

The server cannot seal anything for a phone first, because it has no key of one. So a question
waits here; the phone is told to have a look (by the hub while Puck is open there, by a silent
push of the relay while it is closed), asks for the questions with a message of its own and sends
the answers the same way (docs/hub.md, "Questions to the iPhone"). The relay sees that, and never
what was asked or answered.

iOS decides whether it delivers a silent push, so a question may go without an answer. Nobody is
promised more than one try.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

#: the phone closes again after about this long
WAIT_S = 30.0
#: Apple advises two or three silent pushes an hour; the ones nobody asked for get no more than
#: this, so that the person's own questions still come through
ALONE_PER_HOUR = 2


@dataclass
class Question:
    area: str
    words: list[str]
    #: the id of the phone it is for; empty for any
    device: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    answer: asyncio.Future[dict[str, Any]] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )


class PhoneQuestions:
    def __init__(self) -> None:
        #: has the closed phones look; how many were told. None while the relay cannot do that
        self.wake: Callable[[], Awaitable[int]] | None = None
        self._open: dict[str, Question] = {}
        self._alone: list[float] = []

    def allowed(self, person: bool) -> bool:
        """Whether a closed phone may be asked now. ``person``: somebody asked for it just now."""
        if person:
            return True
        now = time.monotonic()
        self._alone = [t for t in self._alone if now - t < 3600]
        if len(self._alone) >= ALONE_PER_HOUR:
            return False
        self._alone.append(now)
        return True

    async def ask(
        self,
        area: str,
        words: list[str],
        device: str,
        look: Callable[[], Awaitable[Any]],
        wait_s: float = WAIT_S,
    ) -> dict[str, Any] | None:
        """The phone's answer, or None when none came. ``look`` tells the phone."""
        question = Question(area, words, device)
        self._open[question.id] = question
        try:
            await look()
            async with asyncio.timeout(wait_s):
                return await question.answer
        except TimeoutError:
            return None
        finally:
            self._open.pop(question.id, None)

    # ------------------------------------------------------------------ what the phone calls
    def waiting(self, device: str) -> list[dict[str, Any]]:
        return [
            {"id": q.id, "area": q.area, "args": q.words}
            for q in self._open.values()
            if q.device in ("", device) and not q.answer.done()
        ]

    def answered(self, raw: Any) -> int:
        """How many of these somebody still waited for."""
        taken = 0
        for one in raw if isinstance(raw, list) else []:
            question = self._open.get(str(one.get("id"))) if isinstance(one, dict) else None
            if question is not None and not question.answer.done():
                question.answer.set_result(one)
                taken += 1
        return taken


__all__ = ["ALONE_PER_HOUR", "WAIT_S", "PhoneQuestions"]

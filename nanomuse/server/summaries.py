"""What gets out of view in a long chat is summed up, by the chat's own model and beside the chat.

Nobody waits for it: until it is there, and when the model does not answer, a request begins
later in the history instead (:meth:`MuseAgent.context_messages`).
"""

from __future__ import annotations

import asyncio
import contextvars
from typing import TYPE_CHECKING, Any

from nanomuse.agent import summary
from nanomuse.background import spawn
from nanomuse.llm import session as llm_session
from nanomuse.llm.base import BaseLLM, split_think
from nanomuse.logger import logger
from nanomuse.schema import Message

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService, Thread

WAIT_S = 300.0


class Summaries:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        self.tasks: dict[str, asyncio.Task[Any]] = {}
        #: how long a chat was when a try failed: the next one comes some messages later
        self._failed: dict[str, int] = {}

    def look(self, thread: Thread) -> None:
        """Begin when the history has got too long. Not on a call: it would wait for its turn.
        And not while another model answers this once: that was allowed for the answer alone."""
        agent = thread.agent
        if agent.calling is not None or thread.id in self.svc.roles.once:
            return
        if thread.id in self.tasks:
            return
        if 0 <= len(agent.messages) - self._failed.get(thread.id, -99) < 20:
            return
        most = self.svc.settings.agent.max_context_messages
        parts = summary.pieces(agent.messages, most, summary.limit(most, agent.room))
        if not parts:
            return
        # nothing of the run under way goes along: not its budget, and not whose call it is
        task = contextvars.Context().run(spawn, self._write(thread, parts), "the summary of a chat")
        self.tasks[thread.id] = task
        task.add_done_callback(lambda _t: self.tasks.pop(thread.id, None))

    async def close(self) -> None:
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _write(self, thread: Thread, parts: list[tuple[int, int]]) -> None:
        agent, messages = thread.agent, list(thread.agent.messages)
        at = summary.last(messages)
        text = str(messages[at].meta[summary.KEY]) if at is not None else ""
        try:
            with llm_session.run("schedule"), self.svc.chat_llm(thread) as llm:
                for start, end in parts:
                    text = await self._ask(llm, text, messages[start:end])
                    if not text:
                        raise ValueError("no text")
            if self.svc.threads.get(thread.id) is thread:  # deleted: its file is not to come back
                agent.sum_up(messages[: parts[-1][1] + 1], text)
            self._failed.pop(thread.id, None)
        except Exception as exc:  # noqa: BLE001 - the chat goes on with what fits
            self._failed[thread.id] = len(agent.messages)
            logger.info("no summary for a chat: {}", type(exc).__name__)

    async def _ask(self, llm: BaseLLM, before: str, messages: list[Message]) -> str:
        asked = self.svc.app.vault.redact(summary.question(before, messages))
        answer = await asyncio.wait_for(llm.ask_complete([Message.user(asked)], tools=None), WAIT_S)
        return (split_think(answer.content)[0] or "").strip()


__all__ = ["Summaries"]

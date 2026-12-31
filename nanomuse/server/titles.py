"""A short title for a side chat nobody named.

After the first exchange the background model names what the chat is about, in the chat's own
language. A name of somebody's own is never replaced: not one given while the model still
thinks, and not one given on another device that has not reached this one (the relay compares,
docs/cloud.md). Nothing waits for a title. When the model does not answer, the chat keeps its
name and the next message is another chance, a few times and no more.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from nanomuse.background import spawn
from nanomuse.llm import session as llm_session
from nanomuse.llm.base import split_think
from nanomuse.logger import logger
from nanomuse.schema import Message

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService, Thread

#: What the apps call a chat before anybody named it, in every language they come in.
UNNAMED = frozenset(
    name.casefold()
    for name in (
        "",
        "New chat",
        "Neuer Chat",
        "新しいチャット",
        "新对话",
        "Side chat",
        "Nebenchat",
        "サイドチャット",
        "旁聊",
    )
)
TRIES = 3
WAIT_S = 90.0
#: the last lines are enough, each cut
LINES = 6
LINE_CHARS = 1000
MAX_CHARS = 60

ASK = (
    "Name this conversation in two to six words, in the language it is held in. "
    "Answer with the name alone."
)


def unnamed(title: str) -> bool:
    return title.strip().casefold() in UNNAMED


def clean(answer: str | None) -> str:
    """The title in the model's answer, "" when there is none."""
    text = (split_think(answer)[0] or "").strip()
    line = text.splitlines()[0] if text else ""
    line = line.lstrip("# *\"'“”„«»「」『』`").rstrip(" *.。\"'“”„«»「」『』`")
    # a sentence about the task, or an answer to the chat, is no name
    return "" if len(line) > MAX_CHARS or unnamed(line) else line


class ChatTitles:
    def __init__(self, svc: MuseService):
        self.svc = svc
        self.tasks: set[asyncio.Task[Any]] = set()
        self._tries: dict[str, int] = {}
        self._asking: set[str] = set()

    def answered(self, thread: Thread) -> None:
        """The person's message in ``thread`` was answered."""
        if not self._wanted(thread) or thread.id in self._asking:
            return
        if self._tries.get(thread.id, 0) >= TRIES:
            return
        said = self._said(thread)
        if not said:
            return
        self._tries[thread.id] = self._tries.get(thread.id, 0) + 1
        self._asking.add(thread.id)
        task = spawn(self._name(thread, said), "the title of a chat")
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def close(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def _wanted(self, thread: Thread) -> bool:
        return (
            self.svc.threads.get(thread.id) is thread
            and thread.id != "main"
            and not (thread.main_of or thread.device or thread.remote_from)
            and unnamed(thread.title)
        )

    def _said(self, thread: Thread) -> str:
        """The last lines of the chat; nothing of what may not leave it, since the title goes
        to every device."""
        lines: list[str] = []
        for ev in thread.timeline.events:
            kind = ev.get("type")
            if kind not in ("user", "assistant") or ev.get("quiet") or ev.get("stays_here"):
                continue
            if ev.get("source") in ("connected_context", "shared_public_watch"):
                continue
            if kind == "assistant" and not ev.get("final"):
                continue
            text = str(ev.get("text") or "").strip()
            if text:
                who = "Person" if kind == "user" else "Assistant"
                lines.append(f"{who}: {text[:LINE_CHARS]}")
        if not any(line.startswith("Person: ") for line in lines):
            return ""
        return self.svc.app.vault.redact("\n\n".join(lines[-LINES:]))

    async def _name(self, thread: Thread, said: str) -> None:
        try:
            prompt = f"{ASK}\n\n<conversation>\n{said}\n</conversation>"
            with llm_session.run("schedule"), self.svc.borrowed_llm() as llm:
                response = await asyncio.wait_for(
                    llm.ask_complete([Message.user(prompt)], tools=None),
                    WAIT_S,
                )
            title = clean(response.content)
            if title:
                # a name given on another device may be waiting at the relay
                await self.svc.sync.catch_up()
            was = thread.title
            if title and self._wanted(thread):
                self.svc.rename_thread(thread.id, title)
                self.svc.sync.titled(thread, was)
                self._tries.pop(thread.id, None)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the chat keeps its name until the next message
            logger.info("no title for a chat: {}", type(exc).__name__)
        finally:
            self._asking.discard(thread.id)

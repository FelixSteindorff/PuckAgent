"""The search through the chats, for the person in the web app and for Puck (``chats``).

It reads what is in memory anyway and keeps nothing of its own, so a message that was deleted or
changed is never found by what it was. 50,000 messages take less than a tenth of a second. What was
to stay in its conversation is left out, and so are chats that are locked on a phone
(:mod:`nanomuse.server.chat_locks`); Puck still finds its way in the one it is in.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from nanomuse.sentinel.gate import current_task
from nanomuse.tools.chats_tool import Found, Said, beside, earlier, excerpt, matches, of_messages

if TYPE_CHECKING:
    from nanomuse.server.chat_locks import Locked
    from nanomuse.server.service import MuseService, Thread

SPOKEN = ("user", "assistant")


def silent_note(names: list[str]) -> str:
    return (
        f"Not searched: the other chats. {', '.join(names)} has not said yet which of them are "
        "locked there. It does when the current Puck app is opened on it. A phone that is not "
        "used any more can be removed under Devices."
    )


class ChatSearch:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc

    # ------------------------------------------------------------------ what there is
    def _said(self, thread: Thread, own: bool = False) -> list[Said]:
        """What was said in a chat, oldest first. ``own``: with the tool results, for Puck in the
        chat it is in."""
        line = thread.timeline
        shown = [
            Said(e["id"], e["type"], e["text"], str(e.get("ts") or ""), thread.id, thread.title)
            for e in line.events
            if e.get("type") in SPOKEN
            and isinstance(e.get("text"), str)
            and e["text"].strip()
            and not e.get("quiet")
            and not e.get("stays_here")
        ]
        # a long chat shows its newest part; the model's own transcript goes further back
        cut = len(line.events) >= line.max_events
        if not (own or cut):
            return shown
        older: list[Said] = []
        results: dict[int, list[Said]] = defaultdict(list)
        at = 0  # how far into ``shown`` the transcript has come
        for one in of_messages(thread.agent.view() if own else thread.agent.messages):
            one = replace(one, chat=thread.id, title=thread.title)
            if one.who in SPOKEN:
                near = range(at, min(at + 50, len(shown)))
                found = next((i for i in near if one.text.startswith(shown[i].text[:200])), None)
                if found is not None:
                    at = found + 1
                elif cut and not at:
                    older.append(replace(one, id=f"{thread.id}/{one.id}"))
            elif own:
                results[at].append(replace(one, at=shown[at - 1].at if at else ""))
        out = older + results[0]
        for i, one in enumerate(shown, start=1):
            out += [one, *results[i]]
        return out

    def _own(self) -> Thread | None:
        task = current_task()
        return self.svc.threads.get(task.conversation_id or "") if task is not None else None

    def others(self) -> bool:
        """Only a run the person started looks into other chats, and not where anyone may write."""
        task = current_task()
        if task is None or task.run != "person":
            return False
        return not self.svc.open_to_all(task.conversation_id)

    def here(self, id: str) -> bool:
        own = self._own()
        return own is not None and any(one.id == id for one in self._said(own, own=True))

    def _open(self, locked: Locked) -> list[Thread]:
        return [t for t in self.svc.visible_threads() if t.id not in locked.threads]

    # ------------------------------------------------------------------ for Puck
    async def _for_puck(self, now: bool) -> tuple[list[Said], str]:
        """``now``: with what was asked just now and done since."""
        own = self._own()
        said, note = self._said(own, own=True) if own is not None else [], ""
        said = said if now else earlier(said)
        if self.others():
            locked = await self.svc.chat_locks.look()
            for thread in self._open(locked):
                if thread is not own:
                    said += self._said(thread)
            left = len(locked.threads - {own.id if own is not None else ""})
            if locked.silent:
                note = silent_note(locked.silent)
            elif left:
                note = f"Left out: {left} locked on the person's phone."
        return said, note

    async def find(self, query: str, limit: int) -> Found:
        said, note = await self._for_puck(now=False)
        hits = matches(said, query)
        hits.sort(key=lambda one: one.at, reverse=True)
        return Found(hits[:limit], len(hits), note)

    async def around(self, id: str) -> list[Said]:
        said, _ = await self._for_puck(now=True)
        chat = next((one.chat for one in reversed(said) if one.id == id), None)
        return beside([one for one in said if one.chat == chat], id)

    # ------------------------------------------------------------------ for the person
    async def chats(self, query: str) -> dict[str, Any]:
        """Each chat with all the words in one message, and the newest of these."""
        words = query.casefold().split()
        locked = await self.svc.chat_locks.look()
        hits: list[dict[str, Any]] = []
        for thread in self._open(locked) if words else ():

            def has(text: str) -> bool:
                text = text.casefold()
                return all(word in text for word in words)

            one = next((s for s in reversed(self._said(thread)) if has(s.text)), None)
            if one is None:
                continue
            hits.append(
                {
                    "thread": thread.id,
                    "title": thread.title,
                    "event": "" if "/" in one.id else one.id,
                    "role": one.who,
                    "excerpt": excerpt(one.text, query, 40, 160),
                    "at": one.at or thread.updated_at,
                }
            )
        hits.sort(key=lambda hit: str(hit["at"]), reverse=True)
        return {
            "hits": hits,
            "locked": 0 if locked.silent else len(locked.threads),
            "silent": locked.silent,
        }


__all__ = ["ChatSearch", "silent_note"]

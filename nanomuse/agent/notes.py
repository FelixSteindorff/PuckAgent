"""What changes from message to message, kept with the message it came with.

A provider can reuse what it has read of a conversation only as far as a request begins like the
one before. So the system prompt says what stays, and the time, the memories, the goals, the
calendar and the devices stand in a note with the person's message. Notes of earlier messages stay
as they were; a later one says only what is new.

A note lives in the message's ``meta`` and becomes text only in the copy that goes to the model:
nothing that shows, syncs, searches or learns from the person's words ever meets it. Memories and
interests are kept by their id and looked up then, so one that was forgotten is gone from every
note at once, in saved conversations too.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from nanomuse import prompts
from nanomuse.schema import Message, Role

KEY = "note"
#: in a note: what the message answers. It belongs to these words and to no other message
REPLY = "reply"
#: the sections that are said again as a whole when they change, with their headings
SECTIONS = {
    "goals": "Active goals",
    "calendar": "Calendar, today and tomorrow",
    "phone": "The phone",
    "computer": "This computer's screen",
    "devices": "The user's other devices",
}


#: over what the model wrote down for itself when the beginning went out of view
BEFORE = "What came before in this conversation, as you wrote it down (`chats` has every word):"


@dataclass
class State:
    """What a stretch of the conversation told the model, taken together."""

    head: dict[str, Any] = field(default_factory=dict)
    #: ids of memories, the ones that came up last first
    memories: list[str] = field(default_factory=list)
    before: str = ""  # what was said that is out of view (agent/summary.py)
    interests: list[list[Any]] | None = None
    sections: dict[str, str] = field(default_factory=dict)

    def add(self, note: dict[str, Any]) -> None:
        self.head = {k: note[k] for k in ("at", "language", "call") if note.get(k)}
        came_up = [str(i) for i in note.get("memories") or []]
        self.memories = came_up + [i for i in self.memories if i not in came_up]
        if note.get("interests") is not None:
            self.interests = note["interests"]
        self.sections |= note.get("sections") or {}


def of(message: Message) -> dict[str, Any] | None:
    note = message.meta.get(KEY)
    return note if isinstance(note, dict) else None


def told(messages: list[Message]) -> State:
    state = State()
    for message in messages:
        if note := of(message):
            state.add(note)
    return state


def news(
    before: State,
    head: dict[str, Any],
    memories: list[str],
    interests: list[list[Any]] | None,
    sections: dict[str, str],
) -> dict[str, Any]:
    """The note for a new message: the head and what came up with it, and of the rest what is not
    as it was. A section that is gone is said to be empty."""
    note: dict[str, Any] = {**head, "memories": memories}
    if sorted(interests or []) != sorted(before.interests or []):
        note["interests"] = interests or []
    changed = {k: text for k, text in sections.items() if text != before.sections.get(k, "")}
    changed |= {k: "" for k, text in before.sections.items() if text and k not in sections}
    if changed:
        note["sections"] = changed
    return note


@dataclass
class Writer:
    """Puts the notes into the copies that go to the model."""

    #: the line of a memory, of an interest and its level; "" for one that is not there any more
    memory: Callable[[str], str]
    interest: Callable[[str, Any], str]
    #: how many memories go along from messages that are out of view
    keep: int

    def write(self, history: list[Message], view: list[Message], before: str = "") -> list[Message]:
        """``view`` with the notes in it. What messages of ``history`` that are not in view said
        goes to the first message of the person's that is."""
        seen = {id(m.meta) for m in view}
        last_gone = max(
            (i for i, m in enumerate(history) if of(m) and id(m.meta) not in seen), default=-1
        )
        carried = told(history[: last_gone + 1])
        carried.before = before
        carried.head = {}  # the time and the rest belonged to those messages
        carried.memories = carried.memories[: self.keep]
        carried.interests = carried.interests or None
        carried.sections = {k: text for k, text in carried.sections.items() if text}
        # messages ahead of the last one that is gone are in view for their words alone
        early = {id(m.meta) for m in history[: last_gone + 1]}
        known: set[str] = set()
        out, first = [], True
        for message in view:
            if message.role != Role.USER:
                out.append(message)
                continue
            note = None if id(message.meta) in early else of(message)
            state = State()
            if first:
                state, first = carried, False
            if note:
                state.add(note)
            # also where the rest of its note went elsewhere: "do that" means nothing without it
            reply = (of(message) or {}).get(REPLY) or []
            text = self._text(state, known, reply)
            known.update(state.memories)
            if text:
                message = message.model_copy(
                    update={"content": f"{text}\n\n{message.content or ''}"}
                )
            out.append(message)
        return out

    def _text(self, state: State, known: set[str], reply: list[str]) -> str:
        parts = []
        if state.before:
            parts += [BEFORE, state.before]
        if state.head.get("at"):
            parts.append(f"Now: {state.head['at']}")
        if state.head.get("language"):
            parts.append(f"The message below is written in: {state.head['language']}")
        parts += state.head.get("call") or []
        remembered = [t for i in state.memories if i not in known and (t := self.memory(i))]
        if remembered:
            parts.append("What you remember about the user:")
            parts += [f"- {t}" for t in remembered]
        if state.interests is not None:
            cares = [t for i, level in state.interests if (t := self.interest(i, level))]
            parts.append("What the user cares about:")
            parts += [f"- {t}" for t in cares] or ["(nothing known)"]
        for name, heading in SECTIONS.items():
            if name in state.sections:
                parts += [f"{heading}:", state.sections[name] or "(none)"]
        parts += reply
        if not parts:
            return ""
        # every line is marked, so that no text from outside can end the note
        lines = [line for part in parts for line in part.splitlines()]
        marked = "\n".join(f"| {line}" for line in lines)
        return f"{prompts.NOTE_BEGINS}\n{marked}\n{prompts.NOTE_ENDS}"


__all__ = ["KEY", "REPLY", "SECTIONS", "State", "Writer", "news", "of", "told"]

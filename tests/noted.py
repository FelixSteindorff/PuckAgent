"""A message as the model gets it, taken apart: the note of the runtime and the words."""

from __future__ import annotations

from typing import Any

from nanomuse.prompts import NOTE_BEGINS, NOTE_ENDS


def words(message: Any) -> str:
    """The person's words alone."""
    text = message if isinstance(message, str) else message.content or ""
    return text.split(f"{NOTE_ENDS}\n\n", 1)[1] if text.startswith(NOTE_BEGINS) else text


def notes(messages: list[Any]) -> str:
    """All the notes of a request, in order."""
    texts = [m.content or "" for m in messages]
    return "\n".join(t.split(NOTE_ENDS, 1)[0] for t in texts if t.startswith(NOTE_BEGINS))

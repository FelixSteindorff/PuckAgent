"""A turn on a call.

It has the same system prompt and the same tools as every other turn of the chat, so that a model
server keeps what it has read from one to the other. That something was said on the phone, and what
is new there, stands with the message (agent/notes.py).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Calling:
    #: what the model should know of the call with the person's next words
    news: Callable[[], list[str]] = lambda: []


__all__ = ["Calling"]

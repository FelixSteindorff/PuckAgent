"""What stays the same through a call, so that a model server keeps what it has read.

Its cache holds for as far as a request begins like the one before. In a call the system prompt and
the tools are therefore made once and the history only grows. What is new stands with the message it
came with (agent/notes.py), and the window onto the history moves in large steps
(agent/context.py), as in every chat.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Calling:
    addendum: str
    #: what the model should know of the call with the person's next words
    news: Callable[[], list[str]] = lambda: []
    system: str = ""
    tools: list[dict[str, Any]] = field(default_factory=list)


__all__ = ["Calling"]

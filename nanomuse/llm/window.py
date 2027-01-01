"""How much a model takes, as it says when it refuses a request for its length.

No list of models is kept: the same model is set up with another window at every provider and on
every computer at home. What does not fit comes back at once, with the numbers in the sentence.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass

_TOO_LONG = re.compile(
    r"context.?length|maximum context|too many tokens|token limit|too long|context size|"
    r"context window",
    re.IGNORECASE,
)
_NUMBER = r"(\d{1,3}(?:,\d{3})+|\d{4,})"
#: "60024 tokens > 32768 maximum", "maximum context length is 8192 tokens", "context size (4096)"
_LIMIT = re.compile(
    rf">\s*{_NUMBER}|(?:maximum|max|available|limit|window|context)[^\d.>]{{0,50}}{_NUMBER}",
    re.IGNORECASE,
)
#: "Prompt is too long: 60024 tokens", "you requested 10000 tokens", "request (9000 tokens)"
_SENT = re.compile(rf"{_NUMBER} tokens", re.IGNORECASE)
#: what stays free for the answer, as a part of the window
ANSWER = 8

#: on a call whose history can be made shorter: nobody else has to answer it for its length
SHORTENS = "X-Puck-Shortens"
shortens: ContextVar[bool] = ContextVar("nanomuse_shortens", default=False)


@dataclass(frozen=True)
class Window:
    """``limit`` tokens are taken, ``sent`` were counted (0: it does not say)."""

    limit: int
    sent: int = 0

    def room(self, estimate: int) -> int:
        """What may be sent, counted as ``estimate`` was: the model counts in its own way."""
        room = self.limit - self.limit // ANSWER
        return int(room * estimate / self.sent) if self.sent else room


def told(exc: Exception) -> str:
    """A refusal in full. The client names the answer's text only where its form is OpenAI's;
    model servers at home also answer ``{"detail": …}`` or ``{"error": "…"}``."""
    return f"{exc} {getattr(exc, 'body', None) or ''}"


def too_long(said: str) -> bool:
    return bool(_TOO_LONG.search(said))


def window_of(said: str) -> Window | None:
    """What a refusal says of the window; None when it is about something else, or gives no
    number."""
    found = _LIMIT.search(said) if too_long(said) else None
    if found is None:
        return None
    limit = int((found[1] or found[2]).replace(",", ""))
    counts = [int(n.replace(",", "")) for n in _SENT.findall(said)]
    return Window(limit, max((n for n in counts if n > limit), default=0))


__all__ = ["SHORTENS", "Window", "shortens", "told", "too_long", "window_of"]

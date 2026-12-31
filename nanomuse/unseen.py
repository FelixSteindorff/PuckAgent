"""Passwords and codes that were filled in from the password vault (tresor/README.md).

A page can show what was typed into it: as plain text, in its address, in its title. So the
values are kept here, in this process's memory alone, and everything that could carry one to
the model, a chat, a log or the audit passes through :func:`clean` first. A page's requests to
other sites are held against them too (:func:`may_go`).

What this cannot catch is a page that scrambles a value on purpose before showing or sending it.
Such a page is the very site the login belongs to, and has the password anyway.
"""

from __future__ import annotations

import base64
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from html.entities import codepoint2name
from typing import Any
from urllib.parse import quote

MARK = "[hidden]"
CODE_S = 600.0
_KEEP = 100
# between two letters: a line of one-letter boxes, soft hyphens, characters without a width
_GAP = r"[\s\u00ad\u200b-\u200d\u2060\ufeff]*"


@dataclass(frozen=True)
class _Hidden:
    pattern: re.Pattern[str]
    #: whether a host belongs to the site the value is for
    at_home: Callable[[str], bool]
    until: float


_hidden: list[_Hidden] = []


def _letter(char: str) -> str:
    """One character, plain or the way an address, a page's source or JSON writes it."""
    if char.isspace():
        return r"(?:\s|%20|\+|&nbsp;|&#160;)"
    code, name = ord(char), codepoint2name.get(ord(char))
    ways = [
        re.escape(char),
        "".join(f"%{byte:02x}" for byte in char.encode()),
        f"&#0*{code};",
        f"&#x0*{code:x};",
        "".join(rf"\\u{ord(u):04x}" for u in _utf16(char)),
    ]
    if name:
        ways.append(f"&{name};")
    if char in "\"\\/'":
        ways.insert(0, re.escape("\\" + char))
    return f"(?:{'|'.join(ways)})"


def _utf16(char: str) -> str:
    raw = char.encode("utf-16-be", "surrogatepass")
    return "".join(chr(int.from_bytes(raw[i : i + 2], "big")) for i in range(0, len(raw), 2))


def _pattern(value: str) -> re.Pattern[str]:
    raw = value.encode("utf-8", "surrogatepass")
    whole = {raw.hex()}
    for encoded in (base64.b64encode(raw), base64.urlsafe_b64encode(raw)):
        plain = encoded.decode().rstrip("=")
        whole |= {plain, quote(plain, safe="")}
    ways = [_GAP.join(_letter(c) for c in value.strip() or value), *map(re.escape, whole)]
    return re.compile("|".join(ways), re.IGNORECASE)


def keep(value: str, at_home: Callable[[str], bool], *, seconds: float | None = None) -> None:
    """From now on ``value`` is hidden: until this process ends, or for ``seconds``."""
    if not value:
        return
    pattern = _pattern(value)
    _hidden[:] = [h for h in _current() if h.pattern.pattern != pattern.pattern][-_KEEP + 1 :]
    until = time.monotonic() + seconds if seconds is not None else float("inf")
    _hidden.append(_Hidden(pattern, at_home, until))


def _current() -> list[_Hidden]:
    now = time.monotonic()
    return [h for h in _hidden if h.until > now]


def anything() -> bool:
    return bool(_hidden) and bool(_current())


def holds(text: str) -> bool:
    return any(h.pattern.search(text) for h in _current())


def clean(text: str) -> str:
    """``text`` without the values. Clean before cutting: half a password is not found."""
    if text and _hidden:
        for hidden in _current():
            text = hidden.pattern.sub(MARK, text)
    return text


def clean_all(value: Any) -> Any:
    """The same for everything inside lists and dictionaries."""
    if not _hidden:
        return value
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {k: clean_all(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(clean_all(v) for v in value)
    return value


def may_go(host: str, *parts: str) -> bool:
    """Whether a request with these parts may go to ``host``: no value goes to a site it is
    not for."""
    return not any(
        not h.at_home(host) and any(h.pattern.search(part) for part in parts) for h in _current()
    )


def forget() -> None:
    _hidden.clear()


__all__ = ["CODE_S", "MARK", "anything", "clean", "clean_all", "forget", "holds", "keep", "may_go"]

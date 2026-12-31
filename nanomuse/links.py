"""Addresses a conversation has seen, so that reading a web page need not ask.

Once private data was read, a request to a host nobody allowlisted asks first: the address
itself could carry the data out. An address the model did not write cannot. This module
remembers, per conversation, the addresses that came from the person's own words, a web search,
a public page or a tool declared a public source; the Sentinel opens exactly those without a
question (docs/sentinel.md, "Addresses the conversation has seen").

Only a digest of each address is kept, so the file is not a second browsing history.
"""

from __future__ import annotations

import hashlib
import html
import re
import sqlite3
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

#: addresses kept per conversation; the oldest go first
MAX_PER_CONVERSATION = 10_000
#: addresses taken from one result
MAX_PER_RESULT = 1000
#: addresses nobody met again for this long are dropped when the app starts
KEEP_DAYS = 60
MAX_LENGTH = 4000

_UNSAFE = re.compile(r"[\s\x00-\x1f\x7f\\]")
_ESCAPE = re.compile(r"%[0-9a-fA-F]{2}")
_ADDRESS = re.compile(r"https?://[^\s<>\"`\\]+", re.IGNORECASE)
# "read example.org/news": how a person writes an address
_BARE = re.compile(
    r"(?<![\w@./:%=&?#-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}(?::\d+)?"
    r"(?:/[^\s<>\"`\\]*)?(?![\w@])",
    re.IGNORECASE,
)

#: While a fetch runs that was let through for its host alone: whether it may follow a redirect
#: from one address to another. None while nothing limits it.
redirect_allowed: ContextVar[Callable[[str, str], bool] | None] = ContextVar(
    "nanomuse_redirect_allowed", default=None
)


def may_redirect(source: str, target: str) -> bool:
    check = redirect_allowed.get()
    return check is None or check(source, target)


def canonical(url: str) -> str | None:
    """``url`` in one spelling: scheme and host in lower case, no default port, no fragment
    (it is never sent), ``/`` for an empty path, characters outside ASCII escaped. Two
    addresses with one canonical form are one request; nothing is dropped that a server would
    see. None for what is not a plain web address."""
    url = url.strip()
    if not url or len(url) > MAX_LENGTH or _UNSAFE.search(url):
        return None
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError):
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not host or "@" in parts.netloc:
        return None
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port != {"http": 80, "https": 443}[scheme]:
        host = f"{host}:{port}"

    def tidy(text: str) -> str:
        text = quote(text, safe="/%:@!$&'()*+,;=?~-._[]|{}^")
        return _ESCAPE.sub(lambda m: m.group(0).upper(), text)

    query = f"?{tidy(parts.query)}" if parts.query else ""
    return f"{scheme}://{host}{tidy(parts.path) or '/'}{query}"


def _trimmed(url: str) -> str:
    """Without the punctuation of the sentence or the Markdown around it."""
    while url:
        if url[-1] in ".,;:!?'*_|" or (
            url[-1] in ")]}"
            and url.count(url[-1]) > url.count({")": "(", "]": "[", "}": "{"}[url[-1]])
        ):
            url = url[:-1]
        else:
            break
    return url


def find_links(text: str, *, bare: bool = False) -> list[str]:
    """The web addresses written in ``text``, in order. ``bare`` also takes those without a
    scheme (``example.org/news``), the way a person types them."""
    found: dict[str, None] = {}
    for match in _ADDRESS.finditer(text):
        # Markdown closes a link with a bracket: [title](https://example.org/a)[2]
        url = re.split(r"\)[\[\](]|\]\(", match.group(0), maxsplit=1)[0]
        found[_trimmed(html.unescape(url))] = None
    if bare:
        for match in _BARE.finditer(_ADDRESS.sub(" ", text)):
            found["https://" + _trimmed(match.group(0))] = None
    return [url for url in found if url]


#: a backslash before a sign is Markdown's way to write the sign itself
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")


def as_markdown(text: str) -> str:
    """``text`` with its entities and escaped signs turned into the signs themselves, the way
    Markdown reads it."""
    return _ESCAPED.sub(r"\1", html.unescape(text))


def known_pictures(text: str, knows: Callable[[str], bool]) -> list[str]:
    """The addresses in ``text`` an app may load a picture from by itself: those ``knows`` takes.
    A picture loads as soon as somebody looks at it, so an address the model wrote could carry
    out what it knows. In one spelling, for the app to compare with what it would request."""
    if "![" not in text:
        return []
    links = find_links(as_markdown(text))
    found = (canonical(url) for url in links if knows(url))
    return list(dict.fromkeys(url for url in found if url))


def page_links(page: str, base: str) -> list[str]:
    """The absolute addresses an HTML page links to."""
    from bs4 import BeautifulSoup, SoupStrainer

    soup = BeautifulSoup(page, "html.parser", parse_only=SoupStrainer(["a", "base"]))
    found: dict[str, None] = {}
    for tag in soup.find_all(["base", "a"]):
        href = str(tag.get("href") or "").strip()
        if not href:
            continue
        try:
            address = urljoin(base, href)
        except ValueError:
            continue
        if tag.name == "base":
            base = address
        elif address.lower().startswith(("http://", "https://")):
            found[address] = None
    return list(found)


def _written(value: object) -> str:
    """Every string in a call's arguments, unescaped, to look an address up in."""
    if isinstance(value, dict):
        return "\n".join(_written(v) for v in value.values())
    if isinstance(value, list | tuple):
        return "\n".join(_written(v) for v in value)
    return unquote(value) if isinstance(value, str) else ""


class SeenLinks:
    """The addresses each conversation has seen, in a small database of their digests (in
    memory without a ``path``)."""

    def __init__(self, path: Path | None = None):
        self._conn = sqlite3.connect(str(path) if path else ":memory:", check_same_thread=False)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS seen (conversation TEXT NOT NULL, link TEXT NOT NULL,"
            " at TEXT NOT NULL, PRIMARY KEY (conversation, link))"
        )
        old = (datetime.now(UTC) - timedelta(days=KEEP_DAYS)).isoformat()
        self._conn.execute("DELETE FROM seen WHERE at < ?", (old,))
        self._conn.commit()
        self._full: set[str] = set()

    def close(self) -> None:
        self._conn.close()

    def freeze(self, conversation: str) -> None:
        """Take no further address for ``conversation`` in this run of the app."""
        self._full.add(conversation)

    @staticmethod
    def _digest(address: str) -> str:
        return hashlib.sha256(address.encode()).hexdigest()[:40]

    def learn(
        self, conversation: str, links: Iterable[str], args: dict[str, object] | None = None
    ) -> int:
        """Remember ``links`` for ``conversation``; how many were taken. An address that also
        stands in ``args``, the call's own arguments, is the model's text come back and is
        left out."""
        if conversation in self._full:
            return 0
        written = _written(args) if args else ""
        taken: dict[str, None] = {}
        for link in links:
            if len(taken) >= MAX_PER_RESULT:
                break
            address = canonical(link)
            if address is None:
                continue
            if written and (unquote(address) in written or unquote(link.strip()) in written):
                continue
            taken[address] = None
        if not taken:
            return 0
        now = datetime.now(UTC).isoformat()
        self._conn.executemany(
            "INSERT INTO seen (conversation, link, at) VALUES (?,?,?)"
            " ON CONFLICT(conversation, link) DO UPDATE SET at=excluded.at",
            [(conversation, self._digest(a), now) for a in taken],
        )
        self._conn.execute(
            "DELETE FROM seen WHERE conversation=? AND rowid NOT IN"
            " (SELECT rowid FROM seen WHERE conversation=? ORDER BY at DESC, rowid DESC LIMIT ?)",
            (conversation, conversation, MAX_PER_CONVERSATION),
        )
        self._conn.commit()
        return len(taken)

    def knows(self, conversation: str, url: str) -> bool:
        address = canonical(url)
        if address is None:
            return False
        row = self._conn.execute(
            "SELECT 1 FROM seen WHERE conversation=? AND link=?",
            (conversation, self._digest(address)),
        ).fetchone()
        if row is None:
            return False
        # one in use stays: a page a routine reads every week is not forgotten
        self._conn.execute(
            "UPDATE seen SET at=? WHERE conversation=? AND link=?",
            (datetime.now(UTC).isoformat(), conversation, self._digest(address)),
        )
        self._conn.commit()
        return True

    def copy(self, source: str, target: str) -> None:
        """What ``source`` has seen counts as seen in ``target`` too."""
        self._conn.execute(
            "INSERT OR IGNORE INTO seen (conversation, link, at)"
            " SELECT ?, link, at FROM seen WHERE conversation=?",
            (target, source),
        )
        self._conn.commit()

    def forget(self, conversation: str) -> None:
        self._conn.execute("DELETE FROM seen WHERE conversation=?", (conversation,))
        self._conn.commit()


__all__ = [
    "SeenLinks",
    "as_markdown",
    "canonical",
    "find_links",
    "known_pictures",
    "may_redirect",
    "page_links",
    "redirect_allowed",
]

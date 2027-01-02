"""What keeps a Feed round (:mod:`nanomuse.server.discovery`) from carrying private things out.

A round may ask the private services a person connected. At the level *Independent* it may bring
together what they say and what the web says, in any order (``OneWay(connects=True)``): what stays
shut then is an address the model made itself and one only a private source gave.

At the other levels, from the moment it is let near one, nothing new leaves the house: no web
search, no tool that fetches public content, no service on the internet beside the only one asked so
far. Pages open only at addresses a public source gave before that. The Sentinel's own taint is not
enough here: a search engine or a connected service is a place the owner chose, so it lets those
through, and it can be switched off.

What cannot be seen from here is whether a server at home, or a program started on this machine,
passes a request on to the internet itself (docs/app.md, "New finds in the Feed").
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable

from nanomuse import connectors
from nanomuse.links import as_markdown, find_links
from nanomuse.permissions import Kind
from nanomuse.place import at_home
from nanomuse.sources import Reach, Sources
from nanomuse.tools.base import BaseTool
from nanomuse.tools.mcp_tools import MCPTool

CLOSED = (
    "not asked: a private source was asked in this round, so nothing goes out any more. Work with "
    "what you have; a page a public source named before can still be opened."
)


ONLY_READS = "not done: a round for the Feed only reads."
#: of Puck's own tools, those that read a source, and what a round is shown of each: how it is
#: described, and the words its first argument may have
_OWN: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "read_emails": ("", (), ()),
    "calendar": (
        "The person's calendar: `agenda` from `day` for `days`, `search` for a `query`.",
        ("agenda", "search"),
        ("day", "days", "query"),
    ),
    "contacts": (
        "The person's address book: `search` by any part of a name, address or note, `get` one.",
        ("search", "get"),
        ("query", "contact_id", "limit"),
    ),
    "phone_data": ("", (), ()),
}
#: what a source of Puck's own is called under a post, in English and in German
_CALLED = {
    "mail": ("Mail", "Mail"),
    "calendar": ("Calendar", "Kalender"),
    "contacts": ("Contacts", "Kontakte"),
    "phone": ("iPhone", "iPhone"),
}


def place(tool: BaseTool) -> str:
    """The source behind a tool, as a round counts them; "" for the web."""
    if isinstance(tool, MCPTool):
        return tool.server
    return "phone" if tool.name == "phone_data" else tool.source


def is_private(tool: BaseTool) -> bool:
    """What the owner did not declare public counts as private, whatever else is said of it."""
    if isinstance(tool, MCPTool):
        return tool.reads_private_data or not tool.public_source
    return bool(place(tool))


def _reading(tool: BaseTool, sources: Sources) -> BaseTool | None:
    """One of Puck's own tools as a round has it, None when there is nothing in it to read."""
    said, words, fields = _OWN[tool.name]
    if parts := tool.source_parts():
        open_now = [area for area, source in parts.items() if sources.automatic(source)]
        told, there = sources.phone_kept(), sources.phone_open()
        # what it told earlier is here, the rest is asked of the phone
        open_now = [a for a in open_now if parts[a] in told or (there and a != "shortcuts")]
        if not open_now:
            return None
        props = tool.parameters["properties"]
        area = {**props["area"], "enum": open_now}
        parameters = {**tool.parameters, "properties": {"area": area, "command": props["command"]}}
        return tool.model_copy(update={"parameters": parameters})
    if not sources.connected(tool.source) or not sources.automatic(tool.source):
        return None
    if not words:
        return tool
    props = tool.parameters["properties"]
    kept = {"action": {"type": "string", "enum": list(words)}, **{f: props[f] for f in fields}}
    return tool.model_copy(
        update={"description": said, "parameters": {**tool.parameters, "properties": kept}}
    )


def offered(tools: list[BaseTool], sources: Sources) -> list[BaseTool]:
    """The web, and everything connected that only reads, as far as it may be read with nobody
    asking (nanomuse/sources.py)."""
    found: list[BaseTool] = []
    for tool in tools:
        if tool.name in ("web_search", "web_fetch"):
            found.append(tool)
        elif tool.name in _OWN and not isinstance(tool, MCPTool):
            if (own := _reading(tool, sources)) is not None:
                found.append(own)
        elif (
            isinstance(tool, MCPTool)
            and tool.kind == Kind.READ
            and not tool.only_when_asked
            and sources.of_tool(tool) in (Reach.AUTO, None)
        ):
            # the Sentinel is told that it is private. Where it may be asked is decided here, more
            # strictly than there, so the place counts as chosen
            marks = {"reads_private_data": True, "settled": True}
            found.append(tool.model_copy(update=marks) if is_private(tool) else tool)
    return found


class OneWay:
    def __init__(self, connects: bool = False) -> None:
        #: whether the round may go on outside after a private source
        self.connects = connects
        #: the private servers a call was let through to
        self.asked: set[str] = set()
        self._home: dict[str, bool] = {}

    @property
    def private(self) -> bool:
        """Whether what is written from here on may hold what a private source said."""
        return bool(self.asked)

    @property
    def closed(self) -> bool:
        return self.private and not self.connects

    async def refuses(self, tool: BaseTool) -> bool:
        """Whether the call could carry out what a private source said."""
        if not self.closed:
            return False
        if not isinstance(tool, MCPTool):
            # a mailbox is searched at its provider; the calendars and the address book are here
            # already, and the iPhone is the person's own
            outside = tool.name == "read_emails" and self.asked != {place(tool)}
            return tool.name == "web_search" or outside
        if tool.public_source:
            return True  # it fetches from outside, wherever it runs itself
        return self.asked != {tool.server} and not await self._at_home(tool)

    def let(self, tool: BaseTool) -> None:
        """Note a call before it is made: what fails may have shown something already."""
        if is_private(tool):
            self.asked.add(place(tool))

    async def _at_home(self, tool: MCPTool) -> bool:
        host = tool.remote_host if tool.serves is None else tool.serves
        if host is None:
            return True  # this machine
        if host not in self._home:
            self._home[host] = await asyncio.to_thread(at_home, host)
        return self._home[host]


def source_name(source: str, german: bool = False) -> str:
    return _CALLED[source][german] if source in _CALLED else connectors.called(source)


#: what makes a link or a picture in Markdown, and an address without its scheme
_LINKING = re.compile(
    r"!\[|\]\(|\]:|<[a-z/!?]|//|\bwww\.|[a-z0-9-]\.[a-z]{2,24}(?::\d+)?[/?#]\S", re.IGNORECASE
)
_AFTER = r"(?=[.,;:!?'\"*_)\]]*(?:\s|$))"


def stray_link(text: str, knows: Callable[[str], bool], private: bool) -> bool:
    """Whether ``text`` holds a picture, or a link that is not a known address written out. A
    picture loads as soon as somebody looks at the post, so none is taken. In a ``private`` post a
    known address may have nothing behind a ``#`` either, which the page there could read."""
    text = as_markdown(text)
    links = find_links(text)
    if any(not knows(url) or (private and "#" in url) for url in links):
        return True
    for url in sorted(links, key=len, reverse=True):
        text = re.sub(rf"(?:(?<!!)(\[[^\[\]]*\])\()?{re.escape(url)}{_AFTER}", r"\1 ", text)
    return bool(_LINKING.search(text)) or (private and bool(re.search(r"\S@\S+\.\w", text)))


__all__ = [
    "CLOSED",
    "ONLY_READS",
    "OneWay",
    "is_private",
    "offered",
    "place",
    "source_name",
    "stray_link",
]

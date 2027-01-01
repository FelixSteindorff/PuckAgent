"""What was said before, in this chat and in the others: found by its words, and read whole.

Older tool results go to the model shortened (nanomuse/agent/context.py); here it gets them back.
Which chats are there is for the server to say (nanomuse/server/chat_search.py); without one there
is only the conversation under way.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from nanomuse.schema import Message, RiskLevel, Role, ToolResult
from nanomuse.tools.base import BaseTool, CallAssessment, int_arg

#: characters around the words that were found
BEFORE, AROUND = 80, 400
#: characters of what stands beside a message that is read
BESIDE = 600


@dataclass(frozen=True)
class Said:
    """Something in a chat. ``who``: ``user``, ``assistant`` or the name of a tool."""

    id: str
    who: str
    text: str
    at: str = ""
    chat: str = ""
    title: str = ""


@dataclass
class Found:
    hits: list[Said]
    total: int = 0
    #: said along with them: chats that were left out, and why
    note: str = ""


class Chats(Protocol):
    async def find(self, query: str, limit: int) -> Found: ...

    async def around(self, id: str) -> list[Said]:
        """What has this id, and the messages before and after it; empty when there is none."""
        ...


def matches(said: Iterable[Said], query: str) -> list[Said]:
    """Those with every word of ``query``, or with most of them when none has all. Parts of words
    count, so "invoice" finds "invoices". In the order they came in."""
    words = list(dict.fromkeys(query.casefold().split()))
    if not words:
        return []
    found: list[list[Said]] = [[] for _ in words]
    for one in said:
        text = one.text.casefold()
        if n := sum(word in text for word in words):
            found[n - 1].append(one)
    return next((some for some in reversed(found) if some), [])


def earlier(said: list[Said]) -> list[Said]:
    """Without the newest question and what followed: it holds the words that are looked for and
    would stand in front of every answer."""
    return said[: next((i for i in reversed(range(len(said))) if said[i].who == "user"), None)]


def excerpt(text: str, query: str, before: int = BEFORE, around: int = AROUND) -> str:
    """The words around what was found, on one line."""
    low = text.casefold()
    at = min((i for word in query.casefold().split() if (i := low.find(word)) >= 0), default=0)
    start = max(0, at - before)
    line = " ".join(text[start : start + around].split())
    return ("…" if start else "") + line + ("…" if start + around < len(text) else "")


def of_messages(messages: list[Message]) -> list[Said]:
    """A transcript as the model has it. What has no id of its own is named by its place."""
    return [
        Said(
            id=(m.tool_call_id if m.role == Role.TOOL else None) or f"m{i}",
            who=(m.name or "tool") if m.role == Role.TOOL else m.role.value,
            text=m.content or "",
        )
        for i, m in enumerate(messages)
        if m.role != Role.SYSTEM and (m.content or "").strip()
    ]


class OneChat:
    """Without a server: the conversation under way."""

    def __init__(self, messages: Callable[[], list[Message]]) -> None:
        self.messages = messages

    async def find(self, query: str, limit: int) -> Found:
        hits = matches(reversed(earlier(of_messages(self.messages()))), query)
        return Found(hits[:limit], len(hits))

    async def around(self, id: str) -> list[Said]:
        return beside(of_messages(self.messages()), id)


def beside(said: list[Said], id: str) -> list[Said]:
    # from the end: a small model's server may give the same id twice
    at = next((i for i in range(len(said) - 1, -1, -1) if said[i].id == id), None)
    return [] if at is None else said[max(0, at - 2) : at + 3]


def _line(one: Said) -> str:
    where = " · ".join(part for part in (one.title, one.at[:16].replace("T", " "), one.who) if part)
    return f"[{one.id}] {where}"


class ChatsTool(BaseTool):
    name: str = "chats"
    description: str = (
        "What was said and done before, in this chat and the person's other chats, also what is "
        "out of your view by now. action=search finds messages by their words, newest first; "
        "action=read shows one of them whole by its id, with what stood around it, or a tool "
        "result that was shortened."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["search", "read"]},
            "query": {"type": "string", "description": "for search: words that occur in it"},
            "id": {"type": "string", "description": "for read"},
            "limit": {"type": "integer", "description": "for search, default 10"},
        },
        "required": ["action"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    chats: Any = None
    #: whether the id is something of the conversation under way, which holds it anyway
    here: Callable[[str], bool] = lambda _id: False
    #: whether this run may look into other chats
    others: Callable[[], bool] = lambda: False

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        reads = args.get("action") == "read"
        own = self.here(str(args.get("id") or "")) if reads else not self.others()
        a.reads_private_data = not own
        a.summary = f"chats: {args.get('id') if reads else args.get('query')}"[:120]
        return a

    async def execute(
        self, action: str = "", query: str = "", id: str = "", limit: int = 10, **_: Any
    ) -> ToolResult:
        if action == "read":
            found = await self.chats.around(str(id).strip())
            if not found:
                return ToolResult.fail(f"nothing with the id {id!r}; a search names the ids")
            parts = []
            for one in found:
                whole = one.id == str(id).strip()
                text = one.text if whole else one.text[:BESIDE]
                more = "" if whole or len(one.text) <= BESIDE else " …"
                if whole or one.who in ("user", "assistant"):
                    parts.append(f"{_line(one)}\n{text}{more}")
            return ToolResult(output="\n\n".join(parts))
        if action != "search" or not str(query).strip():
            return ToolResult.fail("action=search needs a query, action=read an id")
        result = await self.chats.find(str(query), int_arg(limit, 10, 1, 30))
        lines = [f"{_line(one)}\n{excerpt(one.text, str(query))}" for one in result.hits]
        if not lines:
            lines = ["Nothing found. Another word for it may be in there."]
        elif result.total > len(lines):
            lines.append(f"({result.total - len(lines)} more)")
        return ToolResult(output="\n\n".join(lines + ([result.note] if result.note else [])))


__all__ = [
    "Chats",
    "ChatsTool",
    "Found",
    "OneChat",
    "Said",
    "beside",
    "earlier",
    "excerpt",
    "matches",
    "of_messages",
]

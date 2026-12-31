"""Questions an MCP server asks in the middle of a call (protocol 2026-07-28, "form elicitation").

Google's servers, for one, do not send or share anything before somebody has said yes to their own
question. The call comes back with a form, the person answers, and the same call goes out again
with the answer. Puck shows such a question as an approval card, so only forms that come down to
yes or no are answered; for any other form the call ends and says so.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

#: asks the person: server, tool, the server's own words
Ask = Callable[[str, str, str], Awaitable[bool]]

ROUNDS = 5


class NotAForm(Exception):
    """The server wants to know something a yes or no does not answer."""


def _choices(field: dict[str, Any]) -> list[str]:
    named = [o.get("const") for o in field.get("oneOf") or [] if isinstance(o, dict)]
    return [str(v) for v in field.get("enum") or named if v is not None]


def _reading(schema: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """What to send for yes and for no (empty: decline). Where the server offers a yes for good
    as well, Puck never takes it."""
    fields = schema.get("properties") or {}
    if not fields:
        return {}, {}
    if len(fields) != 1:
        raise NotAForm("a form with several fields")
    name, field = next(iter(fields.items()))
    if field.get("type") == "boolean":
        return {name: True}, {name: False}
    offered = _choices(field)
    once = next((v for v in offered if v.upper() == "ALLOW_ONCE"), None)
    if once is None:
        raise NotAForm("a form that is not a yes or no")
    no = next((v for v in offered if v.upper() == "DENY_ONCE"), None)
    return {name: once}, {name: no} if no else {}


async def answer(request: Any, server: str, tool: str, ask: Ask) -> Any:
    """The person's answer to one question of the server."""
    from mcp.types import ElicitResult

    params: Any = getattr(request, "params", None)
    if getattr(request, "method", "") != "elicitation/create" or (
        getattr(params, "mode", "form") != "form"
    ):
        raise NotAForm("a question that is not a form")
    schema = params.requested_schema
    if hasattr(schema, "model_dump"):
        schema = schema.model_dump(by_alias=True, exclude_none=True)
    yes, no = _reading(schema)
    if await ask(server, tool, str(params.message)):
        return ElicitResult(action="accept", content=yes)
    return ElicitResult(action="accept", content=no) if no else ElicitResult(action="decline")


__all__ = ["ROUNDS", "Ask", "NotAForm", "answer"]

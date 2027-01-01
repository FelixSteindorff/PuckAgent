"""Pack request copies without changing saved history or splitting tool exchanges."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Iterator
from itertools import accumulate
from typing import Any

from nanomuse.llm.budget import BudgetExceeded, estimate_tokens
from nanomuse.logger import logger
from nanomuse.schema import Message, Role

#: characters of a tool result that are left before anything else has to go
SHORT = 1024
#: the steps of :func:`trimmed` where the settings name no number of messages
MOST = 80


def trimmed(messages: list[Message], most: int) -> list[Message]:
    """The messages with the long tool results of earlier turns cut. Those of the last two turns
    are whole. Where the cut ends moves when the beginning in :func:`newest` may move as well, so
    that a provider has to read anew once for both."""
    step = max(1, (most if most > 0 else MOST) // 4)
    settled = messages[: len(messages) // step * step]
    starts = [i for i, m in enumerate(settled) if m.meta.get("turn_start")]
    end = starts[-2] if len(starts) > 1 else 0
    return [
        shorten(m, SHORT) if i < end and len(m.content or "") > 2 * SHORT else m
        for i, m in enumerate(messages)
    ]


def newest(messages: list[Message], most: int) -> list[Message]:
    """The newest messages, at most ``most``. The beginning stays where it is until they are full
    again and then moves by a quarter, so that a provider can go on from what it has read. Where
    it is follows from the number of messages alone: the same after a restart."""
    if most <= 0 or len(messages) <= most:
        return list(messages)
    step = max(1, most // 4)
    return window(messages, lambda k: k * step, -((most - len(messages)) // step))


def window(messages: list[Message], mark: Callable[[int], int], k: int) -> list[Message]:
    """The messages from about the ``k``-th mark on. It looks at what stands before the mark
    three further on, which was there already when the beginning moved here."""
    at, following, far = (min(mark(k + n), len(messages)) for n in (0, 1, 3))
    # begin with a message of the person's if one is near, and never inside a tool exchange.
    # The prompt at the step limit is not one: it would come without the work it sums up.
    start = next(
        (
            i
            for i in range(at, following)
            if messages[i].role == Role.USER and not messages[i].meta.get("wrap_up")
        ),
        at,
    )
    while 0 < start < len(messages) and messages[start].role == Role.TOOL:
        start -= 1
    # a long turn begins before that: what was asked in it and in the one before stays
    kept = {id(m) for m in messages[start:]}
    asked = [m for m in requests(messages[:far], 2) if id(m) not in kept] if start else []
    return asked + messages[start:]


def requests(messages: list[Message], turns: int) -> list[Message]:
    """What was asked in the last ``turns`` turns."""
    starts = [i for i, m in enumerate(messages) if m.meta.get("turn_start")][-turns:]
    if not starts:
        # history saved before turns were marked: its last request
        return [m for m in messages if m.meta.get("user_request")][-1:]
    return [m for m in messages[starts[0] :] if m.meta.get("user_request")]


def windows(messages: list[Message], costs: list[int], room: int) -> Iterator[list[Message]]:
    """Ever shorter ones for a limit in tokens, the first that can fit in front. Their beginnings
    are a quarter of ``room`` apart and, as in :func:`newest`, stay while messages are added."""
    before = [0, *accumulate(costs)]
    step = max(1, room // 4)
    k = max(1, -((room - before[-1]) // step))
    while (at := bisect_left(before, k * step)) < len(messages):
        yield window(messages, lambda n: bisect_left(before, n * step), k)
        k = max(k + 1, before[at] // step)  # past a message longer than a step


def shorten(message: Message, output_chars: int, note: bool = True) -> Message:
    """Tool output is untrusted data, not an instruction. Keep a labelled head and tail.
    System and user text and function arguments are never cut to make a request fit."""
    content = message.content or ""
    if message.role != Role.TOOL or len(content) <= output_chars:
        return message
    way = (
        f"\n[This is shortened. `chats` action=read id={message.tool_call_id} gives the rest]\n"
        if note
        else "\n[…]\n"
    )
    shortened = content[: output_chars // 2] + way + content[-output_chars // 2 :]
    return message.model_copy(update={"content": shortened})


def fits(messages: list[Message], tools: list[dict[str, Any]] | None, limit: int) -> bool:
    """Whether they fit without one of them going, with their tool results shortened if need be."""
    return estimate_tokens([shorten(m, SHORT) for m in messages], tools) <= limit


def fit_context(
    messages: list[Message],
    tools: list[dict[str, Any]] | None,
    limit: int,
    protected: list[Message],
) -> list[Message]:
    """All that fits: tool results are shortened first, then the oldest exchanges go."""
    if not limit:
        return messages
    groups: list[list[Message]] = []
    for message in messages:
        if message.role == Role.TOOL and groups and groups[-1][0].tool_calls:
            groups[-1].append(message)
        else:
            groups.append([message])
    pinned = {m.meta.get("request_id", id(m)) for m in protected}

    def flatten() -> list[Message]:
        return [m for group in groups for m in group]

    for output_chars in (4096, SHORT, 256):
        if estimate_tokens(flatten(), tools) <= limit:
            return flatten()
        for i, group in enumerate(groups):
            groups[i] = [shorten(m, output_chars) for m in group]
            for old, new in zip(group, groups[i], strict=True):
                if new is not old:
                    logger.info(
                        "Context budget shortened tool result {}: {} -> {} characters",
                        old.tool_call_id or "unknown",
                        len(old.content or ""),
                        len(new.content or ""),
                    )
    while estimate_tokens(flatten(), tools) > limit:
        removable = next(
            (
                i
                for i, group in enumerate(groups[:-1])
                if group[0].role != Role.SYSTEM
                and not any(m.meta.get("request_id", id(m)) in pinned for m in group)
            ),
            None,
        )
        if removable is None:
            raise BudgetExceeded("context")
        del groups[removable]
    return flatten()

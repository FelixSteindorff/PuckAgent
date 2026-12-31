"""Work that goes on in a conversation of its own, and comes back.

The rules of the Sentinel go by what a conversation has read and what the person said in it. Work
handed over to a new one starts with the same, or handing it over would be a way around them; and
what it read counts here once its result is here.
"""

from __future__ import annotations

from collections import deque

from nanomuse.sentinel.gate import Sentinel, TaskContext


def _what_was_read(sentinel: Sentinel, source: str, target: str) -> None:
    for known in (sentinel._tainted, sentinel._foreign):
        if source in known:
            known.add(target)
    for part in ("", "\0read", "\0wrote"):
        sentinel.links.copy(source + part, target + part)
    for calls in (sentinel._sensitive_calls, sentinel._sensitive_unknown_calls):
        if source in calls:
            calls.setdefault(target, set()).update(calls[source])


def hand_over(sentinel: Sentinel, task: TaskContext, conversation: str, new_task: str) -> None:
    """``new_task`` in ``conversation`` carries on ``task``: with the same answers, the same words
    of the person and the same things read."""
    source = task.conversation_id
    _what_was_read(sentinel, source, conversation)
    if source in sentinel._said:
        sentinel._said[conversation] = deque(sentinel._said[source], maxlen=20)
    if source in sentinel._last_said:
        sentinel._last_said[conversation] = sentinel._last_said[source]
    sentinel.grants.carry_over(task.id, new_task)
    if task.id in sentinel._declined:
        sentinel._declined[new_task] = set(sentinel._declined[task.id])
    if task.id in sentinel._opened:
        sentinel._opened[new_task] = sentinel._opened[task.id]


def bring_back(sentinel: Sentinel, conversation: str, target: str) -> None:
    """The result of the work is told in ``target``."""
    _what_was_read(sentinel, conversation, target)


__all__ = ["bring_back", "hand_over"]

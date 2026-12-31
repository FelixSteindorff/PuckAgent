"""The window onto a long conversation stays where it is and moves in large steps, so that a
provider can go on from what it has read (nanomuse/agent/context.py)."""

from __future__ import annotations

from typing import Any

import pytest

from nanomuse.agent.calling import Calling
from nanomuse.agent.context import newest
from nanomuse.config import Settings
from nanomuse.llm.budget import estimate_tokens
from nanomuse.schema import LLMResponse, Message, Role
from tests.noted import words
from tests.test_agent import make_agent, tc
from tests.test_notes import minutes, wire  # noqa: F401


def moves(calls: list[dict[str, Any]]) -> list[int]:
    """The requests that do not begin with the whole one before."""
    pairs = enumerate(zip(calls, calls[1:], strict=False), 1)
    return [i for i, (a, b) in pairs if wire(b)[: len(wire(a))] != wire(a)]


def whole_exchanges(messages: list[Message]) -> bool:
    calls = [c.id for m in messages for c in m.tool_calls or []]
    return calls == [m.tool_call_id for m in messages if m.role == Role.TOOL]


def script(turns: int, steps: int = 1, **args: Any) -> list[LLMResponse]:
    out = []
    for i in range(turns):
        out += [LLMResponse(tool_calls=[tc("add", a=i, b=b, **args)]) for b in range(steps)]
        out.append(LLMResponse(content=f"r{i}"))
    return out


def test_eighty_become_about_sixty_and_grow_again() -> None:
    history: list[Message] = []
    sizes, first, moved = [], None, 0
    for i in range(200):
        for message in (Message.user(f"u{i}"), Message.assistant(f"a{i}")):
            history.append(message)
            view = newest(history, 80)
            sizes.append(len(view))
            assert view[-1] is message and (len(history) > 80 or view == history)
            assert view[0].role == Role.USER
            moved += first is not None and view[0] is not first
            first = view[0]
    assert max(sizes) == 80 and min(sizes[80:]) == 61
    assert moved == 16  # 320 messages after the first 80, twenty at a time
    assert newest(history, 0) == history


@pytest.mark.usefixtures("minutes")
@pytest.mark.parametrize("on_call", [False, True])
@pytest.mark.parametrize("steps", [1, 13])
async def test_between_two_moves_every_request_begins_with_the_one_before(
    settings: Settings, on_call: bool, steps: int
) -> None:
    """In short turns and in long ones that fill the window by themselves, after a restart too,
    with what the messages out of view said still in the first note."""
    settings.agent.max_steps = 30
    turns = 200 // (2 * steps + 2)
    agent, llm, _, memory, goals = make_agent(settings, script(turns, steps))
    agent.session_file = settings.data_dir / "sessions" / "w.json"
    memory.add("The parrot is called Kiwi")
    goals.create("Learn piano", steps=["Find a teacher"])
    call = Calling("") if on_call else None
    for i in range(turns):
        if i % 3 == 2:
            agent.load_session(agent.session_file)
        await agent.run(f"parrot question {i}", call=call)
        asked = [words(m) for m in llm.calls[-1]["messages"] if m.role == Role.USER]
        assert f"parrot question {i}" in asked
        assert i == 0 or f"parrot question {i - 1}" in asked
    views = [c["messages"] for c in llm.calls]
    assert all(whole_exchanges(v) for v in views)
    assert max(map(len, views)) <= 80 + 1 + (2 if steps > 1 else 0)
    total = len(agent.messages)
    assert len(moves(llm.calls)) == -((80 - total) // 20) - (total - 80 == 0)
    assert all("Learn piano" in str([m.content for m in v]) for v in views)


@pytest.mark.usefixtures("minutes")
@pytest.mark.parametrize("most", [80, 400])
async def test_a_limit_in_tokens_moves_in_large_steps_too(settings: Settings, most: int) -> None:
    agent, llm, *_ = make_agent(settings, script(60))
    base = estimate_tokens([Message.system(agent.build_system_prompt())], agent.tools.to_params())
    settings.agent.max_context_tokens = limit = base + 3000
    settings.agent.max_context_messages = most
    for i in range(60):
        await agent.run(f"question {i} " + "word " * 40)
    sizes = [estimate_tokens(c["messages"], c["tools"]) for c in llm.calls]
    assert max(sizes) <= limit and min(sizes[60:]) > base + 1500
    assert all(whole_exchanges(c["messages"]) for c in llm.calls)
    # with the limit in messages near by, both move it
    assert 3 < len(moves(llm.calls)) < len(llm.calls) // (4 if most == 80 else 6)

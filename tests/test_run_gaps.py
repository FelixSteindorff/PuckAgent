"""Runs that meet: a person beside a routine, a client that cannot be opened, a model that is
changed while something still works with it."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from test_late_reminders import Gated, idle, said, service
from test_scheduler import fired, make_due, until

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import Function, LLMResponse, ToolCall
from nanomuse.server.service import MAIN_THREAD


def step(name: str, text: str = "", **args: Any) -> LLMResponse:
    call = ToolCall(id=f"c_{name}", function=Function(name=name, arguments=json.dumps(args)))
    return LLMResponse(content=text, tool_calls=[call])


def finals(svc: Any) -> list[dict[str, Any]]:
    events = svc.threads[MAIN_THREAD].timeline.events
    return [e for e in events if e["type"] == "assistant"]


@pytest.mark.parametrize("where", ["final", "terminate", "step"])
async def test_a_quiet_routine_answers_what_the_person_asked_beside_it(
    settings: Settings, monkeypatch: Any, where: str
) -> None:
    llm, answer = Gated(), "Dein Termin ist um drei."
    last = {
        "final": [LLMResponse(content=f"[quiet] {answer}")],
        "terminate": [step("terminate", status="success", summary=f"[quiet] {answer}")],
        "step": [
            step("nope", answer),
            step("terminate", status="success", summary="[quiet]"),
        ],
    }[where]
    llm.script = [step("nope"), *last]
    svc = service(settings, llm, monkeypatch)
    told: list[str] = []
    monkeypatch.setattr(svc, "_tell_windows", lambda _t, text, failed=False: told.append(text))
    make_due(svc, "Aufräumen", kind="task")
    svc._run_due_reminders()
    assert await until(lambda: llm.asked)
    svc.send(MAIN_THREAD, "Wann ist mein Termin?")
    llm.gate.set()
    assert await until(lambda: told and idle(svc))
    assert told == [answer] and not svc.pushed, "the routine itself has nothing to say"
    [event] = [e for e in finals(svc) if e["text"] == answer]
    assert not event.get("quiet") and event["final"] and event["in_feed"] is False
    await svc.stop()


async def test_a_quiet_routine_alone_stays_quiet(settings: Settings, monkeypatch: Any) -> None:
    svc = service(settings, MockLLM([LLMResponse(content="[quiet] Nichts neu.")]), monkeypatch)
    told: list[str] = []
    monkeypatch.setattr(svc, "_tell_windows", lambda _t, text, failed=False: told.append(text))
    make_due(svc, "Aufräumen", kind="task")
    svc._run_due_reminders()
    assert await until(lambda: said(svc) and idle(svc))
    assert finals(svc)[0]["quiet"] is True and not told and not svc.pushed
    await svc.stop()


async def test_a_routine_with_news_is_told_once(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated()
    llm.script = [step("nope"), LLMResponse(content="Es regnet. Dein Termin ist um drei.")]
    svc = service(settings, llm, monkeypatch)
    told: list[str] = []
    monkeypatch.setattr(svc, "_tell_windows", lambda _t, text, failed=False: told.append(text))
    make_due(svc, "Wetter", kind="task")
    svc._run_due_reminders()
    assert await until(lambda: llm.asked)
    svc.send(MAIN_THREAD, "Wann ist mein Termin?")
    llm.gate.set()
    assert await until(lambda: svc.pushed and idle(svc))
    assert svc.pushed == ["Es regnet. Dein Termin ist um drei."] and not told
    await svc.stop()


async def test_a_client_that_cannot_be_opened(settings: Settings, monkeypatch: Any) -> None:
    """The run fails and says so; the chat is free again and the reminder is said."""
    svc = service(settings, MockLLM([LLMResponse(content="Hier.")]), monkeypatch)

    def broken() -> Any:
        raise ValueError("no key")

    monkeypatch.setattr(svc, "background_llm", broken)
    item = make_due(svc, "Tabletten nehmen")
    svc._run_due_reminders()
    assert await until(lambda: svc.pushed == ["Tabletten nehmen"])
    assert await until(lambda: idle(svc)) and fired(svc, item) == 1
    monkeypatch.setattr(svc.chat_models, "client", lambda *_a, **_k: broken())
    svc.send(MAIN_THREAD, "Hallo")
    events = svc.threads[MAIN_THREAD].timeline.events
    assert await until(
        lambda: sum(e["type"] == "notice" and e.get("level") == "error" for e in events) == 2
    )
    assert await until(lambda: idle(svc))
    monkeypatch.undo()
    svc.send(MAIN_THREAD, "Und jetzt?")
    assert await until(lambda: said(svc)[-1] == "Hier.")
    await svc.stop()


async def test_two_routines_with_the_same_words(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated("Ja.", "eins", "zwei")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Moment")
    assert await until(lambda: llm.asked)
    for _ in range(2):
        make_due(svc, "Aufräumen", kind="task")
    svc._run_due_reminders()
    llm.gate.set()
    assert await until(lambda: len(said(svc)) == 3 and idle(svc))
    assert [e.get("about") for e in finals(svc)[1:]] == ["Routine: Aufräumen"] * 2
    await svc.stop()


class Closing(Gated):
    closed = False

    async def close(self) -> None:
        self.closed = True


async def test_a_replaced_model_stays_open_while_something_works_with_it(
    settings: Settings, monkeypatch: Any
) -> None:
    svc = service(settings, MockLLM([]), monkeypatch)
    old = svc._background_llm = Closing("[]")

    async def work() -> None:
        with svc.borrowed_llm() as llm, svc.borrowed_llm():
            await llm.ask_complete([], tools=None)

    task = asyncio.create_task(work())
    assert await until(lambda: old.asked)
    svc.swap_background_llm()
    await asyncio.sleep(0.05)
    assert not old.closed
    old.gate.set()
    await task
    assert await until(lambda: old.closed) and not svc._borrowed
    # one that nothing works with is closed at once
    idle_one = svc._background_llm = Closing()
    svc.swap_background_llm()
    assert await until(lambda: idle_one.closed)
    await svc.stop()


async def test_the_chat_model_is_not_closed_under_background_work(
    settings: Settings, monkeypatch: Any
) -> None:
    """Without a background model of its own the background works with the chat's."""
    old = Closing("[]")
    svc = service(settings, old, monkeypatch)
    monkeypatch.setattr(svc.app, "make_llm", lambda *_a: MockLLM([]))
    with svc.borrowed_llm() as llm:
        assert llm is old
        svc.connections._swap_llm()
        await asyncio.sleep(0.05)
        assert svc.app.llm is not old and not old.closed
    assert await until(lambda: old.closed)
    await svc.stop()

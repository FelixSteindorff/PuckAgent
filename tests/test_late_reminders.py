"""A reminder that no run can bring in time is said by Puck itself, once."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from test_scheduler import fired, make_due, until

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import LLMResponse
from nanomuse.server.service import MAIN_THREAD, MuseService

WORDS = "Tabletten nehmen"


class Gated(MockLLM):
    """Waits at every request until it is let go."""

    def __init__(self, *replies: str) -> None:
        super().__init__([LLMResponse(content=r) for r in replies])
        self.gate, self.asked = asyncio.Event(), 0

    async def ask(self, *args: Any, **kwargs: Any) -> LLMResponse:
        self.asked += 1
        await self.gate.wait()
        return await super().ask(*args, **kwargs)


class Down(MockLLM):
    async def ask(self, *args: Any, **kwargs: Any) -> LLMResponse:
        raise RuntimeError("model down")


@pytest.fixture
def soon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nanomuse.server.service.REMINDER_WAIT_S", 0.05)
    monkeypatch.setattr("nanomuse.server.service.REMINDER_RUN_S", 0.05)


def service(settings: Settings, llm: MockLLM, monkeypatch: pytest.MonkeyPatch) -> Any:
    svc: Any = MuseService(settings, llm)
    svc.pushed = []
    monkeypatch.setattr(type(svc.push), "reachable", property(lambda self: True))
    monkeypatch.setattr(svc.push, "notify", lambda *a, **k: svc.pushed.append(a[1]))
    return svc


def said(svc: MuseService, thread: str = MAIN_THREAD) -> list[str]:
    return [e["text"] for e in svc.threads[thread].timeline.events if e["type"] == "assistant"]


def idle(svc: MuseService, thread: str = MAIN_THREAD) -> bool:
    chat = svc.threads[thread]
    return not chat.busy and chat.inbox.empty()


async def test_behind_a_long_run(settings: Settings, monkeypatch: Any, soon: None) -> None:
    llm = Gated("Fertig.", "Gern.")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Räum die Dateien auf")
    assert await until(lambda: llm.asked)
    item = make_due(svc, WORDS)
    svc._run_due_reminders()
    assert await until(lambda: svc.pushed == [WORDS])
    assert said(svc) == [WORDS] and fired(svc, item) == 1
    svc._run_due_reminders()
    llm.gate.set()
    assert await until(lambda: idle(svc))
    assert said(svc) == [WORDS, "Fertig."] and svc.pushed == [WORDS] and llm.asked == 1
    # the next run knows of it, and it does not stand between a call and its result
    svc.send(MAIN_THREAD, "Danke")
    assert await until(lambda: llm.asked == 2 and idle(svc))
    seen = [m.content or "" for m in llm.calls[-1]["messages"]]
    assert sum(WORDS in text for text in seen) == 1 and seen[-2].endswith(WORDS)
    await svc.stop()


async def test_a_short_wait_leaves_it_to_the_model(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated("Fertig.", "Denk an deine Tabletten.")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Kurz")
    assert await until(lambda: llm.asked)
    make_due(svc, WORDS)
    svc._run_due_reminders()
    llm.gate.set()
    assert await until(lambda: len(said(svc)) == 2 and idle(svc))
    assert said(svc)[-1] == "Denk an deine Tabletten." and len(svc.pushed) == 1
    assert not svc._reminder_timers
    await svc.stop()


async def test_the_model_is_down(settings: Settings, monkeypatch: Any) -> None:
    svc = service(settings, Down([]), monkeypatch)
    item = make_due(svc, WORDS)
    svc._run_due_reminders()
    assert await until(lambda: svc.pushed)
    assert await until(lambda: idle(svc))
    assert svc.pushed == [WORDS] and said(svc) == [WORDS] and fired(svc, item) == 1
    await svc.stop()


async def test_the_model_says_nothing(settings: Settings, monkeypatch: Any) -> None:
    svc = service(settings, MockLLM([LLMResponse(content="")] * 2), monkeypatch)
    make_due(svc, WORDS)
    svc._run_due_reminders()
    assert await until(lambda: svc.pushed and idle(svc))
    assert svc.pushed == [WORDS] and said(svc)[-1] == WORDS
    await svc.stop()


async def test_a_reminder_is_never_quiet(settings: Settings, monkeypatch: Any) -> None:
    svc = service(settings, MockLLM([LLMResponse(content="[quiet] Tabletten!")]), monkeypatch)
    make_due(svc, WORDS)
    svc._run_due_reminders()
    assert await until(lambda: svc.pushed and idle(svc))
    assert svc.pushed == ["Tabletten!"]
    await svc.stop()


async def test_the_model_takes_too_long(settings: Settings, monkeypatch: Any, soon: None) -> None:
    llm = Gated("Denk an deine Tabletten.", "Hallo.")
    svc = service(settings, llm, monkeypatch)
    item = make_due(svc, WORDS)
    svc._run_due_reminders()
    assert await until(lambda: svc.pushed)
    assert await until(lambda: idle(svc))
    llm.gate.set()
    svc.send(MAIN_THREAD, "Hallo")
    assert await until(lambda: len(said(svc)) == 2 and idle(svc))
    assert said(svc)[0] == WORDS and svc.pushed == [WORDS] and fired(svc, item) == 1
    await svc.stop()


async def test_a_routine_waits_for_its_run(
    settings: Settings, monkeypatch: Any, soon: None
) -> None:
    llm = Gated("Fertig.", "Sonnig.")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Lange Arbeit")
    assert await until(lambda: llm.asked)
    make_due(svc, "Wetter holen", kind="task")
    svc._run_due_reminders()
    await asyncio.sleep(0.2)
    assert not said(svc)
    llm.gate.set()
    assert await until(lambda: said(svc) == ["Fertig.", "Sonnig."])
    await svc.stop()


async def test_at_the_very_moment_its_run_begins(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated("Denk an deine Tabletten.")
    llm.gate.set()
    svc = service(settings, llm, monkeypatch)
    make_due(svc, WORDS)
    svc._run_due_reminders()
    [delivery] = svc.deliveries.pending()
    # the worker exists and has not taken it yet
    svc._late_reminder(delivery.id, False)
    assert await until(lambda: idle(svc))
    await asyncio.sleep(0.05)
    assert said(svc) == [WORDS] and svc.pushed == [WORDS] and not llm.asked
    # and the other way round: the model has had its say
    make_due(svc, WORDS)
    svc._run_due_reminders()
    assert await until(lambda: len(said(svc)) == 2)
    [later] = [d for d in [svc.deliveries.get(k) for k in svc._active_deliveries] if d] or [None]
    if later is not None:
        svc._late_reminder(later.id, True)
    assert await until(lambda: idle(svc))
    assert len(said(svc)) == 2 and len(svc.pushed) == 2
    await svc.stop()


async def test_called_off_while_it_waits(settings: Settings, monkeypatch: Any, soon: None) -> None:
    llm = Gated("Fertig.")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Lange Arbeit")
    assert await until(lambda: llm.asked)
    item = make_due(svc, WORDS)
    svc._run_due_reminders()
    svc.app.reminders.cancel(item)
    await asyncio.sleep(0.2)
    llm.gate.set()
    assert await until(lambda: idle(svc) and said(svc))
    assert said(svc) == ["Fertig."] and not svc.deliveries.pending()
    await svc.stop()


async def test_stop_keeps_it(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated("Denk an deine Tabletten.")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Lange Arbeit")
    assert await until(lambda: llm.asked)
    item = make_due(svc, WORDS)
    svc._run_due_reminders()
    svc.send(MAIN_THREAD, "Und noch etwas")
    svc.stop_thread(MAIN_THREAD)
    llm.gate.set()
    assert await until(lambda: fired(svc, item) == 1 and idle(svc))
    assert said(svc) == ["Denk an deine Tabletten."] and llm.asked == 2
    await svc.stop()


@pytest.mark.parametrize("under_way", [False, True])
async def test_its_chat_is_deleted(settings: Settings, monkeypatch: Any, under_way: bool) -> None:
    llm = Gated("Denk an deine Tabletten.")
    svc = service(settings, llm, monkeypatch)
    side = svc.create_thread("Seite").id
    if not under_way:
        svc.send(side, "Lange Arbeit")
        assert await until(lambda: llm.asked)
    item = make_due(svc, WORDS, thread=side)
    svc._run_due_reminders()
    assert await until(lambda: llm.asked)
    svc.delete_thread(side)
    llm.gate.set()
    assert await until(lambda: fired(svc, item) == 1 and idle(svc))
    assert said(svc) == ["Denk an deine Tabletten."] and len(svc.pushed) == 1
    await svc.stop()


async def test_a_routine_in_a_deleted_chat_is_over(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated("Fertig.")
    svc = service(settings, llm, monkeypatch)
    side = svc.create_thread("Seite").id
    make_due(svc, "Aufräumen", kind="task", thread=side)
    svc._run_due_reminders()
    assert await until(lambda: llm.asked)
    svc.delete_thread(side)
    await asyncio.sleep(0.05)
    assert not svc.deliveries.pending() and not said(svc)
    await svc.stop()


@pytest.mark.parametrize("acknowledged", [True, False])
async def test_a_restart_in_between(
    settings: Settings, monkeypatch: Any, soon: None, acknowledged: bool, tmp_path: Path
) -> None:
    """The process ends right after the words are in the chat: before or after the outbox has
    it, and before the model's history does."""
    llm = Gated("nie")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Lange Arbeit")
    assert await until(lambda: llm.asked)
    if not acknowledged:
        monkeypatch.setattr(svc, "_complete_delivery", lambda *_a, **_k: None)
    make_due(svc, WORDS)
    svc._run_due_reminders()
    assert await until(lambda: svc.pushed)
    # a crash: nothing is wound down, and the files are what they are
    monkeypatch.setattr("nanomuse.server.service._is_shadow_host_alive", lambda _host: False)
    again = service(settings, MockLLM([LLMResponse(content="Gern.")]), monkeypatch)
    again._recover_deliveries()
    await asyncio.sleep(0.1)
    assert not again.deliveries.pending() and not again.pushed
    assert said(again) == [WORDS] and again.threads[MAIN_THREAD].inbox.empty()
    history = [m.content or "" for m in again.threads[MAIN_THREAD].agent.messages]
    assert sum(text.endswith(WORDS) for text in history) == 1
    again._recover_told()
    assert len(again.threads[MAIN_THREAD].agent.messages) == len(history)
    await again.stop()
    svc.threads[MAIN_THREAD].worker.cancel()


async def test_a_restart_while_it_waits(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated("nie")
    svc = service(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Lange Arbeit")
    assert await until(lambda: llm.asked)
    item = make_due(svc, WORDS)
    svc._run_due_reminders()
    await svc.stop()
    again = service(settings, MockLLM([LLMResponse(content="Tabletten!")]), monkeypatch)
    again._recover_deliveries()
    assert await until(lambda: fired(again, item) == 1 and idle(again))
    assert again.pushed == ["Tabletten!"]
    await again.stop()

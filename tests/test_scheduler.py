"""What is due comes within half a minute, whatever else is going on."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import LLMResponse, Message
from nanomuse.server.service import MuseService
from nanomuse.server.side_work import SideWork, while_it_moves


async def until(check: Callable[[], Any], seconds: float = 3) -> Any:
    end = time.monotonic() + seconds
    while not (found := check()) and time.monotonic() < end:
        await asyncio.sleep(0.01)
    return found


def make_due(svc: MuseService, text: str = "Tabletten nehmen", **more: Any) -> str:
    item = svc.app.reminders.create(text, at="2099-01-01 10:00", **more)
    past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat(timespec="seconds")
    svc.app.reminders._conn.execute("UPDATE reminders SET next_at=? WHERE id=?", (past, item.id))
    svc.app.reminders._conn.commit()
    return item.id


def fired(svc: MuseService, item: str) -> int:
    found = svc.app.reminders.get(item)
    return found.fired if found else -1


SLOW = ["_refresh_calendar", "_count_phones", "_run_feed_routine", "_run_ideas"]
QUICK = ["_run_due_check_ins", "_prune_fired", "_announce_wake", "_run_event_triggers"]


@pytest.mark.parametrize("part", SLOW)
async def test_a_part_that_hangs(settings: Settings, monkeypatch: Any, part: str) -> None:
    begun = []

    async def hangs(self: MuseService) -> None:
        begun.append(1)
        await asyncio.sleep(3600)

    monkeypatch.setattr(MuseService, part, hangs)
    monkeypatch.setattr(MuseService, "ideas_due", lambda self: True)
    svc = MuseService(settings, MockLLM([LLMResponse(content="Denk an die Tabletten.")] * 3))
    await svc.start()
    assert await until(lambda: begun)
    for _ in range(3):
        item = make_due(svc)
        svc.wake()
        assert await until(lambda item=item: fired(svc, item) == 1)
    assert len(begun) == 1, "what is still at work is not begun a second time"
    before = time.monotonic()
    await svc.stop()
    assert time.monotonic() - before < 3


@pytest.mark.parametrize("part", [*SLOW, *QUICK])
async def test_a_part_that_fails(settings: Settings, monkeypatch: Any, part: str) -> None:
    def fails(self: MuseService) -> None:
        raise RuntimeError("no")

    monkeypatch.setattr(MuseService, part, fails)
    monkeypatch.setattr(MuseService, "ideas_due", lambda self: True)
    svc = MuseService(settings, MockLLM([LLMResponse(content="Denk an die Tabletten.")]))
    looks: list[int] = []
    monkeypatch.setattr(svc.models_page, "tick", lambda: looks.append(1))
    await svc.start()
    assert await until(lambda: looks), "the parts after it have their turn"
    item = make_due(svc)
    svc.wake()
    assert await until(lambda: fired(svc, item) == 1)
    await svc.stop()


async def test_one_reminder_that_fails_keeps_no_other_waiting(
    settings: Settings, monkeypatch: Any
) -> None:
    svc = MuseService(settings, MockLLM([LLMResponse(content="Denk daran.")]))
    bad, good = make_due(svc, "eins"), make_due(svc, "zwei")
    real = svc.fire_reminder

    def fire(item: str) -> Any:
        if item == bad:
            raise RuntimeError("disk")
        return real(item)

    monkeypatch.setattr(svc, "fire_reminder", fire)
    svc._run_due_reminders()
    assert await until(lambda: fired(svc, good) == 1)
    await svc.stop()


async def test_the_goal_pass_waits_for_the_model_and_is_not_lost(settings: Settings) -> None:
    svc = MuseService(settings, MockLLM([LLMResponse(content="[quiet]")]))
    goal = svc.app.goals.create("Garten", steps=["Säen"])
    gate = asyncio.Event()

    async def writes() -> None:
        await gate.wait()

    svc.side.start("model", writes)
    svc.next_goal_pass_at = datetime.now(UTC) - timedelta(seconds=1)
    svc._run_goal_pass()
    assert svc.next_goal_pass_at < datetime.now(UTC) and not svc.deliveries.pending()
    gate.set()
    assert await until(lambda: not svc.side.busy("model"))
    svc._run_goal_pass()
    assert [d.source_id for d in svc.deliveries.pending()] == [goal.id]
    assert svc.next_goal_pass_at > datetime.now(UTC)
    await svc.stop()


async def test_an_event_trigger_uses_the_last_calendar_when_a_new_one_does_not_come(
    settings: Settings, monkeypatch: Any
) -> None:
    svc = MuseService(settings, MockLLM([]))
    looked: list[int] = []

    async def hangs() -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(svc, "_refresh_calendar", hangs)
    monkeypatch.setattr(svc, "_run_event_triggers", lambda: looked.append(1))
    svc._look_outside()
    await asyncio.sleep(0.05)
    assert not looked, "a meeting may have been cancelled since"
    monkeypatch.setattr("nanomuse.server.service.CALENDAR_WAIT_S", 0.01)
    svc._look_outside()
    assert looked
    await svc.stop()


async def test_side_work_gives_up_and_begins_again() -> None:
    side, begun = SideWork(), []

    async def hangs() -> None:
        begun.append(1)
        await asyncio.sleep(3600)

    assert side.start("a", hangs, 0.05) and not side.start("a", hangs, 0.05)
    assert await until(lambda: not side.busy("a"))
    assert side.start("a", hangs, 0.05)
    await asyncio.sleep(0)
    assert len(begun) == 2 and len(side.stop()) == 1


async def test_slow_is_not_stuck() -> None:
    """Many requests of a slow model take longer in all than one may; only silence ends it."""

    class Slow(MockLLM):
        async def ask(self, *args: Any, **kwargs: Any) -> LLMResponse:
            await asyncio.sleep(0.05)
            return await super().ask(*args, **kwargs)

    llm = Slow([LLMResponse(content="ok")] * 8)

    async def long() -> None:
        for _ in range(8):
            await llm.ask_complete([Message.user("x")])

    began = time.monotonic()
    await while_it_moves(long(), still=0.2)
    assert time.monotonic() - began > 0.35

    ended: list[str] = []

    async def stuck() -> None:
        try:
            await asyncio.sleep(3600)
        finally:
            ended.append("cleaned up")

    with pytest.raises(TimeoutError):
        await while_it_moves(stuck(), still=0.05)
    assert ended == ["cleaned up"]
    with pytest.raises(ValueError):
        await while_it_moves(fails(), still=1)


async def fails() -> None:
    raise ValueError("no")


async def test_the_limit_outlasts_every_repetition(settings: Settings) -> None:
    svc = MuseService(settings, MockLLM([]))
    llm = settings.llm
    assert svc._still_limit() >= llm.timeout * (llm.max_retries + 1)
    llm.timeout = 1200.0
    assert svc._still_limit() > 1200 * (llm.max_retries + 1)
    await svc.stop()

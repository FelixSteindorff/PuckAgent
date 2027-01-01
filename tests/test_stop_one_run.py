"""Stop on the card of one task ends that run and no other."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import LLMResponse
from nanomuse.server.ask_note import Refused
from nanomuse.server.service import MuseService
from tests.noted import words


class Held(MockLLM):
    """Each answer waits until it is let go."""

    def __init__(self) -> None:
        super().__init__([])
        self.asked: list[str] = []
        self.go = asyncio.Event()

    async def ask(self, *args: Any, **kwargs: Any) -> LLMResponse:
        messages = kwargs.get("messages") or args[0]
        self.asked.append([words(m) for m in messages if m.role.value == "user"][-1])
        await self.go.wait()
        return LLMResponse(content="Done")


async def until(true: Callable[[], Any]) -> None:
    async with asyncio.timeout(3):
        while not true():
            await asyncio.sleep(0.005)


def running(svc: MuseService) -> list[dict[str, Any]]:
    return list(svc.rooms.view()["tasks"]["running"])


def stop(svc: MuseService, row: dict[str, Any]) -> None:
    svc.shared_plan.apply({"op": "task_stop", "thread": row["thread"], "at": row["at"]})


async def test_an_outdated_card_leaves_the_newer_run_and_what_waits_alone(
    settings: Settings,
) -> None:
    llm = Held()
    svc = MuseService(settings, llm)
    thread = svc.create_thread()
    svc.send(thread.id, "First")
    await until(lambda: llm.asked == ["First"])
    (old,) = running(svc)
    llm.go.set()
    await until(lambda: not thread.busy)
    llm.go.clear()

    with pytest.raises(Refused) as over:  # nothing runs at all
        stop(svc, old)
    assert over.value.facts["reason"] == "over"

    await asyncio.sleep(0.002)  # a run begins in another millisecond
    svc.send(thread.id, "Second")
    await until(lambda: llm.asked == ["First", "Second"])
    thread.inbox.put_nowait("Waiting")
    with pytest.raises(Refused):
        stop(svc, old)
    assert thread.busy and not thread.stopping and thread.inbox.qsize() == 1
    llm.go.set()
    await until(lambda: not thread.busy)
    assert "Stopped." not in [e.get("text") for e in thread.timeline.events]
    await svc.stop()


async def test_the_run_of_the_card_ends_and_the_next_message_has_its_turn(
    settings: Settings,
) -> None:
    llm = Held()
    svc = MuseService(settings, llm)
    thread = svc.create_thread()
    earlier = svc.ui.emit({"type": "approval", "status": "pending", "thread": thread.id})
    await asyncio.sleep(0.002)
    svc.send(thread.id, "First")
    await until(lambda: llm.asked == ["First"])
    own = svc.ui.emit({"type": "approval", "status": "pending", "thread": thread.id})
    svc.send(thread.id, "Second")
    (row,) = running(svc)
    stop(svc, row)
    stop(svc, row)  # pressed twice while it ends: still the same run
    await until(lambda: llm.asked == ["First", "Second"])
    # its own question closes with it, the one from before stays
    assert (thread.timeline.get(own["id"]) or {})["status"] == "expired"
    assert (thread.timeline.get(earlier["id"]) or {})["status"] == "pending"
    with pytest.raises(Refused):
        stop(svc, row)
    assert thread.busy and not thread.stopping
    llm.go.set()
    await until(lambda: not thread.busy)
    await svc.stop()


async def test_without_the_time_of_the_run_it_stops_what_runs_as_before(
    settings: Settings,
) -> None:
    llm = Held()
    svc = MuseService(settings, llm)
    thread = svc.create_thread()
    svc.send(thread.id, "First")
    await until(lambda: llm.asked == ["First"])
    svc.send(thread.id, "Second")
    svc.shared_plan.apply({"op": "task_stop", "thread": thread.id})
    await until(lambda: not thread.busy and not thread.stopping)
    assert thread.inbox.empty() and llm.asked == ["First"]
    with pytest.raises(KeyError):
        svc.shared_plan.apply({"op": "task_stop", "thread": thread.id})
    await svc.stop()


async def test_a_run_on_another_device_has_its_time_too(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = MuseService(settings, MockLLM([]))
    go = asyncio.Event()

    async def call(*_: Any, **__: Any) -> dict[str, Any]:
        await go.wait()
        return {"text": "Done"}

    monkeypatch.setattr(svc.hub, "call", call)
    thread = svc.create_thread()
    thread.device = thread.device_name = "phone"
    svc.hub.run_remote(thread, "First")
    (old,) = running(svc)
    assert old["at"]
    go.set()
    await until(lambda: not thread.busy)
    go.clear()
    await asyncio.sleep(0.002)
    svc.hub.run_remote(thread, "Second")
    await asyncio.sleep(0)
    with pytest.raises(Refused):
        stop(svc, old)
    await asyncio.sleep(0.01)
    assert thread.busy
    stop(svc, running(svc)[0])
    await until(lambda: not thread.busy)
    await svc.stop()

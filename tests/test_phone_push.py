"""A notification reaches the account's phones through the relay, browsers or not."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from nanomuse.hub.client import HubClient
from nanomuse.llm import MockLLM
from nanomuse.server.push import PushService
from nanomuse.server.service import MuseService


async def test_phones_hear_without_a_browser(tmp_path):
    push = PushService(tmp_path)
    sent: list[dict[str, Any]] = []

    async def to_phones(payload: dict[str, Any]) -> None:
        sent.append(payload)

    push.to_phones = to_phones
    push.notify("Puck", "nobody listens")
    await asyncio.sleep(0)
    assert not push.reachable and sent == []
    push.phones = 1
    push.notify("Puck", "hello", kind="background", tag="t")
    await asyncio.sleep(0.01)
    assert push.reachable and [(p["title"], p["body"], p["tag"]) for p in sent] == [
        ("Puck", "hello", "t")
    ]


async def test_a_routine_run_by_hand_still_comes_at_its_time(settings, monkeypatch):
    service = MuseService(settings, llm=MockLLM([]))
    store, queued = service.app.reminders, []
    monkeypatch.setattr(service, "_queue_delivery", queued.append)

    def finish() -> None:
        service._complete_delivery(queued[-1].id)

    routine = store.create("look around", repeat="daily 18:00")
    service.fire_reminder(routine.id)
    finish()
    assert store.get(routine.id).next_at == routine.next_at and store.get(routine.id).fired == 1

    # its time comes, and only once while the run is under way
    then = datetime.fromisoformat(routine.next_at) + timedelta(seconds=5)
    monkeypatch.setattr("nanomuse.reminders.store._now", lambda: then)
    service._run_due_reminders()
    service._run_due_reminders()
    assert len(queued) == 2
    finish()
    assert store.get(routine.id).next_at > routine.next_at and store.get(routine.id).fired == 2

    # a routine an older version left standing: its claim for this time was used up early
    stuck = store.get(routine.id)
    old = service.deliveries.claim(
        f"reminder:{stuck.id}:{stuck.next_at}",
        kind="reminder",
        source_id=stuck.id,
        occurrence=stuck.next_at,
        thread="main",
        text="",
        label="",
    )
    service.deliveries.complete(old.id)
    then = datetime.fromisoformat(stuck.next_at) + timedelta(seconds=5)
    service._run_due_reminders()
    service._run_due_reminders()
    assert len(queued) == 3
    finish()
    assert store.get(routine.id).next_at > stuck.next_at


def test_a_new_phone_is_counted_at_once(settings):
    service = MuseService(settings, llm=MockLLM([]))
    service._next_phone_count = float("inf")
    service._wake.clear()
    client = HubClient("ws://x", "k", "pc", "Desk", [], on_push=service.count_phones_soon)
    client._on_frame({"type": "push"})
    assert service._next_phone_count == 0.0 and service._wake.is_set()

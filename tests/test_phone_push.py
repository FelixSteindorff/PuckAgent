"""A notification reaches the account's phones through the relay, browsers or not."""

from __future__ import annotations

import asyncio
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


def test_a_new_phone_is_counted_at_once(settings):
    service = MuseService(settings, llm=MockLLM([]))
    service._next_phone_count = float("inf")
    service._wake.clear()
    client = HubClient("ws://x", "k", "pc", "Desk", [], on_push=service.count_phones_soon)
    client._on_frame({"type": "push"})
    assert service._next_phone_count == 0.0 and service._wake.is_set()

"""The desktop window's own line for notifications: /ws/notices."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.llm.base import LLMResponse
from nanomuse.server.api import create_app
from nanomuse.server.push import PushService
from nanomuse.server.service import MuseService


@pytest.fixture()
def server(settings: Settings):  # noqa: ANN201
    settings.server.token = "secret-token"
    llm = MockLLM([])
    service = MuseService(settings, llm=llm)
    with TestClient(create_app(settings, service)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield client, service, llm


def test_a_window_needs_the_token(server) -> None:  # noqa: ANN001
    client, service, _ = server
    for frame in ({"kind": "auth", "token": "wrong"}, {"kind": "hello"}):
        with client.websocket_connect("/ws/notices") as ws:
            ws.send_json(frame)
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4401
    assert not service.push.reachable


def test_a_window_hears_what_push_would_say_and_nothing_else(server) -> None:  # noqa: ANN001
    client, service, _ = server
    with client.websocket_connect("/ws/notices") as ws:
        ws.send_json({"kind": "auth", "token": "secret-token"})
        assert ws.receive_json() == {"kind": "ready", "waiting": 0}
        assert service.push.reachable

        async def happen() -> None:
            service.bus.publish({"kind": "thread", "thread": {"title": "private"}})
            service.push.notify("Puck", "hello", tag="t", url="/?tab=feed", kind="background")

        client.portal.call(happen)
        said = ws.receive_json()
        assert {k: said[k] for k in ("kind", "about", "title", "body", "tag", "url")} == {
            "kind": "notice",
            "about": "background",
            "title": "Puck",
            "body": "hello",
            "tag": "t",
            "url": "/?tab=feed",
        }

        async def count() -> None:
            service.bus.publish({"kind": "rooms", "stamp": "x", "waiting": 2})

        client.portal.call(count)
        assert ws.receive_json() == {"kind": "waiting", "waiting": 2}
    for _ in range(100):
        if not service.push.reachable:
            break
        time.sleep(0.02)
    assert not service.push.reachable, "a closed window is forgotten"


def test_the_answer_to_the_web_app_reaches_the_window(server) -> None:  # noqa: ANN001
    client, _, llm = server
    with client.websocket_connect("/ws/notices") as ws:
        ws.send_json({"kind": "auth", "token": "secret-token"})
        ws.receive_json()
        llm.script.append(LLMResponse(content="It is done."))
        client.post("/api/threads/main/send", json={"text": "do it"})
        while (said := ws.receive_json())["kind"] != "notice":
            pass
        assert (said["about"], said["body"], said["tag"]) == (
            "answer",
            "It is done.",
            "answer-main",
        )


async def test_a_slow_window_costs_the_others_nothing(tmp_path: Path) -> None:
    push = PushService(tmp_path)
    slow: asyncio.Queue[dict[str, object]] = asyncio.Queue(maxsize=1)
    quick: asyncio.Queue[dict[str, object]] = asyncio.Queue(maxsize=9)
    push.notices._listeners |= {slow, quick}
    for n in range(3):
        push.notify("Puck", str(n))
    assert (slow.qsize(), quick.qsize()) == (1, 3)

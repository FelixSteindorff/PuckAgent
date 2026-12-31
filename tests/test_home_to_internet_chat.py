"""The same in a chat, all the way: the message, the notice, *this time*, and who answered."""

from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import uvicorn

from nanomuse.config import Settings
from nanomuse.llm import session as llm_session
from nanomuse.server import create_app
from nanomuse.server.service import MuseService
from tests.test_home_to_internet import HOME, HOME_TOO, NET, Upstream, host, make


class Talking(Upstream):
    """Answers as a stream, with ``turns`` for what a model says before it is done."""

    def __init__(self) -> None:
        super().__init__()
        self.turns: list[dict[str, Any]] = []
        self.heard: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        answer = super().__call__(request)
        if answer.status_code != 200 or request.method == "GET":
            return answer
        body = json.loads(request.content)
        self.heard.append(body)
        delta = self.turns.pop(0) if self.turns else {"content": f"from {body['model']}"}
        ends = "tool_calls" if "tool_calls" in delta else "stop"
        chunk = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": body["model"]}
        parts = [
            {**chunk, "choices": [{"index": 0, "delta": {"role": "assistant", **delta}}]},
            {**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": ends}]},
        ]
        text = "".join(f"data: {json.dumps(p)}\n\n" for p in parts) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)


def call(tool: str, **args: Any) -> dict[str, Any]:
    function = {"name": tool, "arguments": json.dumps(args)}
    return {"tool_calls": [{"index": 0, "id": "t1", "type": "function", "function": function}]}


@pytest.fixture
def upstream() -> Talking:
    return Talking()


@pytest.fixture
async def svc(settings: Settings, upstream: Talking) -> AsyncIterator[MuseService]:
    """With its own address really there, since the runtime asks itself for a model."""
    # handed over open: a port that is only looked up can be somebody else's a moment later
    listening = socket.socket()
    listening.bind(("127.0.0.1", 0))
    settings.server.port = listening.getsockname()[1]
    settings.llm.max_retries = 0
    svc = make(settings, upstream)
    svc.app.memory = None  # nothing is learned from the messages beside the runs
    app = create_app(settings, svc)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    task = asyncio.create_task(server.serve(sockets=[listening]))
    while not server.started:
        await asyncio.sleep(0.01)
    yield svc
    server.should_exit = True
    await task
    listening.close()


async def say(svc: MuseService, text: str, via: str = "", chat: str = "main") -> list[Any]:
    before = len(svc.threads[chat].timeline.events)
    svc.send(chat, text, via=via)
    worker = svc.threads[chat].worker
    assert worker is not None
    await worker
    return svc.threads[chat].timeline.events[before:]


async def test_it_is_said_and_allowed_once(svc: MuseService, upstream: Talking) -> None:
    svc.roles.choose("chat", "home", "h1")
    upstream.down[host(HOME)] = 0
    notice = (await say(svc, "hello"))[-1]
    assert (notice["type"], notice["level"], notice["code"]) == ("notice", "error", "home_only")
    assert notice["vars"] == {"model": "h1", "other": "from-file"}
    assert set(upstream.drop()) == {host(HOME)}  # not a word went to the internet
    answer = (await say(svc, "hello", via="internet"))[-1]
    assert answer["text"] == "from from-file"
    assert answer["stood_in"] == {"model": "from-file", "instead": "h1"}
    told = svc.hub.chats._outcome(svc.threads["main"], notice["id"])  # and a phone learns it too
    assert told is not None and told["stood_in"] == answer["stood_in"]
    assert host(NET) in upstream.drop() and not svc.roles.once
    assert (await say(svc, "and now"))[-1]["code"] == "home_only"
    assert host(NET) not in upstream.drop()
    # allowed for good, the buttons are not needed any more
    await svc.models_page.act({"op": "standin_internet", "allow": True})
    assert (await say(svc, "again"))[-1]["stood_in"]["model"] == "from-file"


async def test_who_answered_is_said_once_and_only_when_it_stepped_in(
    svc: MuseService, upstream: Talking
) -> None:
    svc.roles.choose("chat", "home", "h1")
    svc.roles.choose_standin("home2", "k1")
    assert "stood_in" not in (await say(svc, "hello"))[-1]
    upstream.down[host(HOME)] = 503
    upstream.turns = [{"content": "one moment", **call("todo", action="list")}]
    told = await say(svc, "hello")
    replies = [e for e in told if e["type"] == "assistant"]
    assert len(replies) == 2 and [bool(e.get("stood_in")) for e in replies] == [False, True]
    assert replies[-1]["stood_in"] == {"model": "k1", "instead": "h1"}
    upstream.down.clear()
    svc.roles.forget()
    assert "stood_in" not in (await say(svc, "hello"))[-1]
    assert host(NET) not in upstream.asked and host(HOME_TOO) in upstream.asked


async def test_the_reason_is_named(svc: MuseService, upstream: Talking) -> None:
    svc.roles.choose("chat", "home", "h1")
    upstream.down[host(HOME)], upstream.says = 400, "maximum context length is 8192 tokens"
    notice = (await say(svc, "hello"))[-1]
    assert notice["text"].startswith("This is too long for {model} at home.")
    assert "8192" in notice["detail"]


async def test_a_removed_provider_at_home_asks_as_well(svc: MuseService, upstream: Talking) -> None:
    svc.roles.choose("chat", "net", "n1")
    svc.threads["main"].model = {"source": "home", "model": "h1"}
    svc.connections.endpoints.remove("home")
    notice = (await say(svc, "hello"))[-1]
    assert notice["code"] == "home_only" and "no longer set up" in notice["text"]
    assert upstream.asked == []
    assert (await say(svc, "hello", via="internet"))[-1]["text"] == "from n1"
    assert svc.threads["main"].model is not None  # it was for that one message


def test_the_header_survives_any_name() -> None:
    header = llm_session.stepped_in_header("ф: 1", 'a"b')
    llm_session.note_response(httpx.Response(200, headers=header))
    assert llm_session.stepped_in() == ("ф: 1", 'a"b')
    llm_session.note_response(httpx.Response(200))
    assert llm_session.stepped_in() is None

"""A model for calls: chosen on the page *Models*, used for what is said on a call, and given up
when it is gone."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from nanomuse.agent.calling import Calling
from nanomuse.server.service import MuseService
from tests.test_chat_models import _pick, _provider, svc
from tests.test_model_roles import Upstream

__all__ = ["svc"]


@pytest.fixture(autouse=True)
def calls_are_on(svc: MuseService) -> None:  # noqa: F811
    svc.settings.server.voice_url = "http://voice:8791"


async def _choose(svc: MuseService, source: str = "ep-1", model: str = "small") -> dict[str, Any]:  # noqa: F811
    return await svc.models_page.act(
        {"op": "choose", "task": "call", "source": source, "model": model}
    )


def _task(view: dict[str, Any]) -> dict[str, Any]:
    return next(t for t in view["tasks"] if t["id"] == "call")


async def _asked(svc: MuseService, name: str) -> str:  # noqa: F811
    answer = await svc.roles.answer({"model": name, "messages": []})
    body = b"".join([c async for c in answer.body_iterator])  # type: ignore[attr-defined]
    return str(json.loads(body)["model"])


async def test_it_is_as_in_the_chat_until_one_is_chosen(svc: MuseService) -> None:  # noqa: F811
    task = _task(svc.models_page.view())
    assert (task["source"], task["model"], task["automatic"]["model"]) == ("", "qwen", "qwen")
    view = await _choose(svc)
    assert view["error"] is None
    task = _task(view)
    assert (task["source"], task["model"], task["automatic"]["model"]) == ("ep-1", "small", "qwen")
    assert task["standin"]["model"] == "qwen"
    again = MuseService(svc.settings)
    assert again.roles.on_calls() is not None
    assert (await _choose(svc, model="bge-m3"))["error"]["code"] == "unfit"
    view = await _choose(svc, "", "")
    assert _task(view)["source"] == "" and svc.roles.on_calls() is None


async def test_an_older_app_gets_the_page_without_it(svc: MuseService) -> None:  # noqa: F811
    before = svc.models_page.view(call=False)
    await _choose(svc)
    assert svc.models_page.view(call=False) == before
    assert "call" in svc.models_page.view()["providers"][0]["tasks"]
    # and it can still remove the provider: it is told of what it has words for
    gone = {"op": "remove", "provider": "ep-1", "tasks": []}
    assert (await svc.models_page.act(gone))["error"]["code"] == "in_use"
    assert (await svc.models_page.act({**gone, "call": False}))["error"] is None
    assert svc.roles.on_calls() is None


async def test_without_calls_there_is_no_such_task(svc: MuseService) -> None:  # noqa: F811
    svc.settings.server.voice_url = ""
    assert "call" not in [t["id"] for t in svc.models_page.view()["tasks"]]
    assert (await _choose(svc))["error"]["code"] == "no_task"


async def test_what_is_said_on_a_call_runs_on_it(
    svc: MuseService,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    used: list[str] = []
    main = svc.threads["main"]

    async def run(text: str, **_: Any) -> str:
        used.append(f"{text}: {main.agent.llm.settings.model}")
        return "done"

    monkeypatch.setattr(main.agent, "run", run)

    async def say(text: str) -> None:
        svc.say_on_call(main, text, "en", Calling(""))
        await main.worker

    await say("plain")
    await _pick(svc, "main", source="ep-1", model="big")
    await say("own")
    await _choose(svc)
    await say("chosen")
    svc.send("main", "typed")
    await main.worker
    assert used == ["plain: qwen", "own: call:main", "chosen: call:main", "typed: chat:main"]


async def test_the_address_asks_it_and_the_same_one_steps_in(svc: MuseService) -> None:  # noqa: F811
    upstream = Upstream()
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    assert await _asked(svc, "call:main") == "qwen"
    await _pick(svc, "main", source="ep-1", model="big")
    assert await _asked(svc, "call:main") == "big"
    await _choose(svc)
    assert await _asked(svc, "call:main") == "small"
    assert await _asked(svc, "chat:main") == "big"
    upstream.status["gateway.example"] = 503
    assert await _asked(svc, "call:main") == "qwen"
    task = _task(svc.models_page.view())
    assert (task["state"], task["standin_answers"]) == ("failed", True)


@pytest.fixture
def said(svc: MuseService, monkeypatch: pytest.MonkeyPatch) -> list[str]:  # noqa: F811
    """What goes out as a notification."""
    out: list[str] = []
    monkeypatch.setattr(svc.push, "notify", lambda title, body, **_: out.append(body))
    monkeypatch.setattr(type(svc.push), "reachable", property(lambda _: True))
    monkeypatch.setattr(svc.profile, "in_quiet_hours", lambda *_: False)
    return out


def _notices(svc: MuseService) -> list[Any]:  # noqa: F811
    return [e for e in svc.threads["main"].timeline.events if e.get("type") == "notice"]


async def test_missing_for_a_while_it_stays_chosen(svc: MuseService, said: list[str]) -> None:  # noqa: F811
    upstream = Upstream()
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    await _choose(svc)
    _provider(svc, ["big"])  # what the daily look at the lists leaves
    svc.models_page._compare({"ep-1": {"big"}})
    svc.chat_models.settle()
    svc.models_page._tell()
    assert _task(svc.models_page.view())["unlisted"] and not said
    assert await _asked(svc, "call:main") == "small"  # it answers all the same
    upstream.status["gateway.example"] = 404
    assert await _asked(svc, "call:main") == "qwen"
    assert await _asked(svc, "call:main") == "qwen"
    svc.models_page._tell()
    svc.models_page._tell()
    # once, and nothing in the chat the call is in
    assert len(said) == 1 and "small" in said[0] and not _notices(svc)
    _provider(svc, ["big", "small"])
    upstream.status.clear()
    svc.roles.forget()
    assert await _asked(svc, "call:main") == "small"
    # away once more later: said once more
    upstream.status["gateway.example"] = 404
    assert await _asked(svc, "call:main") == "qwen"
    svc.models_page._tell()
    assert len(said) == 2 and svc.roles.on_calls() is not None


async def test_who_steps_in_and_in_which_order(svc: MuseService) -> None:  # noqa: F811
    down: set[str] = set()
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        asked.append(model)
        if model in down:
            return httpx.Response(404, json={"error": {"message": "no such model"}})
        return httpx.Response(200, json={"model": model, "choices": []})

    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    _provider(svc, ["small", "big", "mid"])
    chat = {"op": "choose", "task": "chat", "source": "ep-1", "model": "mid", "consent": True}
    assert (await svc.models_page.act(chat))["error"] is None
    await _choose(svc)
    assert _task(svc.models_page.view())["standin"]["model"] == "mid"
    await _pick(svc, "main", source="ep-1", model="big")
    order = ["small", "big", "mid", "qwen"]  # for calls, the chat's own, for all chats, stand-in
    for n in range(4):
        down = set(order[:n])
        svc.roles.forget()
        asked.clear()
        assert await _asked(svc, "call:main") == order[n]
        assert asked == order[: n + 1]
    # the chat's own model did not answer either: that is said as always, in the chat
    assert [e["vars"]["model"] for e in _notices(svc)] == ["big"]


async def test_without_a_stand_in_the_list_decides_for_the_moment(
    svc: MuseService,  # noqa: F811
    said: list[str],
) -> None:
    svc.settings.server.share_url = ""
    main = svc.threads["main"]
    await _choose(svc)

    async def used() -> str:
        client = svc.chat_models.client(main, on_call=True)
        if client is None:
            return ""
        await client.close()
        return client.settings.model

    assert await used() == "small"
    _provider(svc, ["big"])
    assert await used() == ""  # the one chosen for all chats
    await _pick(svc, "main", source="ep-1", model="big")
    assert await used() == "big"
    svc.models_page._tell()
    assert len(said) == 1 and not _notices(svc)
    _provider(svc, ["small", "big"])
    assert await used() == "small"


async def test_gone_it_is_as_in_the_chat_again_and_said_once(
    svc: MuseService,  # noqa: F811
    said: list[str],
) -> None:
    await _choose(svc)
    _provider(svc, [])
    assert svc.chat_models.client(svc.threads["main"], on_call=True) is None
    assert svc.roles.on_calls() is None
    svc.models_page._tell()
    svc.models_page._tell()
    assert len(said) == 1 and "small" in said[0]

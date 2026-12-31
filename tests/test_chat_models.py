"""A model for one chat: kept with it, used for its turns, and given up when it is gone."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from nanomuse.config import LLMSettings, Settings
from nanomuse.server.chat_models import AWAY_NOTICE, GONE_NOTICE
from nanomuse.server.service import MuseService
from tests.test_model_roles import GATE, LOCAL, Upstream


@pytest.fixture()
def svc(settings: Settings) -> MuseService:
    settings.server.token = "secret-token"
    settings.server.share_url = "http://192.0.2.7:8787"
    settings.llm = LLMSettings(model="qwen", base_url=LOCAL, api_key="k-local")
    settings.file_llm = settings.llm.model_copy(deep=True)
    made = MuseService(settings)
    _provider(made, ["big", "small", "bge-m3"])
    return made


def _provider(svc: MuseService, models: list[str]) -> None:
    row = {"id": "ep-1", "label": "Gate", "base_url": GATE, "api_key": "", "models": models}
    svc.connections.endpoints._write([row] if models else [])


async def _pick(svc: MuseService, chat: str, **change: Any) -> dict[str, Any]:
    return await svc.models_page.act({"op": "thread", "chat": chat, **change})


def _gone(svc: MuseService, chat: str) -> list[dict[str, Any]]:
    events = svc.threads[chat].timeline.events
    return [e for e in events if e.get("code") == "chat_model_gone"]


async def test_it_is_kept_with_the_chat(svc: MuseService) -> None:
    side = svc.create_thread("Work")
    assert (await _pick(svc, side.id))["thread"] == {"source": "", "model": "", "provider": ""}
    view = await _pick(svc, side.id, source="ep-1", model="big")
    assert view["error"] is None
    assert view["thread"] == {"source": "ep-1", "model": "big", "provider": "Gate"}
    assert svc.threads["main"].model is None
    assert side.meta()["model"] == {"source": "ep-1", "model": "big"}
    again = MuseService(svc.settings)
    assert again.threads[side.id].model == {"source": "ep-1", "model": "big"}
    view = await _pick(svc, side.id, source="")
    assert view["thread"]["model"] == "" and "model" not in side.meta()


async def test_what_does_not_fit_is_refused(svc: MuseService) -> None:
    async def code(chat: str, **change: Any) -> str:
        return str((await _pick(svc, chat, **change))["error"]["code"])

    assert await code("main", source="ep-1", model="nowhere") == "no_model"
    assert await code("main", source="ep-1", model="bge-m3") == "unfit"
    assert await code("main", source="ep-9", model="big") == "no_provider"
    assert await code("t_nowhere", source="ep-1", model="big") == "no_chat"
    far = svc.create_thread("Far")
    far.device = "phone-1"
    assert await code(far.id, source="ep-1", model="big") == "no_chat"
    assert svc.threads["main"].model is None


async def test_the_devices_name_a_chat_by_the_id_they_share(svc: MuseService) -> None:
    side = svc.create_thread("Work")
    svc.sync.state["cids"][side.id] = "c-shared"
    await _pick(svc, "c-shared", source="ep-1", model="small")
    assert side.model == {"source": "ep-1", "model": "small"}


async def test_the_file_s_model_is_taken_into_the_list(svc: MuseService) -> None:
    view = await _pick(svc, "main", source="file", model="qwen")
    source = view["thread"]["source"]
    assert source.startswith("ep-") and svc.chat_models.slot("main").base_url == LOCAL


async def test_the_address_asks_it_and_the_same_one_steps_in(svc: MuseService) -> None:
    upstream = Upstream()
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    await _pick(svc, "main", source="ep-1", model="big")

    async def ask() -> str:
        answer = await svc.roles.answer({"model": "chat:main", "messages": []})
        body = b"".join([c async for c in answer.body_iterator])  # type: ignore[attr-defined]
        return str(json.loads(body)["model"])

    assert await ask() == "big"
    upstream.status["gateway.example"] = 503
    assert await ask() == "qwen"
    upstream.status.clear()
    svc.roles.forget()
    svc.threads["main"].model = None  # taken back while a turn runs
    assert await ask() == "qwen"


async def test_only_what_the_person_writes_runs_on_it(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _pick(svc, "main", source="ep-1", model="big")
    used: list[str] = []
    main = svc.threads["main"]

    async def run(text: str, **_: Any) -> str:
        used.append(f"{text}: {main.agent.llm.settings.model}")
        return "done"

    monkeypatch.setattr(main.agent, "run", run)
    svc.send("main", "hello")
    await main.worker
    svc.send("main", "tidy", source="schedule")
    await main.worker
    assert used == ["hello: chat:main", "tidy: qwen"]
    assert main.agent.llm is svc.app.llm
    await asyncio.sleep(0)


async def _ask(svc: MuseService) -> str:
    answer = await svc.roles.answer({"model": "chat:main", "messages": []})
    body = b"".join([c async for c in answer.body_iterator])  # type: ignore[attr-defined]
    return str(json.loads(body)["model"])


def _away(svc: MuseService) -> list[dict[str, Any]]:
    return [e for e in svc.threads["main"].timeline.events if e.get("code") == "chat_model_away"]


async def test_missing_from_a_list_for_a_while_is_no_loss(svc: MuseService) -> None:
    upstream = Upstream()
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    await _pick(svc, "main", source="ep-1", model="big")
    choice = {"source": "ep-1", "model": "big"}
    _provider(svc, ["small"])  # what the daily look at the lists leaves
    svc.chat_models.settle()
    assert svc.chat_models.client(svc.threads["main"]) is not None
    assert await _ask(svc) == "big"  # it answers all the same, and nobody hears of anything
    assert svc.threads["main"].model == choice and not _away(svc) and not _gone(svc, "main")
    upstream.status["gateway.example"] = 404
    assert await _ask(svc) == "qwen"
    assert await _ask(svc) == "qwen"
    (notice,) = _away(svc)
    assert notice["text"] == AWAY_NOTICE and notice["vars"] == {"model": "big", "other": "qwen"}
    _provider(svc, ["big", "small"])
    upstream.status.clear()
    svc.roles.forget()
    assert await _ask(svc) == "big"
    assert svc.threads["main"].model == choice and len(_away(svc)) == 1
    # away once more later: said once more
    upstream.status["gateway.example"] = 404
    assert await _ask(svc) == "qwen" and len(_away(svc)) == 2


async def test_the_model_chosen_for_all_chats_steps_in_before_the_stand_in(
    svc: MuseService,
) -> None:
    hosts: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        hosts.append(model)
        if model == "big":
            return httpx.Response(404, json={"error": {"message": "no such model"}})
        return httpx.Response(200, json={"model": model, "choices": []})

    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    chat = {"op": "choose", "task": "chat", "source": "ep-1", "model": "small", "consent": True}
    assert (await svc.models_page.act(chat))["error"] is None
    await _pick(svc, "main", source="ep-1", model="big")
    assert await _ask(svc) == "small" and hosts == ["big", "small"]


async def test_without_a_stand_in_the_list_decides_for_the_moment(svc: MuseService) -> None:
    svc.settings.server.share_url = ""
    assert not svc.roles.on
    await _pick(svc, "main", source="ep-1", model="big")
    main = svc.threads["main"]
    _provider(svc, ["small"])
    assert svc.chat_models.client(main) is None and len(_away(svc)) == 1
    assert svc.chat_models.client(main) is None and len(_away(svc)) == 1
    _provider(svc, ["big"])
    client = svc.chat_models.client(main)
    assert client is not None and main.model == {"source": "ep-1", "model": "big"}
    await client.close()


async def test_gone_is_said_once(svc: MuseService, monkeypatch: pytest.MonkeyPatch) -> None:
    await _pick(svc, "main", source="ep-1", model="big")
    _provider(svc, [])
    assert svc.chat_models.client(svc.threads["main"]) is None
    assert svc.threads["main"].model is None
    svc.chat_models.settle()
    (notice,) = _gone(svc, "main")
    assert notice["text"] == GONE_NOTICE and notice["vars"] == {"model": "big"}
    # and once outside the chat, as soon as somebody can hear it
    said: list[str] = []
    monkeypatch.setattr(svc.push, "notify", lambda title, body, **_: said.append(body))
    monkeypatch.setattr(type(svc.push), "reachable", property(lambda _: True))
    monkeypatch.setattr(svc.profile, "in_quiet_hours", lambda *_: False)
    svc.models_page._tell()
    svc.models_page._tell()
    assert len(said) == 1 and "big" in said[0]


async def test_a_list_not_read_yet_and_a_usual_tag_are_no_loss(svc: MuseService) -> None:
    await _pick(svc, "main", source="ep-1", model="big")
    _provider(svc, ["big:latest"])
    svc.chat_models.settle()
    assert svc.threads["main"].model is not None and not _gone(svc, "main")


async def test_a_provider_that_is_removed_takes_the_choice_along(svc: MuseService) -> None:
    await _pick(svc, "main", source="ep-1", model="big")
    await svc.models_page.act({"op": "remove", "provider": "ep-1"})
    assert svc.threads["main"].model is None and len(_gone(svc, "main")) == 1

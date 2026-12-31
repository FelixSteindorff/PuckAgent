"""A side chat gets a short title after its first exchange (nanomuse/server/titles.py)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_sync import settled, synced, wait_for  # noqa: F401

from nanomuse.config import Settings
from nanomuse.llm.mock import MockLLM
from nanomuse.schema import LLMResponse
from nanomuse.server import create_app
from nanomuse.server import titles as titles_mod
from nanomuse.server.service import MAIN_THREAD, MuseService
from nanomuse.server.titles import clean, unnamed
from nanomuse.sync import engine as engine_mod

pytestmark = pytest.mark.usefixtures("titled")


@pytest.fixture()
def titled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(titles_mod, "TRIES", 3)


class Namer(MockLLM):
    """The background model: a title, or whatever a test puts in its place."""

    def __init__(self) -> None:
        super().__init__([])
        self.answer: str | Exception = "Ein Wochenende am See"
        self.gate: asyncio.Event | None = None

    async def ask(self, messages: Any, **kwargs: Any) -> LLMResponse:  # type: ignore[override]
        self.calls.append({"messages": list(messages)})
        if self.gate is not None:
            await self.gate.wait()
        if isinstance(self.answer, Exception):
            raise self.answer
        return LLMResponse(content=self.answer, finish_reason="stop")


@pytest.fixture()
def chat(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, MuseService, Namer]]:
    settings.server.token = "secret-token"
    settings.hub.enabled = False
    service = MuseService(settings, llm=MockLLM([]))
    namer = Namer()
    monkeypatch.setattr(service, "background_llm", lambda: namer)
    with TestClient(create_app(settings, service)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield client, service, namer


def _say(client: TestClient, service: MuseService, thread: str, text: str) -> None:
    client.post(f"/api/threads/{thread}/send", json={"text": text}).raise_for_status()
    wait_for(lambda: not service.threads[thread].busy and service.threads[thread].inbox.empty())
    wait_for(
        lambda: any(
            e.get("type") == "assistant" and e.get("final")
            for e in service.threads[thread].timeline.events[-3:]
        )
    )
    wait_for(lambda: not service.titles.tasks)


def _new(client: TestClient, title: str = "") -> str:
    return str(client.post("/api/threads", json={"title": title}).json()["id"])


def test_what_counts_as_a_title() -> None:
    assert clean("„Ein Wochenende am See“.") == "Ein Wochenende am See"
    assert clean("<think>short, German</think>\n**Reise nach Rom**\nweil") == "Reise nach Rom"
    assert clean("") == clean(None) == clean("Side chat") == ""
    assert clean("I would call this conversation a talk about a weekend at the lake") == ""
    assert unnamed("") and unnamed("Neuer Chat ") and not unnamed("Reise")


def test_the_first_exchange_gives_the_chat_its_title(chat) -> None:
    client, service, namer = chat
    tid = _new(client, "Neuer Chat")
    _say(client, service, tid, "Was machen wir am Wochenende?")
    assert service.threads[tid].title == "Ein Wochenende am See"
    asked = str(namer.calls[0]["messages"][0].content)
    assert "Was machen wir am Wochenende?" in asked
    assert len(asked.split("<conversation>")[0]) < 200, "the request is short"
    _say(client, service, tid, "Und am Sonntag?")
    assert len(namer.calls) == 1, "a chat with a title is not asked about again"


def test_names_of_somebody_and_the_main_chat_stay(chat) -> None:
    client, service, namer = chat
    tid = _new(client, "Garten")
    _say(client, service, tid, "Hallo")
    _say(client, service, MAIN_THREAD, "Hallo")
    device = _new(client)
    service.threads[device].remote_from = {"device": "phone-1"}
    _say(client, service, device, "Hallo")
    assert service.threads[tid].title == "Garten"
    assert not namer.calls


def test_a_name_given_while_the_title_is_made_stays(chat) -> None:
    client, service, namer = chat
    tid = _new(client)
    namer.gate = asyncio.Event()
    client.post(f"/api/threads/{tid}/send", json={"text": "Hallo"}).raise_for_status()
    wait_for(lambda: namer.calls)
    assert client.patch(f"/api/threads/{tid}", json={"title": "Meins"}).status_code == 200
    client.portal.call(namer.gate.set)  # type: ignore[union-attr]
    wait_for(lambda: not service.titles.tasks)
    assert service.threads[tid].title == "Meins"
    assert tid not in service.sync.state["auto"]


def test_a_silent_model_is_asked_again_with_the_next_message_and_not_for_ever(chat) -> None:
    client, service, namer = chat
    tid = _new(client)
    namer.answer = RuntimeError("no answer")
    for i in range(5):
        _say(client, service, tid, f"Nachricht {i}")
        assert service.threads[tid].title == "Side chat"
    assert len(namer.calls) == 3
    other = _new(client)
    _say(client, service, other, "Hallo")
    namer.answer = "Zweiter Versuch"
    _say(client, service, other, "Noch einmal")
    assert service.threads[other].title == "Zweiter Versuch"


def test_what_stays_here_is_not_told_to_the_model(chat) -> None:
    client, service, namer = chat
    tid = _new(client)
    timeline = service.threads[tid].timeline
    timeline.add({"type": "user", "text": "PRIVATE-A", "stays_here": True})
    timeline.add(
        {"type": "assistant", "text": "PRIVATE-B", "final": True, "source": "connected_context"}
    )
    service.app.vault.set("SECRET", "hunter2-hunter2")
    _say(client, service, tid, "mein Wort ist hunter2-hunter2")
    asked = str(namer.calls[0]["messages"][0].content)
    assert "PRIVATE" not in asked and "hunter2" not in asked


# ------------------------------------------------------------------------- other devices
def test_the_title_goes_to_the_other_devices_as_one_made_here(synced, monkeypatch) -> None:  # noqa: F811
    client, service, _, relay = synced
    namer = Namer()
    monkeypatch.setattr(service, "background_llm", lambda: namer)
    tid = _new(client, "Nebenchat")
    _say(client, service, tid, "Hallo")
    wait_for(lambda: any(c["title"] == "Ein Wochenende am See" for c in relay.convs.values()))
    header = [c for p in relay.pushes for c in p["conversations"]][-1]
    assert (header["title_auto"], header["instead_of"]) == (True, "Nebenchat")
    wait_for(lambda: tid not in service.sync.state["auto"])
    # the person's own name later is an ordinary rename
    client.patch(f"/api/threads/{tid}", json={"title": "Meins"})
    wait_for(lambda: any(c["title"] == "Meins" for c in relay.convs.values()))
    assert "title_auto" not in [c for p in relay.pushes for c in p["conversations"]][-1]


def test_a_name_given_on_another_device_is_seen_first(synced, monkeypatch) -> None:  # noqa: F811
    client, service, _, relay = synced
    namer = Namer()
    monkeypatch.setattr(service, "background_llm", lambda: namer)
    namer.gate = asyncio.Event()
    tid = _new(client)
    client.post(f"/api/threads/{tid}/send", json={"text": "Hallo"}).raise_for_status()
    wait_for(lambda: namer.calls and service.sync.cid_of(tid) in relay.convs and settled(service))
    cid = service.sync.cid_of(tid)
    relay.convs[cid].update(title="Vom Handy", seq=relay._next())
    client.portal.call(namer.gate.set)
    wait_for(lambda: not service.titles.tasks)
    assert service.threads[tid].title == "Vom Handy"


def test_a_made_title_from_another_runtime_leaves_a_name_on_its_way(synced) -> None:  # noqa: F811
    client, service, _, _ = synced
    tid = _new(client)
    wait_for(lambda: service.sync.state["titles"].get(tid) == "Side chat" and settled(service))
    row = {"cid": service.sync.cid_of(tid), "kind": "side", "title": "Gemacht", "title_auto": True}
    service.threads[tid].title = "Meins"
    service.sync._apply_conversation(row)
    assert service.threads[tid].title == "Meins"
    service.threads[tid].title = "Side chat"
    service.sync._apply_conversation(row)
    assert service.threads[tid].title == "Gemacht"


def test_the_mark_survives_a_restart(synced) -> None:  # noqa: F811
    client, service, _, _ = synced
    tid = _new(client)
    service.sync.titled(service.threads[tid], "Side chat")
    again = engine_mod.ConversationSync(service)
    assert again.state["auto"][tid] == ["Side chat", "Side chat"]

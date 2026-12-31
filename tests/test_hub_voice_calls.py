"""Calls over the hub: what a phone sends to begin one, what it hears of it, and who may act."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from nanomuse.hub import voice_calls
from nanomuse.server.call_link import CallRefused
from nanomuse.server.events import MAIN_THREAD
from nanomuse.server.service import MuseService
from tests.test_call_link import parts as parts_fixture
from tests.test_calls import llm, until
from tests.test_chat_turns import MAIN, ask
from tests.test_chat_turns import files as files_fixture
from tests.test_chat_turns import server as server_fixture
from tests.test_hub import hub_server as hub_server_fixture
from tests.test_hub import relay as relay_fixture

parts = parts_fixture
files, relay, hub_server, server = files_fixture, relay_fixture, hub_server_fixture, server_fixture
CHAT = {"cid": MAIN, "kind": "main", "title": ""}


class Asked:
    """A call frame from a device, and what came back."""

    def __init__(self, action: str, device: str = "phone", **args: Any):
        self.action, self.args, self.sender_id, self.sender_name = action, args, device, device
        self.events: list[dict[str, Any]] = []
        self.body: dict[str, Any] | None = None
        self.error = self.message = ""

    async def event(self, body: dict[str, Any]) -> None:
        self.events.append(body)

    async def result(self, body: dict[str, Any]) -> None:
        self.body = body

    async def fail(self, code: str, message: str) -> None:
        self.error, self.message = code, message

    @property
    def states(self) -> list[str]:
        return [e["state"] for e in self.events]


@pytest.fixture()
async def phone(parts: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    svc, voice, speech = parts
    svc.settings.server.share_url = "https://puck.example"

    async def account(_: Any) -> tuple[str, str]:
        return "relay", "account"

    monkeypatch.setattr(svc.hub.chats, "_account", account)

    async def send(action: str, device: str = "phone", **args: Any) -> Asked:
        asked = Asked(action, device, **args)
        await svc.hub.voice_calls.handle(asked)  # type: ignore[arg-type]
        return asked

    return svc, voice, speech, send


async def begun(send: Any) -> str:
    asked = await send("call.begin", chat=CHAT, sdp="the offer", language="de", private=True)
    assert asked.body and asked.body["sdp"] == "the answer", asked.error
    return str(asked.body["call"])


def watch(svc: MuseService, call_id: str) -> tuple[Asked, asyncio.Task[None]]:
    asked = Asked("call.watch", call=call_id)
    return asked, asyncio.create_task(svc.hub.voice_calls.handle(asked))  # type: ignore[arg-type]


async def test_a_phone_calls_hears_what_happens_and_hangs_up(phone: Any) -> None:
    svc, voice, speech, send = phone
    call_id = await begun(send)
    assert voice.got[0] == {"do": "offer", "sdp": "the offer", "host": "puck.example"}
    assert svc.calls.call.thread.id == MAIN_THREAD and svc.calls.call.private
    seen, watching = watch(svc, call_id)
    await until(lambda: seen.states == ["on"])  # it was connected before anybody watched
    speech.words = ["Was ist morgen?"]
    llm(svc).script = [["Morgen um neun kommt der Klempner."]]
    await voice.hears()
    await until(lambda: len(speech.said) == 1)
    assert seen.states[:3] == ["on", "listening", "thinking"]
    assert all(set(e) <= {"stage", "state"} for e in seen.events), "no ids of the server"
    assert (await send("call.output", call=call_id, private=False)).body == {"ok": True}
    assert not svc.calls.call.private
    assert (await send("call.again", call=call_id, sdp="another")).body == {"sdp": "the answer"}
    assert (await send("call.end", call=call_id)).body == {"ok": True}
    await asyncio.wait_for(watching, 5)
    assert seen.body == {"state": "end", "reason": "hung_up"}


async def test_one_that_watches_late_learns_how_the_call_stands(phone: Any) -> None:
    svc, _voice, _speech, send = phone
    call_id = await begun(send)
    await until(lambda: svc.call_link.stands(call_id))
    line = svc.call_link.line
    line.show("thinking")
    line.show("ready", card="c1", seen="s1", about="Send it?")
    seen, watching = watch(svc, call_id)
    await until(lambda: len(seen.events) == 2)
    assert seen.events[1] == {
        "stage": "call",
        "state": "ready",
        "card": "c1",
        "seen": "s1",
        "about": "Send it?",
    }
    line.show("card_over", card="another")
    assert svc.call_link.stands(call_id)[1]["card"] == "c1"
    line.show("card_over", card="c1")
    assert [n["state"] for n in svc.call_link.stands(call_id)] == ["thinking"]
    svc.calls.end("silence")
    await asyncio.wait_for(watching, 5)
    assert seen.body == {"state": "end", "reason": "silence"}
    # and the reason is still there for a phone that was away at that moment
    late = await send("call.watch", call=call_id)
    assert late.body == {"state": "end", "reason": "silence"}
    assert (await send("call.end", call=call_id)).error == "over"


async def test_a_watch_ends_before_the_relay_does_it(
    phone: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, _voice, _speech, send = phone
    call_id = await begun(send)
    monkeypatch.setattr(voice_calls, "WATCH_S", 0.1)
    assert (await send("call.watch", call=call_id)).body == {"state": "on"}
    assert not svc.calls.call.ended


async def test_a_watcher_that_was_dropped_catches_up(phone: Any) -> None:
    svc, _voice, _speech, send = phone
    call_id = await begun(send)
    seen, watching = watch(svc, call_id)
    await until(lambda: svc.bus._subscribers)
    for queue in list(svc.bus._subscribers):
        svc.bus.unsubscribe(queue)
        queue.put_nowait({"kind": "other"})
    svc.call_link.line.show("thinking")
    await until(lambda: seen.states[-1:] == ["thinking"])
    watching.cancel()


async def test_only_the_phone_that_calls_acts_on_the_call(phone: Any) -> None:
    svc, _voice, _speech, send = phone
    call_id = await begun(send)
    for action in ("call.end", "call.yes", "call.watch", "call.again"):
        assert (await send(action, "tablet", call=call_id, sdp="x")).error == "over"
    assert not svc.calls.call.ended
    second = await send("call.begin", "tablet", chat=CHAT, sdp="the offer")
    assert second.body and (await send("call.end", call=call_id)).error == "over"
    assert not svc.calls.call.ended


async def test_a_yes_is_passed_on_and_one_that_needs_more_ends_nothing(
    phone: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, _voice, _speech, send = phone
    call_id = await begun(send)
    given: list[tuple[str, str]] = []

    def yes(card: str, seen: str, on: str = "") -> bool:
        given.append((card, seen))
        if card == "buy":
            raise ValueError("Confirm it in the app")
        return card == "mail"

    monkeypatch.setattr(svc.calls.call, "yes", yes)
    assert (await send("call.yes", call=call_id, card="mail", seen="s")).body == {"ok": True}
    assert (await send("call.yes", call=call_id, card="old", seen="s")).body == {"ok": False}
    answer = (await send("call.yes", call=call_id, card="buy", seen="s")).body
    assert answer == {"ok": False, "error": "failed", "message": "Confirm it in the app"}
    refused: list[str] = []
    monkeypatch.setattr(svc.calls.call, "no", lambda card: refused.append(card) or True)
    assert (await send("call.no", call=call_id, card="mail")).body == {"ok": True}
    assert refused == ["mail"]
    assert given == [("mail", "s"), ("old", "s"), ("buy", "s")] and not svc.calls.call.ended


async def test_a_step_that_takes_a_proof_is_shown_and_how_the_device_is_comes_back(
    phone: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, _voice, _speech, send = phone
    call_id = await begun(send)
    call, line = svc.calls.call, svc.call_link.line
    call._tell("proof", card="buy", about="Buy it?", yes=False)
    await until(lambda: line.question)
    assert line.question == {"state": "proof", "card": "buy", "about": "Buy it?", "yes": False}
    call._by_hand["buy"] = False
    await send("call.output", call=call_id, private=True, away=True, confirming=True)
    assert (call.private, call.away, call.confirming) == (True, True, True)
    # a connection that is lost ends it, and so does a word less in the next one
    line._link(call, False)
    assert (call.private, call.away, call.confirming) == (True, True, False)
    await send("call.output", call=call_id, private=True)
    assert not call.away
    shown: list[dict[str, Any]] = []
    monkeypatch.setattr(svc.bus, "publish", shown.append)
    call._tell("card_over", card="buy", status="expired")
    await until(lambda: line.question is None)
    assert shown[-1]["status"] == "expired"


async def test_what_is_missing_is_named(phone: Any) -> None:
    svc, voice, _speech, send = phone
    assert (await send("call.begin", chat=CHAT, sdp="")).error == "usage"
    assert (await send("call.begin", chat={}, sdp="x")).error == "usage"
    voice.healthy = False
    down = await send("call.begin", chat=CHAT, sdp="x")
    assert down.error == "service" and "VOICE_ADDRESS" in down.message
    svc.settings.listen.model = ""
    assert (await send("call.begin", chat=CHAT, sdp="x")).error == "listen"
    svc.settings.server.voice_url = ""
    assert (await send("call.begin", chat=CHAT, sdp="x")).error == "unknown_action"


def test_calls_are_offered_only_with_a_voice_service(server: Any) -> None:
    client, service, _llm, relay = server
    assert not set(voice_calls.ACTIONS) & set(service.hub._extra_actions())
    assert ask(relay, "call.begin", {"chat": CHAT, "sdp": "x"})["error"] == "unknown_action"
    service.settings.server.voice_url = "http://127.0.0.1:9"
    assert set(voice_calls.ACTIONS) <= set(service.hub._extra_actions())
    # over the real connection, up to the choice that is missing
    assert ask(relay, "call.begin", {"chat": CHAT, "sdp": "x"})["error"] in ("listen", "service")
    client.post("/api/hub/leave", json={})
    service.settings.server.share_url = ""
    assert not set(voice_calls.ACTIONS) & set(service.hub._extra_actions())


async def test_a_refused_call_leaves_its_reason_in_the_log_and_nothing_else(
    phone: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nanomuse.logger import logger

    svc, _voice, _speech, send = phone
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(m.record["message"]), level="WARNING")
    begin = {"chat": {**CHAT, "title": "Private title"}, "sdp": "the secret offer"}
    try:
        there = svc.settings.server.voice_url
        svc.settings.server.voice_url = "http://127.0.0.1:9"
        assert (await send("call.begin", **begin)).error == "service"
        svc.settings.server.voice_url = there
        svc.settings.speak.model = ""
        assert (await send("call.begin", **begin)).error == "speak"
        svc.settings.speak.model = "m"

        async def silent(*_: Any) -> str:
            raise CallRefused("service", "it did not answer the offer")

        monkeypatch.setattr("nanomuse.server.call_link._Line.offer", silent)
        assert (await send("call.begin", **begin)).error == "service"
        assert (await send("call.begin", chat=CHAT)).error == "usage"

        def elsewhere(_: str) -> None:
            raise ValueError("this chat belongs to another device")

        monkeypatch.setattr(svc.calls, "check", elsewhere)
        assert (await send("call.begin", **begin)).error == "busy"
        assert (await send("call.again", call="call_secret", sdp="x")).error == "over"
        assert (await send("call.end", call="call_secret")).error == "over"
    finally:
        logger.remove(sink)
    assert [line for line in lines if line.startswith("call:")] == [
        "call: begin refused: service, it does not answer",
        "call: begin refused: speak, nothing is chosen for it",
        "call: begin refused: service, it did not answer the offer",
        "call: begin refused: usage",
        "call: begin refused: busy, the chat belongs to another device",
        "call: again refused: there is no such call or chat",
    ]
    assert not any(word in " ".join(lines) for word in ("secret", "Private", "127.0.0.1", "phone"))

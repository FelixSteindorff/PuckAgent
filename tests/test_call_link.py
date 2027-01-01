"""A call through a voice service that is played by the test: words and sound go over the real
connection, and what happens when one of the parts is missing or goes away."""

from __future__ import annotations

import asyncio
import json
import struct
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from nanomuse.config import Settings
from nanomuse.server import call_link as module
from nanomuse.server.call_link import CallRefused
from nanomuse.server.events import MAIN_THREAD
from nanomuse.server.service import MuseService
from tests.test_calls import Model, history, llm, replies, until
from tests.test_speech import tone


class Voice:
    """The container's side of the connection."""

    def __init__(self) -> None:
        self.ws: ServerConnection | None = None
        self.got: list[dict[str, Any]] = []
        self.sounds: list[int] = []
        self.plays = True
        self.healthy = True

    def http(self, _: ServerConnection, request: Request) -> Response | None:
        if request.path == "/healthz":
            body = b'{"puck_voice": 1}' if self.healthy else b"{}"
            return Response(200, "OK", Headers({"Content-Length": str(len(body))}), body)
        return None

    async def __call__(self, ws: ServerConnection) -> None:
        self.ws = ws
        async for raw in ws:
            if isinstance(raw, bytes):
                n, rate = struct.unpack_from("!II", raw)
                assert rate == 16_000 and len(raw) > 1000
                self.sounds.append(n)
                if self.plays:
                    await self.tell("played", n=n, share=1.0)
                continue
            self.got.append(json.loads(raw))
            if self.got[-1]["do"] == "offer":
                await self.tell("answer", sdp="the answer")
                await self.tell("link", on=True)

    async def tell(self, what: str, **more: Any) -> None:
        assert self.ws is not None
        await self.ws.send(json.dumps({"is": what, **more}))

    async def hears(self, seconds: float = 1.0, loud: float = 0.2) -> None:
        await self.tell("voice")
        assert self.ws is not None
        await self.ws.send(tone(seconds, loud=loud)[44:])

    def did(self, what: str) -> int:
        return sum(m["do"] == what for m in self.got)


class Speech:
    """What recognises and speaks, as the open interface has it."""

    def __init__(self) -> None:
        self.words: list[str | int] = []
        self.said: list[str] = []
        self.status = 200
        self.one_speed = False

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/transcriptions"):
            words = self.words.pop(0)
            if isinstance(words, int):
                return httpx.Response(words, text="refused")
            return httpx.Response(200, json={"text": words})
        body = json.loads(request.content)
        if self.one_speed and "speed" in body:
            return httpx.Response(400, text="only speed 1 is supported")
        self.said.append(body["input"])
        return httpx.Response(self.status, content=tone(0.2))


@pytest.fixture()
async def parts(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[MuseService, Voice, Speech]]:
    settings.agent.language = "de"
    settings.sentinel.mode = "auto"
    for slot in (settings.listen, settings.speak):
        slot.model, slot.base_url = "m", "http://127.0.0.1:9/v1"
    svc = MuseService(settings, llm=Model([]))
    monkeypatch.setattr(svc, "ideas_due", lambda: False)
    voice, speech = Voice(), Speech()
    svc.call_link.transport = httpx.MockTransport(speech)
    async with serve(voice, "127.0.0.1", 0, process_request=voice.http) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        settings.server.voice_url = f"http://127.0.0.1:{port}"
        yield svc, voice, speech
        await svc.stop()


async def begin(svc: MuseService) -> tuple[str, list[dict[str, Any]]]:
    shown: list[dict[str, Any]] = []
    svc.bus.listeners.append(lambda m: shown.append(m) if m["kind"] == "call" else None)
    made = await svc.call_link.begin(MAIN_THREAD, "the offer", "de", False, "puck.example")
    assert made["sdp"] == "the answer"
    await until(lambda: shown)  # the connection is there
    return made["id"], shown


async def test_a_call_speaks_with_a_voice_that_has_one_speed(parts: Any) -> None:
    svc, _, speech = parts
    svc.settings.speak.model, svc.settings.speak.speed = "one-speed", 1.25
    speech.one_speed = True
    assert (await svc.call_link.sound("Guten Morgen.", "de")).data
    assert speech.said == ["Guten Morgen."] and svc.settings.speak.speed == 1.25


async def test_words_go_in_and_sound_comes_out(parts: Any) -> None:
    svc, voice, speech = parts
    assert await svc.call_link.missing() == ""
    call_id, shown = await begin(svc)
    assert voice.got[0] == {"do": "offer", "sdp": "the offer", "host": "puck.example"}
    speech.words = ["Was ist morgen?"]
    llm(svc).script = [["Morgen um neun kommt der Klempner. Dann hast du bis zum Abend frei."]]
    await voice.hears()
    await until(lambda: len(speech.said) == 2)
    await until(lambda: not svc.calls.call.talks and not svc.has_run(svc.threads[MAIN_THREAD]))
    assert speech.said[0] == "Morgen um neun kommt der Klempner."
    states = [m["state"] for m in shown]
    assert states[:3] == ["on", "listening", "thinking"] and voice.did("go_on") >= 2
    svc.call_link.call(call_id).hang_up()
    await until(lambda: voice.did("end"))
    assert shown[-1]["state"] == "end" and shown[-1]["reason"] == "hung_up"
    with pytest.raises(KeyError):
        svc.call_link.call(call_id)


async def test_a_cough_only_holds_the_voice(parts: Any) -> None:
    """Nothing is cut and nothing is taken away, with a recogniser that hears no words and with
    a turn in which nobody can have spoken."""
    svc, voice, speech = parts
    _, shown = await begin(svc)
    voice.plays = False
    speech.words = ["Erzähl.", "..."]
    llm(svc).script = [["Es war einmal ein König, der wohnte in einem Schloss am See."]]
    await voice.hears()
    await until(lambda: voice.sounds)
    before = voice.did("go_on")
    for loud in (0.2, 0.0):
        await voice.hears(loud=loud)
        await until(lambda: voice.did("go_on") > before)  # noqa: B023
        before = voice.did("go_on")
    assert not voice.did("hush") and history(svc) and replies(svc)[0].get("interrupted") is None
    assert shown[-1]["state"] == "on" and len(llm(svc).calls) == 1
    # words do interrupt: silence first, and only then the voice is let go
    speech.words, llm(svc).script = ["Stopp."], [["Gut."]]
    await voice.hears()
    await until(lambda: "Gut." in speech.said)
    kinds = [m["do"] for m in voice.got]
    assert kinds.index("hush") > before


async def test_a_recogniser_that_fails_is_said_and_then_ends_it(parts: Any) -> None:
    svc, voice, speech = parts
    _, shown = await begin(svc)
    speech.words = [500, 500, 500]
    for _ in range(3):
        await voice.hears()
    await until(lambda: shown[-1]["state"] == "end")
    assert shown[-1]["reason"] == "listen"
    assert any("nicht verstanden" in s for s in speech.said)


async def test_without_a_voice_the_answer_is_in_the_chat(parts: Any) -> None:
    svc, voice, speech = parts
    pushed: list[str] = []
    svc.answer_ready = lambda thread, text, failed=False: pushed.append(text)
    _, shown = await begin(svc)
    speech.status, speech.words = 500, ["Hallo?"]
    llm(svc).script = [["Hallo, wie geht es dir denn heute?"]]
    await voice.hears()
    await until(lambda: shown[-1]["state"] == "end")
    assert shown[-1]["reason"] == "speak"
    await until(lambda: pushed)
    assert replies(svc)[0]["text"] == "Hallo, wie geht es dir denn heute?" == pushed[0]


async def test_a_device_that_went_away_has_time_to_come_back(
    parts: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, voice, _speech = parts
    call_id, shown = await begin(svc)
    assert shown[-1]["state"] == "on"
    await voice.tell("link", on=False)
    await until(lambda: shown[-1]["state"] == "away")
    assert svc.call_link.line._away is not None  # the time it has is running
    assert await svc.call_link.again(call_id, "another offer", "h") == "the answer"
    await until(lambda: shown[-1]["state"] == "on")
    assert svc.call_link.line._away is None and svc.calls.call is not None
    # only now a short time: a slow machine may take longer to connect
    monkeypatch.setattr(module, "AWAY_S", 0.2)
    await voice.tell("link", on=False)
    await until(lambda: shown[-1]["state"] == "end")
    assert shown[-1]["reason"] == "lost"


async def test_a_service_that_goes_away_ends_the_call(parts: Any) -> None:
    svc, voice, _speech = parts
    _, shown = await begin(svc)
    await voice.ws.close()
    await until(lambda: shown[-1]["state"] == "end")
    assert shown[-1]["reason"] == "lost" and svc.calls.call is None


async def test_a_second_call_ends_the_first_and_works(parts: Any) -> None:
    svc, voice, speech = parts
    seen = svc.bus.subscribe()
    first = (await svc.call_link.begin(MAIN_THREAD, "o", "de", False, "h"))["id"]
    old = voice.ws
    second = (await svc.call_link.begin(MAIN_THREAD, "o", "de", False, "h"))["id"]
    await until(lambda: old.state.name == "CLOSED")
    ends = [m for m in (seen.get_nowait() for _ in range(seen.qsize())) if m.get("state") == "end"]
    assert [(m["id"], m["reason"]) for m in ends] == [(first, "replaced")]
    with pytest.raises(KeyError):
        svc.call_link.call(first)
    llm(svc).script = [["Hallo."]]
    speech.words = ["Hallo Puck."]
    await voice.hears()
    await until(lambda: "Hallo." in speech.said)
    svc.call_link.call(second).hang_up()


async def test_nobody_there_is_asked_and_then_hung_up_on(
    parts: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, _voice, speech = parts
    monkeypatch.setattr(module, "STILL_THERE_S", 0.2)
    monkeypatch.setattr(module, "NOBODY_S", 0.4)
    _, shown = await begin(svc)
    await until(lambda: shown and shown[-1]["state"] == "end")
    assert speech.said == ["Bist du noch da?"] and shown[-1]["reason"] == "silence"


async def test_a_slow_model_is_covered_by_a_word(
    parts: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, voice, speech = parts
    monkeypatch.setattr(module, "MOMENT_S", 0.1)
    await begin(svc)
    wait = asyncio.Event()
    for _ in range(2):  # its sound is made once
        wait.clear()
        speech.words, llm(svc).script = ["Und?"], [[wait, "Hier ist die ganze Antwort."]]
        await voice.hears()
        before = len(voice.sounds)
        await until(lambda: len(voice.sounds) > before)  # noqa: B023
        wait.set()
        await until(lambda: len(voice.sounds) > before + 1)  # noqa: B023
    assert speech.said.count("Einen Moment.") == 1


async def test_what_is_missing_is_named(parts: Any) -> None:
    svc, voice, _speech = parts
    voice.healthy = False
    assert await svc.call_link.missing() == "service"
    voice.healthy = True
    svc.settings.speak.model = ""
    assert await svc.call_link.missing() == "speak"
    with pytest.raises(CallRefused):
        await svc.call_link.begin(MAIN_THREAD, "o", "de", False, "h")
    svc.settings.server.voice_url = ""
    assert await svc.call_link.missing() == "service"

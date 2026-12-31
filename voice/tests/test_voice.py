"""The voice service with a device made of the same library: no microphone, no speech model."""

from __future__ import annotations

import asyncio
import json
import math
import os
import struct
import subprocess
import sys
from collections.abc import AsyncIterator
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState

from puck_voice import app as app_module
from puck_voice.address import seen_from_outside
from puck_voice.app import HEAD, make_app
from puck_voice.device import Device
from puck_voice.ears import RATE, Ears
from puck_voice.line import Line
from puck_voice.mouth import STEP, Mouth, at_our_rate


def tone(seconds: float, rate: int = 24_000) -> bytes:
    n = int(seconds * rate)
    return struct.pack(f"<{n}h", *(int(9000 * math.sin(i * 0.06)) for i in range(n)))


# ---------------------------------------------------------------------- the address
OFFER = (
    "v=0\r\na=candidate:abc 1 udp 2130706431 172.20.0.3 50004 typ host\r\n"
    "a=candidate:def 1 udp 1694498815 9.9.9.9 50004 typ srflx raddr 172.20.0.3 rport 50004\r\n"
)


async def test_the_answer_names_the_machine_beside_the_container() -> None:
    sdp = await seen_from_outside(OFFER, "192.0.2.7, [2001:db8::1], 192.0.2.8")
    hosts = [line.split(" ")[4] for line in sdp.split("\r\n") if line.endswith("typ host")]
    assert hosts == ["172.20.0.3", "192.0.2.7", "192.0.2.8"]
    assert all(" 50004 typ host" in li for li in sdp.split("\r\n") if li.endswith("typ host"))
    assert await seen_from_outside(OFFER, "") == OFFER
    assert await seen_from_outside(OFFER, "no-such-name.invalid") == OFFER


# ---------------------------------------------------------------------- the mouth
class Track:
    """Takes what it is given as fast as a test lets it."""

    def __init__(self) -> None:
        self.taken = b""
        self.go = asyncio.Event()

    async def _take(self, sound: bytes) -> bool:
        await self.go.wait()
        await asyncio.sleep(0.001)
        self.taken += sound
        return True

    def add_audio_bytes(self, sound: bytes) -> Any:
        return self._take(sound)


@pytest.fixture()
async def mouth() -> AsyncIterator[tuple[Mouth, Track, list[tuple[int, float]]]]:
    told: list[tuple[int, float]] = []

    async def played(n: int, share: float) -> None:
        told.append((n, share))

    mouth, track = Mouth(played), Track()
    mouth._track = track  # type: ignore[assignment]
    task = asyncio.create_task(mouth.run())
    yield mouth, track, told
    task.cancel()


async def test_it_stops_in_the_middle_and_goes_on_from_there(mouth: Any) -> None:
    mouth, track, told = mouth
    sound = tone(0.6)
    mouth.say(1, 24_000, sound)
    track.go.set()
    while len(track.taken) < 10 * STEP:
        await asyncio.sleep(0.001)
    await mouth.hold()
    [(n, share)] = told
    assert n == 1 and 0.2 < share < 0.6
    before = len(track.taken)
    await asyncio.sleep(0.05)
    assert len(track.taken) <= before + STEP, "at most the piece that was on its way"
    mouth.go_on()
    while told[-1] != (1, 1.0):
        await asyncio.sleep(0.005)
    whole = at_our_rate(24_000, sound)
    assert whole.startswith(track.taken[: 9 * STEP]) and abs(len(track.taken) - len(whole)) <= STEP


async def test_hushed_is_gone_and_the_next_waits_for_go_on(mouth: Any) -> None:
    mouth, track, told = mouth
    track.go.set()
    mouth.say(1, 24_000, tone(4))
    await asyncio.sleep(0.03)
    await mouth.hold()
    mouth.hush()
    mouth.say(2, 24_000, tone(0.1))
    await asyncio.sleep(0.05)
    assert (1, 1.0) not in told and all(n == 1 for n, _ in told)
    mouth.go_on()
    while (2, 1.0) not in told:
        await asyncio.sleep(0.005)


def test_every_rate_becomes_ours() -> None:
    for rate in (16_000, 22_050, 24_000, 48_000):
        out = at_our_rate(rate, tone(0.5, rate))
        assert len(out) % STEP == 0 and abs(len(out) / 96_000 - 0.5) < 0.05


# ---------------------------------------------------------------------- the ears
class Heard:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, over: list[bool]):
        self.voices, self.turns = 0, []  # type: ignore[var-annotated]
        self.ears = Ears(self._voice, self._said)
        self.state = VADState.QUIET

        async def analyze(_: bytes) -> VADState:
            return self.state

        async def end() -> tuple[EndOfTurnState, None]:
            done = over.pop(0)
            return EndOfTurnState.COMPLETE if done else EndOfTurnState.INCOMPLETE, None

        monkeypatch.setattr(self.ears._vad, "analyze_audio", analyze)
        monkeypatch.setattr(self.ears._turn, "analyze_end_of_turn", end)

    async def _voice(self) -> None:
        self.voices += 1

    async def _said(self, sound: bytes) -> None:
        self.turns.append(len(sound) / 2 / RATE)

    async def for_s(self, state: VADState, seconds: float) -> None:
        self.state = state
        for _ in range(round(seconds / 0.02)):
            await self.ears.hear(b"\1\0" * (RATE // 50))


async def test_a_turn_begins_before_it_was_noticed_and_ends_when_it_is_over(monkeypatch) -> None:
    heard = Heard(monkeypatch, [False, True])
    await heard.for_s(VADState.QUIET, 2)
    await heard.for_s(VADState.STARTING, 0.2)
    assert not heard.voices
    await heard.for_s(VADState.SPEAKING, 1)
    await heard.for_s(VADState.STOPPING, 0.2)
    await heard.for_s(VADState.QUIET, 0.4)
    assert heard.voices == 1 and not heard.turns, "only a pause to think"
    await heard.for_s(VADState.SPEAKING, 1)
    await heard.for_s(VADState.QUIET, 0.4)
    [seconds] = heard.turns
    assert heard.voices == 1 and 3.1 < seconds < 3.4
    await heard.for_s(VADState.QUIET, 3)
    assert len(heard.turns) == 1


async def test_a_long_silence_ends_a_turn_whatever_the_model_says(monkeypatch) -> None:
    heard = Heard(monkeypatch, [False])
    await heard.for_s(VADState.SPEAKING, 1)
    await heard.for_s(VADState.QUIET, 1.5)
    assert not heard.turns
    await heard.for_s(VADState.QUIET, 0.3)
    assert len(heard.turns) == 1


async def test_a_muted_microphone_is_silence_so_a_sentence_can_end() -> None:
    heard: list[bytes] = []

    async def hear(sound: bytes) -> None:
        heard.append(sound)

    async def link(_: bool) -> None: ...

    class Muted:
        def audio_input_track(self) -> Any:
            return self

        async def recv(self) -> None:
            await asyncio.sleep(60)

    listening = asyncio.create_task(Line(hear, link)._listen(Muted()))  # type: ignore[arg-type]
    await asyncio.sleep(0.5)
    listening.cancel()
    assert 0.3 < sum(map(len, heard)) / 2 / RATE < 0.5 and not any(map(any, heard))


# ---------------------------------------------------------------------- a whole call
@pytest.fixture()
async def door() -> AsyncIterator[TestClient]:
    async with TestClient(TestServer(make_app())) as client:
        yield client


async def told(ws: Any, what: str, **more: Any) -> dict[str, Any]:
    async with asyncio.timeout(10):
        while True:
            msg = await ws.receive()
            if isinstance(msg.data, str):
                said = json.loads(msg.data)
                if said["is"] == what and more.items() <= said.items():
                    return said


async def test_a_call_from_the_offer_to_the_end(door: TestClient) -> None:
    assert (await (await door.get("/healthz")).json())["ok"]
    device = Device()
    async with door.ws_connect("/call") as ws:
        await told(ws, "here")
        await ws.send_json({"do": "offer", "sdp": await device.offer(), "host": "127.0.0.1"})
        await device.take((await told(ws, "answer"))["sdp"])
        await told(ws, "link", on=True)
        await ws.send_bytes(HEAD.pack(7, 24_000) + tone(0.4))
        await told(ws, "played", n=7, share=1.0)
        await asyncio.sleep(0.3)
        assert device.loud > 10
        # it goes away without a word and comes back with a new connection
        await device.close()
        await told(ws, "link", on=False)
        again = Device()
        await ws.send_json({"do": "offer", "sdp": await again.offer()})
        await again.take((await told(ws, "answer"))["sdp"])
        await told(ws, "link", on=True)
        await ws.send_bytes(HEAD.pack(8, 24_000) + tone(0.2))
        await ws.send_json({"do": "go_on"})
        await told(ws, "played", n=8, share=1.0)
        await ws.send_json({"do": "end"})
        assert (await ws.receive()).data in (None, 1000)
        await again.close()


def test_nothing_reports_home_or_writes_what_it_hears() -> None:
    code = "import os, puck_voice; print(dict(os.environ))"
    env = {**os.environ, "ORT_DISABLE_TELEMETRY": "0", "PIPECAT_SMART_TURN_LOG_DATA": "1"}
    said = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert "'ORT_DISABLE_TELEMETRY': '1'" in said.stdout and "LOG_DATA" not in said.stdout


async def test_only_so_many_at_a_time(door: TestClient) -> None:
    async with door.ws_connect("/call"), door.ws_connect("/call"):
        assert app_module.MOST == 2 and (await door.get("/call")).status == 503


async def test_nothing_is_written_to_files(door: TestClient, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    await test_a_call_from_the_offer_to_the_end(door)
    assert not list(tmp_path.iterdir())

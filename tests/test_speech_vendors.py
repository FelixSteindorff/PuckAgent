"""Voices of a vendor with an interface of its own, against a stand-in for its server."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from nanomuse.config import LLMSettings, Settings
from nanomuse.server.service import MuseService
from nanomuse.speech import vendors, wav
from nanomuse.speech.client import SpeechError, speak

KEY = "el-key"


class Eleven:
    """ElevenLabs as its documentation has it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, dict[str, Any]]] = []
        self.status, self.code = 200, ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content or b"{}")
        self.asked.append((request.url.host, path, body))
        if request.headers.get("xi-api-key") != KEY or "authorization" in request.headers:
            return self._error(401, "invalid_api_key")
        if self.status != 200:
            return self._error(self.status, self.code)
        if path == "/v1/models":
            rows = [("eleven_v4", True), ("eleven_multilingual_v2", True), ("eleven_sts", False)]
            return httpx.Response(
                200, json=[{"model_id": m, "can_do_text_to_speech": can} for m, can in rows]
            )
        if path == "/v2/voices":
            if request.url.params.get("next_page_token") == "more":
                return httpx.Response(200, json={"voices": [{"voice_id": "v2", "name": "Ben"}]})
            first = {"voices": [{"voice_id": "v1", "name": "Clara"}], "has_more": True}
            return httpx.Response(200, json={**first, "next_page_token": "more"})
        if path.startswith("/v1/text-to-speech/"):
            assert request.url.params["output_format"] == "pcm_24000"
            if path.rsplit("/", 1)[1] not in ("v1", "v2"):
                return self._error(404, "voice_not_found")
            return httpx.Response(200, content=b"\x01\x02" * 2400 + b"\x03")
        return self._error(404, "not_found")

    @staticmethod
    def _error(status: int, code: str) -> httpx.Response:
        return httpx.Response(status, json={"detail": {"code": code, "message": code}})

    def paths(self) -> list[str]:
        return [p for _, p, _ in self.asked]


@pytest.fixture()
def eleven() -> Eleven:
    return Eleven()


@pytest.fixture()
def svc(settings: Settings, eleven: Eleven) -> MuseService:
    made = MuseService(settings)
    made.models_page.transport = made.voice.transport = httpx.MockTransport(eleven)
    return made


def _task(view: dict[str, Any]) -> dict[str, Any]:
    return next(t for t in view["tasks"] if t["id"] == "speak")


async def _connected(svc: MuseService) -> str:
    view = await svc.models_page.act({"op": "connect", "vendor": "elevenlabs", "key": KEY})
    assert view["error"] is None
    (row,) = [p for p in view["providers"] if p["label"] == "ElevenLabs"]
    # only for reading aloud, and only the models that do that
    assert [(m["id"], m["for"]) for m in row["models"]] == [
        ("eleven_v4", {"voice": "yes"}),
        ("eleven_multilingual_v2", {"voice": "yes"}),
    ]
    return str(row["id"])


async def test_from_the_key_to_the_voice(svc: MuseService, eleven: Eleven) -> None:
    page = svc.models_page
    assert any(v["id"] == "elevenlabs" for v in page.view()["vendors"])
    pid = await _connected(svc)
    change = {"op": "choose", "task": "speak", "source": pid, "model": "eleven_v4"}
    assert (await page.act(change))["error"] == {"code": "consent", "detail": "ElevenLabs"}
    row = _task(await page.act({**change, "consent": True}))
    # the account's voices wait until somebody looks at them, however often the lists are read
    await page._read_all()
    assert await page._try_task("speak") == ("answers", "")
    assert row["voices"] == [] and row["voices_wait"] is True and row["voice"] == ""
    eleven.asked.clear()
    page.view()
    assert eleven.asked == []
    row = _task(await page.act({"op": "voices"}))
    assert eleven.paths() == ["/v2/voices"] * 2 and row["voices_wait"] is False
    assert row["voices"] == ["v1", "v2"] and row["voice_names"] == {"v1": "Clara", "v2": "Ben"}
    assert row["voice"] == "v1" and row["goes_to"] == "ElevenLabs" and row["has_speed"] is True
    assert row["speeds"][0] == 0.7 and row["speeds"][-1] == 1.2
    await page.act({"op": "voice", "voice": "v2", "speed": 1.1})
    eleven.asked.clear()
    sound, pieces = await svc.voice.speak("Hello there.")
    host, path, body = eleven.asked[0]
    assert len(eleven.asked) == pieces == 1
    assert (host, path) == ("api.elevenlabs.io", "/v1/text-to-speech/v2")
    assert body == {
        "text": "Hello there.",
        "model_id": "eleven_v4",
        "voice_settings": {"speed": 1.1},
    }
    read = wav.read(sound)
    assert read is not None and (read.rate, read.channels, len(read.data)) == (24_000, 1, 4800)
    assert await page._try_task("speak") == ("answers", "")
    # "the service decides" is the account's first voice
    assert _task(await page.act({"op": "voice", "voice": "", "speed": 1}))["voice"] == "v1"


async def test_a_new_key_reads_the_voices_again(svc: MuseService, eleven: Eleven) -> None:
    page = svc.models_page
    pid = await _connected(svc)
    change = {"op": "choose", "task": "speak", "source": pid, "model": "eleven_v4"}
    await page.act({**change, "consent": True})
    row = _task(await page.act({"op": "change", "provider": pid, "key": KEY}))
    assert row["voices"] == ["v1", "v2"] and row["voices_wait"] is False
    # another account's voices are not shown for a key that is refused
    row = _task(await page.act({"op": "change", "provider": pid, "key": "wrong"}))
    assert row["voices"] == [] and row["voices_wait"] is True


async def test_a_wrong_key_connects_nothing(svc: MuseService) -> None:
    view = await svc.models_page.act({"op": "connect", "vendor": "elevenlabs", "key": "wrong"})
    assert view["error"]["code"] == "key"
    assert not svc.connections.endpoints.rows()


@pytest.mark.parametrize(
    "address", ["https://api.elevenlabs.io", "https://api.us.elevenlabs.io/v1"]
)
async def test_its_other_addresses_are_the_same_interface(eleven: Eleven, address: str) -> None:
    slot = LLMSettings(model="eleven_v4", base_url=address, api_key=KEY)
    # without a voice the first one of the account speaks; the speed stays within its limits
    await speak(slot, KEY, "Hi.", speed=2.0, transport=httpx.MockTransport(eleven))
    assert eleven.paths() == ["/v2/voices", "/v2/voices", "/v1/text-to-speech/v1"]
    assert eleven.asked[-1][2]["voice_settings"] == {"speed": 1.2}


@pytest.mark.parametrize(
    ("status", "code", "said"),
    [
        (402, "insufficient_credits", "busy"),
        (429, "concurrent_limit_exceeded", "busy"),
        (403, "voice_access_denied", "key"),
        (404, "voice_not_found", "voice"),
    ],
)
async def test_what_is_wrong_is_said(eleven: Eleven, status: int, code: str, said: str) -> None:
    eleven.status, eleven.code = status, code
    slot = LLMSettings(model="eleven_v4", base_url=vendors.ElevenLabs.address, api_key=KEY)
    with pytest.raises(SpeechError) as failure:
        await speak(slot, KEY, "Hi.", voice="v1", transport=httpx.MockTransport(eleven))
    assert failure.value.code == said


def test_only_its_own_hosts_are_the_vendor() -> None:
    assert vendors.at("https://api.elevenlabs.io.example.com/v1") is None
    assert vendors.at("http://10.0.0.5:8000/v1") is None and vendors.at(None) is None

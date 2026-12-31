"""The two open interfaces for speech: ``/audio/transcriptions`` and ``/audio/speech``.

Local servers and vendors speak both the way OpenAI wrote them down. The address, the key and the
model are the person's choice on the page *Models*. Vendors of voices with an interface of their own
are in ``vendors.py``; nothing here knows a service by name.
"""

from __future__ import annotations

import re

import httpx

from nanomuse.config import LLMSettings
from nanomuse.speech import vendors, wav

#: a long recording on a computer without a graphics card takes its time
HEAR_S = 180.0
SPEAK_S = 60.0
#: one sentence as sound; more is not a sentence
MOST_SOUND = 24 * 1024 * 1024
#: (address, model) → the speeds it refused; remembered until the program ends
_refused: dict[tuple[str, str], set[float]] = {}


class SpeechError(Exception):
    """``code``: ``none`` (nothing chosen), ``key``, ``model``, ``busy``, ``timeout``,
    ``unreachable``, ``too_large``, ``voice`` or ``other``; ``detail`` is the service's word and ``status`` its answer's, 0 without one."""

    def __init__(self, code: str, detail: str = "", status: int = 0):
        super().__init__(detail or code)
        self.code, self.detail, self.status = code, detail[:300], status


def _code(response: httpx.Response) -> str:
    status, said = response.status_code, response.text[:600].lower()
    if status in (401, 403):
        return "key"
    if status == 413:
        return "too_large"
    if status == 429 or status == 503:
        return "busy"
    if status == 402:  # nothing left in the plan
        return "busy"
    if status in (400, 404, 422) and "voice" in said:
        return "voice"
    return "model" if status == 404 or "model" in said else "other"


async def _ask(
    slot: LLMSettings,
    key: str,
    path: str,
    timeout: float,
    transport: httpx.AsyncBaseTransport | None,
    **request: object,
) -> httpx.Response:
    address = (slot.endpoint or slot.address or "").rstrip("/")
    if not address or not slot.model:
        raise SpeechError("none")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return await _send("POST", f"{address}{path}", headers, timeout, transport, **request)


def vendor_send(
    vendor: vendors.Vendor,
    address: str,
    key: str,
    transport: httpx.AsyncBaseTransport | None,
    timeout: float = 8.0,
) -> vendors.Send:
    """How a vendor's own interface is asked: at the person's address, with their key."""
    # an address without the version is the same place
    base = httpx.URL(address).copy_with(path=httpx.URL(vendor.address).path + "/", query=None)
    headers = vendor.headers(key) if key else {}

    async def send(method: str, path: str, **request: object) -> httpx.Response:
        return await _send(method, str(base.join(path)), headers, timeout, transport, **request)

    return send


async def _send(
    method: str,
    url: str,
    headers: dict[str, str],
    timeout: float,
    transport: httpx.AsyncBaseTransport | None,
    **request: object,
) -> httpx.Response:
    from nanomuse.server.models_page import place  # that module uses this one

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=8.0),
            follow_redirects=False,
            trust_env=place(url) == "internet",  # no proxy for a machine at home
            transport=transport,
        ) as client:
            response = await client.request(
                method,
                url,
                headers=headers,
                **request,  # type: ignore[arg-type]
            )
    except httpx.TimeoutException as exc:
        raise SpeechError("timeout", str(exc)) from None
    except httpx.HTTPError as exc:
        raise SpeechError("unreachable", str(exc)) from None
    if response.status_code != 200:
        raise SpeechError(_code(response), response.text.strip(), response.status_code)
    return response


async def transcribe(
    slot: LLMSettings,
    key: str,
    recording: bytes,
    *,
    name: str = "recording.wav",
    mime: str = "audio/wav",
    language: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """The words in a recording; "" when the service heard none."""
    data = {"model": slot.model, "response_format": "json"}
    # the interface wants two letters; "zh-CN" is refused by several servers
    if re.fullmatch(r"[a-z]{2}", short := language.split("-")[0].lower()):
        data["language"] = short
    response = await _ask(
        slot,
        key,
        "/audio/transcriptions",
        HEAR_S,
        transport,
        data=data,
        files={"file": (name, recording, mime)},
    )
    try:
        said = response.json()
    except ValueError:
        raise SpeechError("other", "the answer is no JSON") from None
    if not isinstance(said, dict) or not isinstance(said.get("text"), str):
        raise SpeechError("other", "the answer has no text")
    return " ".join(said["text"].split())


def _perhaps_the_speed(exc: SpeechError) -> bool:
    """Whether a refusal can be about the speed: the request was not understood, or it says so."""
    if exc.status in (400, 422):
        return True
    asked = exc.status >= 400 and exc.code in ("other", "model", "voice")
    return asked and "speed" in exc.detail.lower()


async def speak(
    slot: LLMSettings,
    key: str,
    text: str,
    *,
    voice: str = "",
    speed: float = 1.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    """``text`` as a WAV file. A voice that refuses ``speed`` is asked once more without it, so
    that a speed chosen for another voice never keeps this one silent."""
    place = ((slot.endpoint or slot.address or "").rstrip("/"), slot.model)
    if abs(speed - 1.0) <= 0.01 or speed in _refused.get(place, ()):
        return await _speak(slot, key, text, voice, 1.0, transport)
    try:
        return await _speak(slot, key, text, voice, speed, transport)
    except SpeechError as exc:
        if not _perhaps_the_speed(exc):
            raise
    sound = await _speak(slot, key, text, voice, 1.0, transport)
    _refused.setdefault(place, set()).add(speed)  # it was the speed: without it there is sound
    return sound


async def _speak(
    slot: LLMSettings,
    key: str,
    text: str,
    voice: str,
    speed: float,
    transport: httpx.AsyncBaseTransport | None,
) -> bytes:
    address = slot.endpoint or slot.address or ""
    if (vendor := vendors.at(address)) is not None:
        if not slot.model:
            raise SpeechError("none")
        send = vendor_send(vendor, address, key, transport, SPEAK_S)
        try:
            return await vendor.speak(send, slot.model, text, voice, speed)
        except (ValueError, KeyError, AttributeError):
            raise SpeechError("other", "the answer cannot be read") from None
    body: dict[str, object] = {"model": slot.model, "input": text, "response_format": "wav"}
    if voice:
        body["voice"] = voice
    if abs(speed - 1.0) > 0.01:  # not every service has it, so it is only sent when it is wanted
        body["speed"] = speed
    response = await _ask(slot, key, "/audio/speech", SPEAK_S, transport, json=body)
    raw = response.content
    if len(raw) > MOST_SOUND:
        raise SpeechError("too_large")
    sound = wav.read(raw)
    if sound is None or not sound.data:
        raise SpeechError("other", "the answer is no WAV file with 16 bit samples")
    return wav.write(sound)


__all__ = ["SpeechError", "speak", "transcribe", "vendor_send"]

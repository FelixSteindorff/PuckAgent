"""Vendors of voices with an interface of their own, beside the open one in ``client.py``.

One more vendor is one more class here (or in a file beside it) and a line in ``VENDORS``. The page
*Models* then offers it with the others, asks for its models and voices, and reading aloud goes
through :meth:`Vendor.speak`. Everything else stays as with any service: the person's own key, the
question before texts go to the internet, one sentence at a time.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from nanomuse.speech import wav

#: ``send(method, path, params=…, json=…)``: the path hangs on the vendor's address, ``..`` goes up
#: from its version; raises ``SpeechError`` unless the answer is a 200
Send = Callable[..., Awaitable[httpx.Response]]


class Vendor:
    id = ""
    name = ""
    key_url = ""
    #: where its interface begins, and every host that counts as this vendor
    address = ""
    hosts: tuple[str, ...] = ()
    #: the speeds it has; empty for those of the page
    speeds: tuple[float, ...] = ()

    def headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"}

    async def models(self, send: Send) -> dict[str, list[str]]:
        """Model → what it is for, in the words of ``llm/abilities.py``."""
        raise NotImplementedError

    async def voices(self, send: Send) -> dict[str, str]:
        """The account's voices: what a request names → what a person reads."""
        raise NotImplementedError

    async def speak(self, send: Send, model: str, text: str, voice: str, speed: float) -> bytes:
        """``text`` as a WAV file."""
        raise NotImplementedError


class ElevenLabs(Vendor):
    """https://elevenlabs.io/docs/api-reference (read in December 2026)."""

    id = "elevenlabs"
    name = "ElevenLabs"
    key_url = "https://elevenlabs.io/app/settings/api-keys"
    address = "https://api.elevenlabs.io/v1"
    hosts = (
        "api.elevenlabs.io",
        "api.us.elevenlabs.io",
        "api.eu.residency.elevenlabs.io",
        "api.in.residency.elevenlabs.io",
        "api.sg.residency.elevenlabs.io",
    )
    #: it goes from 0.7 to 1.2
    speeds = (0.7, 0.8, 0.9, 1.0, 1.1, 1.2)
    #: samples without a header; every plan has this rate
    RATE = 24_000
    PAGES = 5

    def headers(self, key: str) -> dict[str, str]:
        return {"xi-api-key": key}

    async def models(self, send: Send) -> dict[str, list[str]]:
        rows = (await send("GET", "models")).json()
        return {
            str(row["model_id"]): ["voice"]
            for row in (rows if isinstance(rows, list) else [])
            if isinstance(row, dict) and row.get("model_id") and row.get("can_do_text_to_speech")
        }

    async def voices(self, send: Send) -> dict[str, str]:
        out: dict[str, str] = {}
        after = ""
        for _ in range(self.PAGES):
            params = {"page_size": "100", **({"next_page_token": after} if after else {})}
            data = (await send("GET", "../v2/voices", params=params)).json()
            for row in data.get("voices") or []:
                if row.get("voice_id"):
                    out[str(row["voice_id"])] = str(row.get("name") or row["voice_id"])[:120]
            after = str(data.get("next_page_token") or "") if data.get("has_more") else ""
            if not after:
                break
        return out

    async def speak(self, send: Send, model: str, text: str, voice: str, speed: float) -> bytes:
        if not voice:  # the interface always wants one
            voice = next(iter(await self.voices(send)), "")
        body: dict[str, Any] = {"text": text, "model_id": model}
        if abs(speed - 1.0) > 0.01:
            body["voice_settings"] = {"speed": min(max(speed, self.speeds[0]), self.speeds[-1])}
        answer = await send(
            "POST",
            f"text-to-speech/{quote(voice, safe='')}",
            params={"output_format": f"pcm_{self.RATE}"},
            json=body,
        )
        raw = answer.content
        return wav.write(wav.Sound(self.RATE, 1, raw[: len(raw) - len(raw) % 2]))


VENDORS: tuple[Vendor, ...] = (ElevenLabs(),)


def at(address: str | None) -> Vendor | None:
    """The vendor an address belongs to; None for the open interface."""
    host = (urlsplit(address or "").hostname or "").lower()
    return next((v for v in VENDORS if host in v.hosts), None)


def by_id(vendor: str) -> Vendor | None:
    return next((v for v in VENDORS if v.id == vendor), None)


__all__ = ["VENDORS", "ElevenLabs", "Send", "Vendor", "at", "by_id"]

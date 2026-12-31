"""Recordings, the two open interfaces for speech, and an answer cut into what is said aloud."""

from __future__ import annotations

import array
import json
import math

import httpx
import pytest

from nanomuse.config import LLMSettings
from nanomuse.speech import client, wav
from nanomuse.speech.text import plain, sentences

SLOT = LLMSettings(provider="openai", model="m", base_url="http://127.0.0.1:9/v1")


def tone(seconds: float = 1.0, loud: float = 0.2, rate: int = wav.RATE) -> bytes:
    """An invented recording: a tone, or silence with ``loud=0``."""
    n = int(rate * seconds)
    samples = array.array("h", (int(32767 * loud * math.sin(i / 8)) for i in range(n)))
    return wav.write(wav.Sound(rate, 1, samples.tobytes()))


def test_a_recording_is_read_also_when_it_was_cut_off() -> None:
    raw = tone(2)
    whole = wav.read(raw)
    assert whole is not None and whole.seconds == 2 and wav.spoken(whole)
    cut = wav.read(raw[: len(raw) // 2 + 1])
    assert cut is not None and 0.9 < cut.seconds < 1.1
    # a service that streams writes no length
    streamed = raw[:40] + b"\xff\xff\xff\xff" + raw[44:]
    assert (found := wav.read(streamed)) is not None and found.seconds == 2


@pytest.mark.parametrize("raw", [b"", b"RIFF", b"ID3" + bytes(40), b"RIFF" + bytes(40), bytes(80)])
def test_what_is_no_recording_is_none(raw: bytes) -> None:
    assert wav.read(raw) is None


def test_silence_is_told_from_a_quiet_voice() -> None:
    for loud, expected in ((0.0, False), (0.0005, False), (0.01, True)):
        sound = wav.read(tone(1, loud))
        assert sound is not None and wav.spoken(sound) is expected


async def test_a_recording_goes_out_as_the_open_interface_has_it() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": " Guten \n Morgen. "})

    said = await client.transcribe(
        SLOT, "k", tone(), language="de-AT", transport=httpx.MockTransport(answer)
    )
    assert said == "Guten Morgen."
    body = seen[0].content
    assert seen[0].url.path == "/v1/audio/transcriptions"
    assert seen[0].headers["authorization"] == "Bearer k"
    assert b'name="language"\r\n\r\nde\r\n' in body and b'filename="recording.wav"' in body


@pytest.mark.parametrize(
    ("status", "text", "code"),
    [
        (401, "no", "key"),
        (413, "big", "too_large"),
        (503, "wait", "busy"),
        (404, "nothing here", "model"),
        (400, "unknown voice", "voice"),
        (500, "oh", "other"),
        (200, "no json", "other"),
        (200, json.dumps({"words": 1}), "other"),
    ],
)
async def test_a_refusal_has_a_reason(status: int, text: str, code: str) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(status, text=text))
    with pytest.raises(client.SpeechError) as refused:
        await client.transcribe(SLOT, "", tone(), transport=transport)
    assert refused.value.code == code


async def test_a_service_that_is_not_there() -> None:
    def gone(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no")

    with pytest.raises(client.SpeechError) as refused:
        await client.speak(SLOT, "", "Hallo", transport=httpx.MockTransport(gone))
    assert refused.value.code == "unreachable"


async def test_a_voice_answers_with_a_wav_file() -> None:
    seen: list[dict[str, object]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=tone(0.5, rate=24_000))

    transport = httpx.MockTransport(answer)
    sound = wav.read(await client.speak(SLOT, "", "Hallo.", voice="anna", transport=transport))
    assert sound is not None and sound.rate == 24_000
    await client.speak(SLOT, "", "Hallo.", speed=1.5, transport=transport)
    assert seen[0] == {"model": "m", "input": "Hallo.", "response_format": "wav", "voice": "anna"}
    assert seen[1]["speed"] == 1.5 and "voice" not in seen[1]
    other = httpx.MockTransport(lambda _: httpx.Response(200, content=b"ID3" + bytes(99)))
    with pytest.raises(client.SpeechError):
        await client.speak(SLOT, "", "Hallo.", transport=other)


@pytest.mark.parametrize(
    ("status", "why"),
    [
        (400, "only speed 1 is supported"),
        (422, '{"detail": [{"type": "extra_forbidden"}]}'),
        (500, "ValueError: speed"),
    ],
)
async def test_a_voice_without_a_speed_speaks_all_the_same(status: int, why: str) -> None:
    slot = SLOT.model_copy(update={"model": f"one-speed-{status}"})
    seen: list[object] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body.get("speed"))
        if "speed" in body:
            return httpx.Response(status, text=why)
        return httpx.Response(200, content=tone(0.1))

    transport = httpx.MockTransport(answer)
    for _ in range(2):
        assert await client.speak(slot, "", "Hallo.", speed=1.25, transport=transport)
    assert seen == [1.25, None, None]  # asked once with it, then never again
    # another speed may be one it has, and another model is another voice
    await client.speak(slot, "", "Hallo.", speed=1.5, transport=transport)
    assert seen[3:] == [1.5, None]


async def test_a_refusal_for_another_reason_says_nothing_about_the_speed() -> None:
    slot = SLOT.model_copy(update={"model": "refuses"})
    seen: list[object] = []
    status, why = 401, "no"

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content).get("speed"))
        return httpx.Response(status, content=tone(0.1) if status == 200 else why.encode())

    transport = httpx.MockTransport(answer)
    for answers, code, asked in (
        ((401, "no"), "key", [1.25]),
        ((429, "speed limit"), "busy", [1.25]),
        ((500, "oh"), "other", [1.25]),
        ((400, "unknown voice"), "voice", [1.25, None]),
    ):
        status, why = answers
        seen.clear()
        with pytest.raises(client.SpeechError) as refused:
            await client.speak(slot, "", "Hallo.", speed=1.25, transport=transport)
        assert refused.value.code == code and seen == asked
    # it was never the speed, so the speed is sent again
    seen.clear()
    status = 200
    await client.speak(slot, "", "Hallo.", speed=1.25, transport=transport)
    assert seen == [1.25]


def test_an_answer_in_the_pieces_it_is_said_in() -> None:
    text = (
        "Morgen um **9 Uhr** ist der Termin bei Dr. Beispiel in der Lindenstr. 4.\n\n"
        "- Ausweis mitnehmen\n- Karte mitnehmen\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n"
        "```python\nprint(1)\n```\n"
        "Mehr steht [auf der Seite](https://praxis.example/anfahrt?x=1)."
    )
    pieces = sentences(text, "de")
    assert pieces[0] == "Morgen um 9 Uhr ist der Termin bei Dr. Beispiel in der Lindenstr. 4."
    whole = " ".join(pieces)
    assert "Ausweis mitnehmen." in whole and "auf der Seite" in whole
    for unsaid in ("*", "|", "print", "https", "example/"):
        assert unsaid not in whole


def test_nothing_to_say_and_far_too_much() -> None:
    assert sentences("") == [] and sentences("```\nx = 1\n```") == [] and sentences("🙂") == []
    long = sentences("wort, " * 400)
    assert len(long) > 1 and all(len(p) <= 400 for p in long)
    assert sum(p.count("wort") for p in long) == 400


def test_a_code_is_not_read_aloud() -> None:
    whole = " ".join(
        sentences("Der Code ist da. Dein Bestätigungscode lautet 482913. Fertig.", "de")
    )
    assert "482913" not in whole and "steht im Chat" in whole
    assert "482913" not in " ".join(sentences("Your verification code: 482913", "en"))
    for text in (
        "Der Zugangscode lautet\nA7-B9-22",
        "Hier ist wie besprochen alles für die Tür. Der Zugangscode lautet:\nA7-B9-22\nBis dann.",
        "Hier ist wie besprochen alles für das Netz. Das Passwort für die Gäste lautet:\nblaues B9",
    ):
        assert "B9" not in " ".join(sentences(text, "de"))


def test_marks_go_and_words_stay() -> None:
    assert (
        plain("# Titel\n> Zitat mit snake_case und 2 * 3")
        == "Titel\nZitat mit snake_case und 2 * 3"
    )

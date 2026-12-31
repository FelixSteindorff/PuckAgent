"""How long Puck takes to answer on a call, with the models this Puck uses.

    bash server/measure-calls.sh

This calls Puck like a device, says some made-up questions with Puck's own voice and writes down
when each part was done, seen from the end of the sentence. The chat it makes for that is deleted
afterwards. The key to Puck comes on the standard input and is shown nowhere.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import statistics
import sys
import wave
from collections.abc import Callable
from typing import Any

import aiohttp
from loguru import logger

from puck_voice.device import LOUD, Device
from puck_voice.mouth import at_our_rate

QUESTIONS = {
    "de": [
        "Wie viele Tage hat der Februar in einem Schaltjahr?",
        "Welche Farbe entsteht aus Blau und Gelb?",
        "Was ist die Hauptstadt von Portugal?",
        "Nenne mir ein Tier, das im Winter schläft.",
        "Wie viele Minuten haben drei Stunden?",
        "Was kann ich aus Äpfeln und Haferflocken machen?",
        "Wie heißt das Gegenteil von teuer?",
        "Warum ist der Himmel am Abend rot?",
        "Welcher Monat kommt nach dem August?",
        "Was nehme ich an einem Regentag mit?",
    ],
    "en": [
        "How many days does February have in a leap year?",
        "Which colour do you get from blue and yellow?",
        "What is the capital of Portugal?",
        "Name an animal that sleeps through the winter.",
        "How many minutes are three hours?",
        "What can I make from apples and oats?",
        "What is the opposite of expensive?",
        "Why is the sky red in the evening?",
        "Which month comes after August?",
        "What should I take along on a rainy day?",
    ],
}
#: seconds from the end of the sentence until: the turn was over, its words were there, the model
#: began to think (if it shows that), it began to write, something was heard, the answer was heard
PARTS = ("turn", "words", "thinks", "model", "sound", "answer")
NAMES = (
    "end noticed",
    "words ready",
    "the model thinks",
    "first word of the model",
    "first sound",
    "the answer",
)
ENOUGH_S = 40.0


class Puck:
    def __init__(self, session: aiohttp.ClientSession, url: str, token: str):
        self.session, self.url, self.token = session, url.rstrip("/"), token
        self.news: list[tuple[float, dict[str, Any]]] = []

    async def ask(self, method: str, path: str, **body: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.token}"}
        async with self.session.request(
            method, self.url + path, json=body or None, headers=headers
        ) as answer:
            if answer.status >= 400:
                raise SystemExit(f"{path}: {answer.status} {(await answer.text())[:200]}")
            if answer.content_type == "application/json":
                return await answer.json()
            return await answer.read()

    async def listen(self) -> None:
        async with self.session.ws_connect(self.url + "/ws", max_msg_size=0) as ws:
            await ws.send_json({"kind": "auth", "token": self.token})
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    self.news.append((now(), msg.json()))

    def since(self, at: float, is_it: Callable[[dict[str, Any]], Any]) -> float | None:
        return next((t for t, msg in self.news if t >= at and is_it(msg)), None)


def now() -> float:
    return asyncio.get_running_loop().time()


async def one(puck: Puck, device: Device, thread: str, sound: bytes) -> dict[str, float]:
    """One question; the seconds of each part."""

    def user(msg: dict[str, Any]) -> bool:
        event = msg.get("event") or {}
        return msg["kind"] == "event" and event.get("type") == "user" and event["thread"] == thread

    begin = now()
    await device.mic.add_audio_bytes(sound)
    end = now()
    first: float | None = None
    answer: float | None = None
    loud = device.loud
    while True:
        await asyncio.sleep(0.005)
        if puck.since(begin, lambda m: m["kind"] == "call" and m["state"] == "end"):
            raise SystemExit("the call ended; the log of the app says why")
        turn = puck.since(begin, lambda m: m["kind"] == "call" and m["state"] == "thinking")
        words = puck.since(begin, user)
        thinks = puck.since(begin, lambda m: m["kind"] == "reasoning_delta")
        model = puck.since(begin, lambda m: m["kind"] == "delta" and m["thread"] == thread)
        if device.loud > loud:
            loud = device.loud
            first = first or device.heard_at
            # before the model wrote anything it was only a word that Puck is at it
            answer = answer or (device.heard_at if model and device.heard_at > model else None)
        # a word that Puck is at it, and nothing more for long: that turn failed
        over = first and now() - device.heard_at > (2.0 if answer else 20.0)
        if over or now() - end > ENOUGH_S:
            break
    times = (turn, words, thinks, model, first, answer)
    return {name: at - end for name, at in zip(PARTS, times, strict=True) if at is not None}


def samples(raw: bytes) -> bytes:
    """The words alone: what a voice leaves empty at the end would count as time to answer."""
    with wave.open(io.BytesIO(raw)) as sound:
        rate, heard = sound.getframerate(), sound.readframes(sound.getnframes())
    step = rate // 100 * 2
    while len(heard) > step and max(map(abs, memoryview(heard[-step:]).cast("h"))) < LOUD:
        heard = heard[:-step]
    return at_our_rate(rate, heard)


async def measure(url: str, token: str, language: str, turns: int) -> None:
    async with aiohttp.ClientSession() as session:
        puck = Puck(session, url, token)
        possible = await puck.ask("GET", "/api/calls")
        if not possible["on"]:
            raise SystemExit(f"no calls here, missing: {possible['missing']}")
        for task in (await puck.ask("GET", "/api/models/page"))["tasks"]:
            if task["id"] in ("chat", "listen", "speak"):
                print(f"{task['id']}: {task['model']}")
        sounds = [
            samples(await puck.ask("POST", "/api/voice/speak", text=q, part=0, language=language))
            for q in (QUESTIONS[language] * turns)[:turns]
        ]
        thread = (await puck.ask("POST", "/api/threads", title="Puck measures"))["id"]
        listening = asyncio.create_task(puck.listen())
        device, rows = Device(), []
        call = ""
        try:
            offer = await device.offer()
            answer = await puck.ask(
                "POST", "/api/calls", thread=thread, sdp=offer, language=language
            )
            call = answer["id"]
            await device.take(answer["sdp"])
            await asyncio.sleep(2)
            print("seconds after the end of the sentence")
            for n, sound in enumerate(sounds, 1):
                row = await one(puck, device, thread, sound)
                rows.append(row)
                print(f"{n:3}  " + "  ".join(f"{k} {v:.2f}" for k, v in row.items()), flush=True)
        finally:
            listening.cancel()
            if call:
                await puck.ask("POST", f"/api/calls/{call}/hang-up", card="")
            await device.close()
            await asyncio.sleep(1)
            await puck.ask("DELETE", f"/api/threads/{thread}")
        print(f"\n{'':25}median   worst")
        for part, name in zip(PARTS, NAMES, strict=True):
            if values := [row[part] for row in rows if part in row]:
                print(f"{name:25}{statistics.median(values):6.2f}{max(values):8.2f}")


def main() -> None:
    logger.remove()
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("url", help="where Puck's server is, such as http://app:8787")
    parser.add_argument("--language", choices=sorted(QUESTIONS), default="de")
    parser.add_argument("--turns", type=int, default=10)
    said = parser.parse_args()
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(measure(said.url, sys.stdin.read().strip(), said.language, said.turns))


if __name__ == "__main__":
    main()

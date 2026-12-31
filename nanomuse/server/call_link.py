"""Between a call (nanomuse/server/calls.py) and the voice service, a container of its own.

The voice service knows sound and has no key: this server asks for the words in a recording and
for the sound of a sentence, with what is chosen on the page *Models*. All of it stays in memory
for as long as it is needed; nothing of the sound is written down or logged.

The protocol is in ``voice/puck_voice/app.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import struct
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from nanomuse.background import spawn
from nanomuse.logger import logger
from nanomuse.server.calls import Call, fixed_lines
from nanomuse.server.events import new_id
from nanomuse.speech import client as speech
from nanomuse.speech import wav

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

_HEAD = struct.Struct("!II")
#: how long a device may be away before its call is over
AWAY_S = 30.0
#: nothing is there after so long: a word that it is being worked on
MOMENT_S = 2.5
#: nobody has said anything for so long: a question, and then the end
STILL_THERE_S, NOBODY_S = 120.0, 180.0
#: so many turns in a row the recogniser failed at
MOST_FAILED = 3
#: the sound of the fixed lines is made once
MOST_KEPT = 40


class CallRefused(Exception):
    """``code``: ``service`` (there is none, or it does not answer), ``listen`` or ``speak``
    (nothing is chosen for it), ``busy``. ``where``: at which step, for the log."""

    def __init__(self, code: str, where: str = ""):
        super().__init__(code)
        self.code, self.where = code, where


def note_refusal(what: str, exc: Exception) -> None:
    """A call that does not come about leaves its reason in the log. Only fixed words: what a
    device sent, addresses and the names of chats and calls are none of the log's business."""
    if isinstance(exc, KeyError):
        why = "there is no such call or chat"
    elif isinstance(exc, ValueError):
        why = "the chat belongs to another device"
    else:
        where = getattr(exc, "where", "")
        why = str(getattr(exc, "code", type(exc).__name__)) + (f", {where}" if where else "")
    logger.warning("call: {} refused: {}", what, why)


class _Line:
    """One call and its connection to the voice service."""

    def __init__(self, link: CallLink, ws: ClientConnection):
        self.link, self.svc, self.ws = link, link.svc, ws
        self.id = new_id("call")
        self.call: Call | None = None
        self.answers: asyncio.Queue[str] = asyncio.Queue()
        self._heard: asyncio.Queue[bytes] = asyncio.Queue()
        self._to_say: asyncio.Queue[tuple[int, int, str]] = asyncio.Queue()
        #: a sentence of an earlier round was hushed before it had a sound
        self._round = 0
        self._failed = 0
        self._linked = False
        self._away: asyncio.TimerHandle | None = None
        self._moment: asyncio.TimerHandle | None = None
        self._last = time.monotonic()
        self._asked = False
        #: how it stands, for a device that begins to watch: what Puck does, and an open question
        self.now: dict[str, Any] | None = None
        self.question: dict[str, Any] | None = None
        self._tasks: list[asyncio.Task[None]] = []

    # ------------------------------------------------------------------ begin and end
    def start(self, call: Call) -> None:
        self.call = call
        if self._linked:
            self._link(call, True)
        else:
            self._come_back()
        for work in (self._out(call), self._say(call), self._understand(call), self._silence(call)):
            self._tasks.append(asyncio.create_task(work, name="call"))

    async def offer(self, sdp: str, host: str) -> str:
        await self._send({"do": "offer", "sdp": sdp, "host": host})
        try:
            return await asyncio.wait_for(self.answers.get(), 15)
        except TimeoutError:
            raise CallRefused("service", "it did not answer the offer") from None

    async def read(self) -> None:
        """What the voice service says, until one of the two hangs up."""
        try:
            async for raw in self.ws:
                if isinstance(raw, bytes):
                    self._heard.put_nowait(raw)
                else:
                    self._told(json.loads(raw))
        except (WebSocketException, OSError, ValueError) as exc:
            logger.info("the voice service went away: {}", type(exc).__name__)
        finally:
            if self.call is not None:
                self.svc.calls.end("lost", self.call)
            for timer in (self._away, self._moment):
                if timer is not None:
                    timer.cancel()

    def _told(self, msg: dict[str, Any]) -> None:
        what, call = msg.get("is"), self.call
        if what == "answer":
            self.answers.put_nowait(str(msg["sdp"]))
        if what == "link":
            self._linked = bool(msg.get("on"))
        if call is None or call.ended:
            return
        call.alive()
        if what == "played":
            self._last = time.monotonic()
            call.said(int(msg["n"]), float(msg["share"]))
        elif what == "voice":
            self._last, self._asked = time.monotonic(), False
            call.speaking(True)
            self.show("listening")
        elif what == "link":
            self._link(call, self._linked)

    def _link(self, call: Call, on: bool) -> None:
        if on:
            if self._away is not None:
                self._away.cancel()
                self._away = None
            self._last = time.monotonic()
            spawn(self._send({"do": "go_on"}), "a call goes on")
            self.show("on")
        else:
            call.speaking(False)
            # the device says it anew when it is back
            call.output(call.private, call.away)
            self._come_back()
            self.show("away")

    def _come_back(self) -> None:
        if self._away is None and self.call is not None:
            loop = asyncio.get_running_loop()
            self._away = loop.call_later(AWAY_S, self.svc.calls.end, "lost", self.call)

    async def close(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            if task is not asyncio.current_task():
                task.cancel()
        with contextlib.suppress(WebSocketException, OSError):
            await self.ws.close()

    async def _send(self, msg: dict[str, Any] | bytes) -> None:
        with contextlib.suppress(WebSocketException, OSError):
            await self.ws.send(msg if isinstance(msg, bytes) else json.dumps(msg))

    def show(self, state: str, **more: Any) -> None:
        """For the device: ``on``, ``listening``, ``thinking``, ``away``, ``ready``,
        ``proof``, ``card_over`` or ``end``."""
        assert self.call is not None
        if state in ("ready", "proof"):
            self.question = {"state": state, **more}
        elif state != "card_over":
            self.now = {"state": state, **more}
        elif self.question is not None and self.question["card"] == more["card"]:
            self.question = None
        self.svc.bus.publish(
            {"kind": "call", "id": self.id, "thread": self.call.thread.id, "state": state, **more}
        )

    # ------------------------------------------------------------------ from Puck to the voice
    async def _out(self, call: Call) -> None:
        while True:
            msg = await call.out.get()
            kind = msg["kind"]
            if kind == "say":
                self._to_say.put_nowait((self._round, msg["n"], msg["text"]))
            elif kind == "hush":
                self._round += 1
                await self._send({"do": "hush"})
            elif kind == "go_on":
                await self._send({"do": "go_on"})
            elif kind == "ready":
                self.show("ready", **{k: msg[k] for k in ("card", "seen", "about")})
            elif kind == "proof":
                self.show("proof", **{k: msg[k] for k in ("card", "about", "yes")})
            elif kind == "card_over":
                self.show("card_over", card=msg["card"], status=msg["status"])
            elif kind == "working" and msg["on"]:
                self.show("thinking")
            elif kind == "end":
                self.show("end", reason=msg["reason"])
                await self._send({"do": "end"})
                await self.close()
                return

    async def _say(self, call: Call) -> None:
        while True:
            round_, n, text = await self._to_say.get()
            if round_ != self._round:
                continue
            try:
                sound = await self.link.sound(text, call.language)
            except speech.SpeechError as exc:
                # nobody hears anything any more; the answer is whole in the chat
                logger.warning("the voice of a call failed: {}", exc.code)
                self.svc.calls.end("speak", call)
                return
            if round_ == self._round:
                await self._send(_HEAD.pack(n, sound.rate) + sound.data)

    # ------------------------------------------------------------------ from the voice to Puck
    async def _understand(self, call: Call) -> None:
        while True:
            sound = await self._heard.get()
            self.show("thinking")
            try:
                words = await self.link.words(sound, call.language)
                self._failed = 0
            except speech.SpeechError as exc:
                logger.warning("a turn of a call was not recognised: {}", exc.code)
                words = ""
                self._failed += 1
                if self._failed >= MOST_FAILED:
                    self.svc.calls.end("listen", call)
                    return
                if not call.talks:
                    call.say("again")
            self._last = time.monotonic()
            if any(c.isalnum() for c in words):
                call.heard(words)
                self._wait_a_moment(call)
            else:
                self.show("on")  # a cough: it goes on where it was
            call.speaking(False)
            call.out.put_nowait({"kind": "go_on"})

    def _wait_a_moment(self, call: Call) -> None:
        def late() -> None:
            if call.waits_for_words:
                call.say("moment")

        if self._moment is not None:
            self._moment.cancel()
        self._moment = asyncio.get_running_loop().call_later(MOMENT_S, late)

    async def _silence(self, call: Call) -> None:
        """An open microphone nobody speaks into any more does not stay open for ever."""
        while True:
            await asyncio.sleep(min(5.0, STILL_THERE_S / 4))
            if call.confirming:
                # they read what they confirm, and type with the microphone closed
                self._last, self._asked = time.monotonic(), False
                continue
            if not call.quiet:
                self._last = time.monotonic() if not self._asked else self._last
                continue
            silent = time.monotonic() - self._last
            if self._asked and silent > NOBODY_S - STILL_THERE_S:
                self.svc.calls.end("silence", call)
                return
            if not self._asked and silent > STILL_THERE_S:
                self._asked = True
                call.say("there")


class CallLink:
    def __init__(self, svc: MuseService):
        self.svc = svc
        self.line: _Line | None = None
        self.transport: httpx.AsyncBaseTransport | None = None
        self._kept: dict[tuple[str, ...], wav.Sound] = {}

    @property
    def url(self) -> str:
        return self.svc.settings.server.voice_url.rstrip("/")

    async def missing(self) -> str:
        """What a call needs and does not have; "" when one can be made."""
        for task in ("listen", "speak"):
            if not self.svc.voice.can(task):
                return task if self.url else "service"
        if not self.url:
            return "service"
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                there = (await client.get(f"{self.url}/healthz")).json()
        except (httpx.HTTPError, ValueError):
            return "service"
        return "" if isinstance(there, dict) and there.get("puck_voice") else "service"

    async def begin(
        self, thread: str, sdp: str, language: str, private: bool, host: str
    ) -> dict[str, Any]:
        if missing := await self.missing():
            where = "it does not answer" if self.url else "none is set up"
            raise CallRefused(
                missing, where if missing == "service" else "nothing is chosen for it"
            )
        self.svc.calls.check(thread)
        parts = urlsplit(self.url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        try:
            ws = await connect(
                f"{scheme}://{parts.netloc}{parts.path}/call",
                proxy=None,
                open_timeout=5,
                max_size=16 * 1024 * 1024,
            )
        except (WebSocketException, OSError, TimeoutError) as exc:
            if "503" in str(exc):
                raise CallRefused("busy", "it has no free line") from None
            raise CallRefused("service", f"no connection ({type(exc).__name__})") from None
        line = _Line(self, ws)
        reading = spawn(line.read(), "the voice of a call")
        try:
            answer = await line.offer(sdp, host)
            call = self.svc.calls.start(thread, language, private)
        except BaseException:
            reading.cancel()
            await line.close()
            raise
        self.line = line
        line.start(call)
        return {"id": line.id, "sdp": answer}

    def _of(self, call_id: str) -> _Line:
        line = self.line
        if line is None or line.id != call_id or line.call is None or line.call.ended:
            raise KeyError(call_id)
        return line

    def call(self, call_id: str) -> Call:
        call = self._of(call_id).call
        assert call is not None
        return call

    def stands(self, call_id: str) -> list[dict[str, Any]]:
        """How the call stands, as it was shown last; also when it is over."""
        line = self.line
        if line is None or line.id != call_id:
            raise KeyError(call_id)
        return [news for news in (line.now, line.question) if news is not None]

    async def again(self, call_id: str, sdp: str, host: str) -> str:
        return await self._of(call_id).offer(sdp, host)

    async def close(self) -> None:
        if self.line is not None:
            await self.line.close()

    # ------------------------------------------------------------------ words and sound
    async def words(self, sound: bytes, language: str) -> str:
        recording = wav.Sound(wav.RATE, 1, sound)
        if not await asyncio.to_thread(wav.spoken, recording):
            return ""
        slot, key = self.svc.voice.slot("listen")
        chosen = self.svc._reply_language()
        with self.svc.models_page.using("listen"):
            return await speech.transcribe(
                slot,
                key,
                wav.write(recording),
                language=chosen or language,
                transport=self.transport,
            )

    async def sound(self, text: str, language: str) -> wav.Sound:
        slot, key = self.svc.voice.slot("speak")
        said = self.svc.settings.speak
        what = (slot.address or "", slot.model, said.voice, str(said.speed), text)
        if kept := self._kept.get(what):
            return kept
        with self.svc.models_page.using("speak"):
            raw = await speech.speak(
                slot, key, text, voice=said.voice, speed=said.speed, transport=self.transport
            )
        read = wav.read(raw)
        assert read is not None  # speak() looked
        sound = await asyncio.to_thread(wav.mono, read)
        if text in fixed_lines(language) and len(self._kept) < MOST_KEPT:
            self._kept[what] = sound
        return sound


__all__ = ["CallLink", "CallRefused", "note_refusal"]

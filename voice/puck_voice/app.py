"""The door: Puck's server opens one WebSocket per call.

It has no password. Who comes in gets nothing of Puck, only a voice that says what they send; and
the port is for the network of the containers, not for the outside.

From Puck, as JSON with ``do``: ``offer`` (``sdp``, ``host``: where the device reached Puck),
``hush``, ``go_on``, ``end``; as bytes one sentence, ``n`` and the rate in front (:data:`HEAD`),
then 16 bit samples, one channel. To Puck, as JSON with ``is``: ``answer`` (``sdp``), ``link``
(``on``), ``voice`` (somebody began to speak), ``played`` (``n``, ``share``), ``here`` every few
seconds; as bytes what was said in one turn, 16 bit samples, 16 kHz, one channel.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import struct
from typing import Any

from aiohttp import WSMsgType, web
from loguru import logger

from puck_voice.address import seen_from_outside
from puck_voice.ears import Ears
from puck_voice.line import Line
from puck_voice.mouth import Mouth

#: calls at a time; Puck itself has one, and a second may begin while the first one ends
MOST = 2
HERE_S = 5.0
HEAD = struct.Struct("!II")
#: one sentence as sound
MOST_BYTES = 24 * 1024 * 1024
AT_ONCE = web.AppKey("at_once", asyncio.Semaphore)
ADDRESS = web.AppKey("address", str)


class Session:
    def __init__(self, ws: web.WebSocketResponse, address: str):
        self.ws, self.address = ws, address
        self.mouth = Mouth(self._played)
        self.ears = Ears(self._voice, self._said)
        self.line = Line(self.ears.hear, self._link)

    async def tell(self, what: str, **more: Any) -> None:
        with contextlib.suppress(ConnectionError, RuntimeError):
            await self.ws.send_json({"is": what, **more})

    async def _played(self, n: int, share: float) -> None:
        await self.tell("played", n=n, share=round(share, 3))

    async def _voice(self) -> None:
        # silent at once; whether it was an interruption or a cough the words will say
        await self.mouth.hold()
        await self.tell("voice")

    async def _said(self, sound: bytes) -> None:
        with contextlib.suppress(ConnectionError, RuntimeError):
            await self.ws.send_bytes(sound)

    async def _link(self, on: bool) -> None:
        if not on:
            await self.mouth.hold()
            self.ears.forget()
        await self.tell("link", on=on)

    async def _here(self) -> None:
        while True:
            await self.tell("here")
            await asyncio.sleep(HERE_S)

    async def run(self) -> None:
        here = asyncio.create_task(self._here())
        speaking = asyncio.create_task(self.mouth.run())
        try:
            async for msg in self.ws:
                if msg.type == WSMsgType.BINARY and len(msg.data) > HEAD.size:
                    n, rate = HEAD.unpack_from(msg.data)
                    self.mouth.say(n, rate, msg.data[HEAD.size :])
                elif msg.type == WSMsgType.TEXT:
                    if not await self._do(json.loads(msg.data)):
                        break
        finally:
            for task in (here, speaking):
                task.cancel()
            await asyncio.gather(here, speaking, return_exceptions=True)
            await self.line.close()
            await self.ears.close()

    async def _do(self, msg: dict[str, Any]) -> bool:
        what = msg.get("do")
        if what == "offer":
            sdp = await self.line.answer(str(msg["sdp"]), self.mouth.track())
            outside = await seen_from_outside(sdp, self.address or str(msg.get("host") or ""))
            await self.tell("answer", sdp=outside)
        elif what == "hush":
            self.mouth.hush()
        elif what == "go_on":
            self.mouth.go_on()
        return what != "end"


async def call(request: web.Request) -> web.StreamResponse:
    at_once = request.app[AT_ONCE]
    if at_once.locked():
        raise web.HTTPServiceUnavailable(text="busy")
    async with at_once:
        ws = web.WebSocketResponse(max_msg_size=MOST_BYTES, heartbeat=20)
        await ws.prepare(request)
        try:
            await Session(ws, request.app[ADDRESS]).run()
        except Exception:  # noqa: BLE001 - one call must not take the service with it
            logger.exception("a call broke off")
        await ws.close()
        return ws


async def healthz(_: web.Request) -> web.Response:
    return web.json_response({"ok": True, "puck_voice": 1})


def make_app(address: str = "") -> web.Application:
    app = web.Application()
    app[AT_ONCE] = asyncio.Semaphore(MOST)
    app[ADDRESS] = address
    app.add_routes([web.get("/healthz", healthz), web.get("/call", call)])
    return app

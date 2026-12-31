"""The connection to the device: WebRTC, by Pipecat's small transport."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import av
from aiortc.mediastreams import MediaStreamError
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import RawAudioTrack

from puck_voice.ears import RATE

#: a device that is muted sends nothing; to the ears that is silence, or a sentence cut off by it
#: would never end
GAP_S = 0.2
SILENCE = bytes(2 * RATE // 50)


class Line:
    def __init__(
        self, hear: Callable[[bytes], Awaitable[None]], link: Callable[[bool], Awaitable[None]]
    ):
        self._hear, self._link = hear, link
        self._connection: SmallWebRTCConnection | None = None
        self._tasks: list[asyncio.Task[None]] = []

    async def answer(self, sdp: str, out: RawAudioTrack) -> str:
        """A device calls, or calls again after it lost the connection."""
        await self.close()
        connection = self._connection = SmallWebRTCConnection(connection_timeout_secs=20)
        await connection.initialize(sdp, "offer")
        connection.replace_audio_track(out)
        await connection.connect()
        self._tasks = [
            asyncio.create_task(self._watch(connection)),
            asyncio.create_task(self._listen(connection)),
        ]
        answer = connection.get_answer()
        assert answer is not None
        return str(answer["sdp"])

    async def _watch(self, connection: SmallWebRTCConnection) -> None:
        # aiortc does not say that a device went away; its pings stop (``is_connected``)
        was = False
        while True:
            now = connection.is_connected()
            if now != was:
                was = now
                await self._link(now)
            await asyncio.sleep(0.25)

    async def _listen(self, connection: SmallWebRTCConnection) -> None:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        track = connection.audio_input_track()
        while track is not None:
            try:
                frame = await asyncio.wait_for(track.recv(), GAP_S)
            except TimeoutError:
                for _ in range(round(GAP_S * 50)):
                    await self._hear(SILENCE)
                continue
            except MediaStreamError:
                return
            if isinstance(frame, av.AudioFrame):
                for part in resampler.resample(frame):
                    await self._hear(bytes(part.planes[0])[: part.samples * 2])

    async def close(self) -> None:
        connection, self._connection = self._connection, None
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if connection is not None:
            with contextlib.suppress(Exception):
                await connection.disconnect()

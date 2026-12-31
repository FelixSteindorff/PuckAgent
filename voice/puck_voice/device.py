"""A device made of the same library, without microphone and loudspeaker: for measuring (measure.py)
and for the tests."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from pipecat.transports.smallwebrtc.transport import RawAudioTrack

#: loud enough to be a voice and not the noise of the codec
LOUD = 600


class Device:
    def __init__(self) -> None:
        self.pc = RTCPeerConnection(RTCConfiguration([]))  # and no server on the internet
        self.mic = RawAudioTrack(sample_rate=48_000)
        self.pc.addTrack(self.mic)
        self.channel = self.pc.createDataChannel("pings")
        #: pieces of 20 ms with a voice in them, and when the last of them came
        self.loud, self.heard_at = 0, 0.0
        self._tasks: list[asyncio.Task[None]] = []

        @self.pc.on("track")
        def on_track(track: Any) -> None:
            self._tasks.append(asyncio.ensure_future(self._listen(track)))

    async def _listen(self, track: Any) -> None:
        with contextlib.suppress(Exception):
            while True:
                frame = await track.recv()
                if int(abs(frame.to_ndarray()).max()) > LOUD:
                    self.loud += 1
                    self.heard_at = asyncio.get_running_loop().time()

    async def _ping(self) -> None:
        while True:
            if self.channel.readyState == "open":
                self.channel.send("ping")
            await asyncio.sleep(0.5)

    async def offer(self) -> str:
        await self.pc.setLocalDescription(await self.pc.createOffer())
        return str(self.pc.localDescription.sdp)

    async def take(self, sdp: str) -> None:
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp, "answer"))
        self._tasks.append(asyncio.ensure_future(self._ping()))

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        await self.pc.close()

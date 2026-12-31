"""What Puck says, sentence by sentence: it can stop in the middle and go on from there, and it
knows how much of each sentence was played."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import av
from pipecat.transports.smallwebrtc.transport import RawAudioTrack

RATE = 48_000
#: what is handed to the connection at a time; more would sound on after a stop
STEP = RATE // 50 * 2


@dataclass
class Sentence:
    n: int
    sound: bytes
    at: int = 0


def at_our_rate(rate: int, sound: bytes) -> bytes:
    frame = av.AudioFrame(format="s16", layout="mono", samples=len(sound) // 2)
    frame.planes[0].update(sound[: len(sound) // 2 * 2].ljust(frame.planes[0].buffer_size, b"\0"))
    frame.sample_rate = rate
    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    out = b"".join(
        bytes(f.planes[0])[: f.samples * 2]
        for f in [*resampler.resample(frame), *resampler.resample(None)]
    )
    return out + bytes(-len(out) % STEP)


class Mouth:
    def __init__(self, played: Callable[[int, float], Awaitable[None]]):
        self._played = played
        self._waits: deque[Sentence] = deque()
        self._track: RawAudioTrack | None = None
        self._going = asyncio.Event()
        self._held = False

    def track(self) -> RawAudioTrack:
        """The way out, new for every connection."""
        self._track = RawAudioTrack(sample_rate=RATE)
        return self._track

    def say(self, n: int, rate: int, sound: bytes) -> None:
        if 8_000 <= rate <= 192_000 and len(sound) > 1:
            self._waits.append(Sentence(n, at_our_rate(rate, sound)))
            self._look()

    async def hold(self) -> None:
        """Silent for now, and how far it got is told."""
        self._held = True
        self._look()
        if self._waits and self._waits[0].at:
            now = self._waits[0]
            await self._played(now.n, min(0.999, now.at / len(now.sound)))

    def go_on(self) -> None:
        self._held = False
        self._look()

    def hush(self) -> None:
        self._waits.clear()
        self._look()

    def _look(self) -> None:
        if self._waits and not self._held:
            self._going.set()
        else:
            self._going.clear()

    async def run(self) -> None:
        while True:
            await self._going.wait()
            now, track = self._waits[0], self._track
            if track is None:
                await asyncio.sleep(0.05)
                continue
            part = now.sound[now.at : now.at + STEP]
            # comes back when the connection has taken it; False when that one is gone
            if not await track.add_audio_bytes(part):
                await asyncio.sleep(0.05)
                continue
            if not self._waits or self._waits[0] is not now:
                continue  # hushed meanwhile
            now.at += len(part)
            if now.at >= len(now.sound):
                self._waits.popleft()
                self._look()
                await self._played(now.n, 1.0)

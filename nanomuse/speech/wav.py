"""Recordings: 16 bit PCM in a WAV file, which every device plays and every service takes.

Read with care: a recording that was cut off (the app was closed) has a header with the wrong
length, and a service that streams writes one with no length at all. The samples count.
"""

from __future__ import annotations

import array
import io
import struct
import sys
import wave
from dataclasses import dataclass

#: what the devices record in
RATE = 16_000
_FRAME_S = 0.03
#: of full scale. A microphone in a silent room stays below it; a whisper close to it does not.
_QUIET = 0.0025
#: so many frames above that in a row, or nobody spoke
_SPOKEN_FRAMES = 4


@dataclass(frozen=True)
class Sound:
    rate: int
    channels: int
    data: bytes  # 16 bit little endian, interleaved

    @property
    def seconds(self) -> float:
        return len(self.data) / (2 * self.channels * self.rate)


def read(raw: bytes) -> Sound | None:
    """The samples of a WAV file; None for any other file and for other kinds of samples."""
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        return None
    at, rate, channels = 12, 0, 0
    while at + 8 <= len(raw):
        name, size = raw[at : at + 4], struct.unpack("<I", raw[at + 4 : at + 8])[0]
        at += 8
        if name == b"fmt " and size >= 16 and at + 16 <= len(raw):
            kind, channels, rate, _, _, bits = struct.unpack("<HHIIHH", raw[at : at + 16])
            if kind == 0xFFFE and size >= 26 and at + 26 <= len(raw):
                kind = struct.unpack("<H", raw[at + 24 : at + 26])[0]
            if kind != 1 or bits != 16 or channels not in (1, 2) or not 8_000 <= rate <= 192_000:
                return None
        elif name == b"data":
            if not rate:
                return None
            data = raw[at:] if size == 0 or at + size > len(raw) else raw[at : at + size]
            whole = len(data) - len(data) % (2 * channels)
            return Sound(rate, channels, data[:whole])
        at += size + size % 2
    return None


def write(sound: Sound) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(sound.channels)
        f.setsampwidth(2)
        f.setframerate(sound.rate)
        f.writeframes(sound.data)
    return out.getvalue()


def mono(sound: Sound) -> Sound:
    if sound.channels == 1:
        return sound
    both = array.array("h")
    both.frombytes(sound.data)
    if sys.byteorder == "big":
        both.byteswap()
    one = array.array("h", ((a + b) // 2 for a, b in zip(both[::2], both[1::2], strict=True)))
    if sys.byteorder == "big":
        one.byteswap()
    return Sound(sound.rate, 1, one.tobytes())


def spoken(sound: Sound) -> bool:
    """Whether there can be speech in it. Only clear silence says no: recognisers make words up
    for that. Anything louder is the recogniser's to judge, so that nobody is missed."""
    samples = array.array("h")
    samples.frombytes(sound.data)
    if sys.byteorder == "big":
        samples.byteswap()
    step = max(1, int(sound.rate * _FRAME_S)) * sound.channels
    row = 0
    for at in range(0, len(samples), step):
        frame = samples[at : at + step : 3 * sound.channels]
        mean = sum(frame) / len(frame)  # a cheap microphone's constant offset is no sound
        loud = (sum((s - mean) ** 2 for s in frame) / len(frame)) ** 0.5 / 32768
        row = row + 1 if loud > _QUIET else 0
        if row >= _SPOKEN_FRAMES:
            return True
    return False


__all__ = ["RATE", "Sound", "mono", "read", "spoken", "write"]

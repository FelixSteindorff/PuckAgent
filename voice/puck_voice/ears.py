"""What the person says: when they begin, and all of it once their turn is over."""

from __future__ import annotations

from collections import deque
from collections.abc import Awaitable, Callable

from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams, VADState

RATE = 16_000
#: speech for so long is no click of a key
BEGINS_S = 0.2
#: so much silence, and the model is asked whether the sentence is over
PAUSE_S = 0.25
#: and after so much it is over, whatever the model says
OVER_S = 1.6
#: what was said before it was noticed that somebody speaks
BEFORE_S = 0.6
MOST_S = 120.0


class Ears:
    def __init__(
        self, voice: Callable[[], Awaitable[None]], said: Callable[[bytes], Awaitable[None]]
    ):
        self._voice, self._said = voice, said
        self._vad = SileroVADAnalyzer(params=VADParams(start_secs=BEGINS_S, stop_secs=PAUSE_S))
        self._vad.set_sample_rate(RATE)
        self._turn = LocalSmartTurnAnalyzerV3(params=SmartTurnParams(stop_secs=OVER_S))
        self._turn.set_sample_rate(RATE)
        self._turn.update_vad_start_secs(BEGINS_S)
        self._before: deque[bytes] = deque()
        self._sound = bytearray()
        self._in_turn = False
        self._speaks = False

    def forget(self) -> None:
        self._before.clear()
        self._sound.clear()
        self._in_turn = self._speaks = False
        self._turn.clear()

    async def hear(self, chunk: bytes) -> None:
        """The next piece of the microphone's sound, about 20 ms."""
        state = await self._vad.analyze_audio(chunk)
        # STARTING and STOPPING are guesses: it stays as it was until they are certain
        speaks = state in (VADState.SPEAKING, VADState.STOPPING)
        if self._in_turn:
            self._sound += chunk
        else:
            self._before.append(chunk)
            while sum(map(len, self._before)) > BEFORE_S * RATE * 2:
                self._before.popleft()
        over = self._turn.append_audio(chunk, speaks) == EndOfTurnState.COMPLETE
        began, paused = speaks and not self._speaks, self._speaks and not speaks
        self._speaks = speaks
        if began and not self._in_turn:
            self._in_turn = True
            self._sound = bytearray(b"".join(self._before))
            self._before.clear()
            await self._voice()
        if not self._in_turn:
            return
        if paused and not over:
            answer, _ = await self._turn.analyze_end_of_turn()
            over = answer == EndOfTurnState.COMPLETE
        if over or len(self._sound) > MOST_S * RATE * 2:
            sound = bytes(self._sound)
            self.forget()
            await self._said(sound)

    async def close(self) -> None:
        await self._vad.cleanup()
        await self._turn.cleanup()

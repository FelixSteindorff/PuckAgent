"""A sign-in that began in a window and ends in the browser.

The desktop app's window opens a vendor's page in the browser, so the vendor sends another program
back than the one that began. That return is not trusted with anything: it is put aside unopened,
and the browser is shown a short code for it. Only the window that began (its cookie, and the
app's token) can fetch it, with that code, and only then is the vendor's code traded for a token.

The code goes from the browser to the window and never the other way. Whoever sends somebody else a
sign-in link to get at their account would have to be told the code by them; the window is never
told that there is one. The state and PKCE of the sign-in stay as they are.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

#: as long as the window's cookie lives
WINDOW_S = 1800
#: vendors keep their own codes for about as long
CODE_S = 600
TRIES = 5


class NoMatch(RuntimeError):
    """``reason`` is one of the words of :data:`nanomuse.connectors.SIGN_IN_WHY`."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class _Window:
    began: float
    tries: int = 0
    #: the vendor's return, once: the address, the code shown for it, and when
    url: str = ""
    code: str = ""
    returned: float = 0.0


class Handovers:
    def __init__(self) -> None:
        self._windows: dict[str, _Window] = {}

    def begin(self) -> str:
        """The session of one sign-in from a window; every sign-in gets its own."""
        now = time.monotonic()
        self._windows = {k: w for k, w in self._windows.items() if now - w.began < WINDOW_S}
        session = secrets.token_urlsafe(24)
        self._windows[session] = _Window(now)
        return session

    def _live(self, session: str) -> _Window | None:
        window = self._windows.get(session)
        if window is None or time.monotonic() - window.began >= WINDOW_S:
            return None
        return window

    def waits(self, session: str) -> bool:
        return self._live(session) is not None

    def put(self, session: str, url: str) -> str:
        """Keep the return, answer with its code. The first one counts, every other is refused."""
        window = self._live(session)
        if window is None or window.url:
            raise NoMatch("expired")
        window.url, window.returned = url, time.monotonic()
        window.code = f"{secrets.randbelow(10**8):08d}"
        return window.code

    def take(self, session: str, code: str) -> str:
        """The return this window waits for, once. A wrong code and a return that is not there yet
        answer alike; after a few tries the sign-in is over."""
        window = self._live(session)
        if window is None:
            raise NoMatch("expired")
        if window.url and time.monotonic() - window.returned >= CODE_S:
            del self._windows[session]
            raise NoMatch("expired")
        given = "".join(c for c in code if "0" <= c <= "9")
        if window.url and secrets.compare_digest(window.code, given):
            del self._windows[session]
            return window.url
        window.tries += 1
        if window.tries >= TRIES:
            del self._windows[session]
            raise NoMatch("tries")
        raise NoMatch("code")

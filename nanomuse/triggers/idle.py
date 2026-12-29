"""A standing connection to a mailbox that says when something arrives (IMAP IDLE, RFC 2177).

It only rings: the mail itself is read by :class:`nanomuse.triggers.mail.MailWatcher`, the same
way as on a poll. If the server cannot do this or the connection breaks, polling goes on, so
nothing is missed, it only takes longer.
"""

from __future__ import annotations

import imaplib
import select
import socket
import threading
from collections.abc import Callable

from nanomuse.logger import logger

#: how long one IDLE lasts; servers drop a connection that stays silent for about half an hour
IDLE_S = 9 * 60
FIRST_RETRY_S, LAST_RETRY_S = 30.0, 900.0


class InboxBell:
    """One thread per mailbox, blocked on the socket nearly all the time."""

    def __init__(self, host: str, port: int, user: str, password: str, ring: Callable[[], None]):
        self.host, self.port, self.user, self.password = host, port, user, password
        self.ring = ring
        self.live = False  # connected and waiting: no need to poll
        self._stop = threading.Event()
        self._imap: imaplib.IMAP4 | None = None
        self._thread = threading.Thread(target=self._run, name=f"inbox-{host}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.live = False
        imap = self._imap
        if imap is not None:
            try:
                imap.sock.shutdown(socket.SHUT_RDWR)  # wakes the thread
            except OSError:
                pass

    def _run(self) -> None:
        pause = FIRST_RETRY_S
        while not self._stop.is_set():
            try:
                with imaplib.IMAP4_SSL(self.host, self.port, timeout=30) as imap:
                    self._imap = imap
                    imap.login(self.user, self.password)
                    # asked again: some servers only say it after the sign-in
                    if b"IDLE" not in b" ".join(imap.capability()[1]).upper().split():
                        logger.info("{} cannot announce new mail; it is polled", self.host)
                        return
                    if imap.select("INBOX", readonly=True)[0] != "OK":
                        raise OSError("cannot open INBOX")
                    self.live, pause = True, FIRST_RETRY_S
                    while not self._stop.is_set():
                        # also right after connecting: something may have come meanwhile
                        self.ring()
                        self._idle(imap)
            except (imaplib.IMAP4.error, OSError, ValueError) as exc:
                if self._stop.is_set():
                    return
                logger.info("mail connection to {} lost ({})", self.host, type(exc).__name__)
            finally:
                self.live, self._imap = False, None
            self._stop.wait(pause)
            pause = min(pause * 2, LAST_RETRY_S)

    def _idle(self, imap: imaplib.IMAP4) -> None:
        """Return when the server says anything at all, or after ``IDLE_S``. One line is
        enough: more may sit in the reader's buffer, where ``select`` does not see it."""
        tag = imap._new_tag()  # type: ignore[attr-defined]
        imap.send(tag + b" IDLE\r\n")
        if not imap.readline().startswith(b"+"):
            raise OSError("IDLE refused")
        pending = getattr(imap.sock, "pending", lambda: 0)
        if pending() or select.select([imap.sock], [], [], IDLE_S)[0]:
            line = imap.readline()
            if not line or line.upper().startswith(b"* BYE"):
                raise OSError("connection closed")
        imap.send(b"DONE\r\n")
        while not (line := imap.readline()).startswith(tag):
            if not line:
                raise OSError("connection closed")


__all__ = ["InboxBell"]

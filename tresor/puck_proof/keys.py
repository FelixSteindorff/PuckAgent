"""The means a person set up (a PIN, passkeys, paired apps), and the check of one proof."""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable
from typing import Any

from puck_proof import people
from puck_proof.people import NotThem


class NotProven(Exception):
    """``code`` is ``not_confirmed``, ``wrong_pin`` or ``pin_locked``."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Keys:
    """``state`` holds ``pin``, ``passkeys`` and ``devices`` and belongs to the caller, who also
    keeps it (``save``). ``lock`` guards both, and is not held while a PIN is worked out."""

    def __init__(
        self,
        state: dict[str, Any],
        save: Callable[[], None],
        lock: threading.RLock,
        note: Callable[..., None],
        now: Callable[[], float] = time.time,
    ):
        self.state, self._save, self._lock, self._note, self._now = state, save, lock, note, now

    def tries_left(self) -> int:
        """How often a PIN may still be wrong; 0 when none is set or it is locked."""
        pin = self.state["pin"]
        return max(0, people.PIN_TRIES - int(pin["failed"])) if pin else 0

    def prove(self, proof: Any, data: bytes) -> str:
        """Who it was, by name; :class:`NotProven` when it was nobody we know."""
        if not isinstance(proof, dict):
            raise NotProven("not_confirmed")
        kind = proof.get("kind")
        try:
            if kind == "device":
                device = self.known("devices", "id", proof.get("id"))
                people.check_device(device, str(proof.get("signature") or "")[:1000], data)
                return self._was(device)
            if kind == "passkey":
                saved = self.known("passkeys", "credential", proof.get("credential"))
                people.check_passkey(saved, proof, hashlib.sha256(data).digest())
                return self._was(saved)
            if kind == "pin" and self.state["pin"]:
                self._check_pin(str(proof.get("pin") or ""))
                return "PIN"
        except NotThem:
            self._note("refused", why="not_confirmed")
        raise NotProven("not_confirmed")

    def _check_pin(self, pin: str) -> None:
        with self._lock:
            saved = self.state["pin"]
            failed = int(saved["failed"])
            if failed >= people.PIN_TRIES:
                raise NotProven("pin_locked")
            # counted before it is looked at, so that no way out in between is a free try
            self.failed(failed + 1)
        if not people.pin_fits(saved, pin):
            self._note("refused", why="wrong_pin")
            raise NotProven("pin_locked" if failed + 1 >= people.PIN_TRIES else "wrong_pin")
        self.failed(0)

    def failed(self, count: int) -> None:
        with self._lock:
            if self.state["pin"] and self.state["pin"]["failed"] != count:
                self.state["pin"]["failed"] = count
                self._save()

    def _was(self, one: dict[str, Any]) -> str:
        with self._lock:
            one["used"] = int(self._now())
            self._save()
        self.failed(0)
        return str(one["name"])

    def known(self, kind: str, field: str, wanted: Any) -> dict[str, Any]:
        for one in self.state[kind]:
            if one[field] == wanted:
                found: dict[str, Any] = one
                return found
        raise NotThem

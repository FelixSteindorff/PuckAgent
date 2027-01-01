"""Which chats are locked on the person's phones.

A lock is set and taken off on a phone. Each one tells this server the ids of the chats it has
locked, whenever that changes and whenever it is opened (``locks`` of the plan's changes,
:mod:`nanomuse.server.shared_plan`). A chat is locked while one phone that is signed in says so.
A phone that is signed in and never said anything may have locked any: until it speaks, all chats
that are on phones count as locked. One that was signed out no longer counts.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from nanomuse.logger import logger

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

FILE = "chat_locks.json"
#: seconds the list of sign-ins is good for, and how long it is waited for
FRESH_S, WAIT_S = 60.0, 4.0
#: of a key, as the list of sign-ins names it
KEY_CHARS = 10


@dataclass
class Locked:
    """The threads to leave out, and the phones that have not said which they are."""

    threads: set[str] = field(default_factory=set)
    silent: list[str] = field(default_factory=list)


class ChatLocks:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        self.path = svc.settings.data_dir / FILE
        self._asked = 0.0
        self.data: dict[str, Any] = {}
        try:
            saved = json.loads(self.path.read_text("utf-8"))
            self.data = saved if isinstance(saved, dict) else {}
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            # as if nobody had said anything: the phones do again when they are opened
            logger.warning("could not read {}: {}", self.path, exc)

    def _part(self, name: str) -> dict[str, Any]:
        """``said``: phone -> {key, chats}; ``phones``: id -> name; ``gone``: id -> when
        it was found signed out."""
        account = self.svc.sync.account_id
        if self.data.get("account", account) != account:
            self.data = {}
        self.data["account"] = account
        part: dict[str, Any] = self.data.setdefault(name, {})
        return part

    def _save(self) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.data, ensure_ascii=False), "utf-8")
        temporary.replace(self.path)

    def told(self, body: dict[str, Any]) -> str:
        """A phone says which chats it has locked: all of them, every time."""
        phone, key = (str(body.get(k) or "").strip() for k in ("phone", "sign_in"))
        chats = body.get("chats")
        if not phone or len(key) != KEY_CHARS or not isinstance(chats, list):
            raise ValueError("locks needs phone, sign_in and chats")
        said = {"key": key, "chats": sorted({str(c)[:80] for c in chats if c})}
        self._part("gone").pop(phone, None)
        if self._part("said").get(phone) != said:
            self._part("said")[phone] = said
            self._save()
            self._asked = 0.0
        return phone

    async def _drop_signed_out(self) -> None:
        """A phone that was signed out can take no lock off any more."""
        said = self._part("said")
        if not said or time.monotonic() - self._asked < FRESH_S and self._asked:
            return
        try:
            async with asyncio.timeout(WAIT_S):
                rows = await self.svc.hub.sessions()
        except Exception as exc:  # noqa: BLE001 - then what they said stands
            logger.debug("no list of sign-ins: {}", exc)
            return
        self._asked = time.monotonic()
        live = {str(row.get("prefix") or "")[:KEY_CHARS] for row in rows}
        if self.svc.hub.key_prefix(KEY_CHARS) not in live:
            return  # this server is signed in itself: a list without it says nothing
        if out := [phone for phone, one in said.items() if one["key"] not in live]:
            for phone in out:
                del said[phone]
                self._part("gone")[phone] = time.time()
            self._save()

    def _phones(self) -> dict[str, str]:
        hub = self.svc.hub
        if hub.client is not None and hub.client.connected.is_set():
            phones = {
                str(d["id"]): str(d.get("name") or "")
                for d in hub.others()
                if d.get("kind") == "phone" and d.get("id")
            }
            gone = self._part("gone")
            # signed in again since: what it has locked is not known until it says so
            back = [
                d["id"]
                for d in hub.others()
                if d.get("id") in gone
                and (d.get("online") or float(d.get("last_seen") or 0) > gone[d["id"]])
            ]
            for phone in back:
                del gone[phone]
            if back or self._part("phones") != phones:
                self.data["phones"] = phones
                self._save()
        return dict(self._part("phones"))

    async def look(self) -> Locked:
        await self._drop_signed_out()
        said, gone = self._part("said"), self._part("gone")
        silent = [
            name or phone
            for phone, name in self._phones().items()
            if phone not in said and phone not in gone
        ]
        cids = {cid for one in said.values() for cid in one["chats"]}
        threads = {
            tid
            for tid in self.svc.threads
            if (cid := self.svc.sync.cid_of(tid)) and (silent or cid in cids)
        }
        return Locked(threads, silent)


__all__ = ["ChatLocks", "Locked"]

"""The rules between Puck and the password manager.

Locked is the normal state. A person's approval (desk.py) opens it for one task on one site; it
locks again after half an hour without use, at the latest after a set time, and whenever this
program starts.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from puck_tresor.provider import Code, Entry, Provider, ProviderError
from puck_tresor.sites import (
    BadAddress,
    Site,
    allowed,
    parse,
    registrable_domain,
    same_site,
)


class Refused(Exception):
    """``code`` is all that goes out."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Limits:
    idle_minutes: int = 30
    max_minutes: int = 120
    # passwords and codes asked for in one approval, the refused ones too
    max_uses: int = 30
    sync_seconds: int = 60


@dataclass
class Grant:
    id: str = field(repr=False)
    task: str
    site: str
    until: float
    collection: str
    used: float
    synced: float
    uses: int = 0


def uptime() -> float:
    """Seconds that also pass while the machine sleeps and do not follow the wall clock."""
    clock = getattr(time, "CLOCK_BOOTTIME", None)
    return time.clock_gettime(clock) if clock is not None else time.monotonic()


class Guard:
    def __init__(
        self,
        provider: Provider,
        limits: Limits | None = None,
        clock: Callable[[], float] = uptime,
        note: Callable[..., None] = lambda what, **more: None,
    ):
        self.provider = provider
        self.limits = limits or Limits()
        self.clock = clock
        # one line for the history: what happened, with which entry, on which site
        self.note = note
        self._grant: Grant | None = None
        # one call at a time; lock() does not wait for it
        self._busy = threading.RLock()
        self._state = threading.Lock()
        self._locks = 0
        provider.lock()

    # ------------------------------------------------------------------ open and locked
    def lock(self, why: str = "person") -> int:
        """Now, whatever else is running. Gives the number of this lock."""
        with self._state:
            self._locks += 1
            number = self._locks
            grant, self._grant = self._grant, None
        self.provider.lock()
        if grant is not None:
            self.note("locked", why=why, site=grant.site)
        return number

    def tick(self) -> None:
        """Locks when the time is up; called every few seconds."""
        grant = self._grant
        if grant is not None and self._over(grant):
            self.lock("time" if self.clock() >= grant.until else "idle")

    def _over(self, grant: Grant) -> bool:
        now = self.clock()
        return now >= grant.until or now >= grant.used + self.limits.idle_minutes * 60

    def status(self) -> dict[str, object]:
        self.tick()
        grant = self._grant
        if grant is None:
            return {"open": False}
        until = min(grant.until, grant.used + self.limits.idle_minutes * 60)
        return {
            "open": True,
            "task": grant.task,
            "site": grant.site,
            "locks_in": max(0, int(until - self.clock())),
        }

    def open(self, task: str, site: str, minutes: int, password: str, collection: str) -> str:
        """The grant for this task on this site. An earlier one ends with it."""
        if not task or not site or not 1 <= minutes <= self.limits.max_minutes:
            raise Refused("bad_request")
        with self._busy:
            number = self.lock("next")
            try:
                self.provider.unlock(password)
                self.provider.sync()
                collection = self.provider.collection(collection)
            except ProviderError:
                self.provider.lock()
                raise Refused("unavailable") from None
            now = self.clock()
            grant = Grant(
                id=secrets.token_urlsafe(32),
                task=task,
                site=site,
                until=now + minutes * 60,
                collection=collection,
                used=now,
                synced=now,
            )
            with self._state:
                if self._locks == number:
                    self._grant = grant
                    return grant.id
            # somebody locked it meanwhile
            self.provider.lock()
            raise Refused("locked")

    def running(self, task: str, site: str) -> str | None:
        """The grant this task already has for this site."""
        self.tick()
        grant = self._grant
        if grant is not None and grant.task == task and same_site(grant.site, site):
            return grant.id
        return None

    # ------------------------------------------------------------------ single entries
    @staticmethod
    def _page(url: str) -> Site:
        try:
            return parse(url)
        except BadAddress:
            raise Refused("bad_address") from None

    def _current(self, grant_id: str) -> Grant:
        self.tick()
        grant = self._grant
        if grant is None or not hmac.compare_digest(grant.id.encode(), grant_id.encode()):
            raise Refused("locked")
        return grant

    def _fresh(self, grant: Grant) -> None:
        """An entry taken out of the collection a minute ago is no longer handed out."""
        if self.clock() >= grant.synced + self.limits.sync_seconds:
            self.provider.sync()
            grant.synced = self.clock()

    @staticmethod
    def _fits(grant: Grant, entry: Entry, page: Site) -> bool:
        return entry.usable and grant.collection in entry.collections and allowed(entry.uris, page)

    def logins(self, grant_id: str, url: str) -> list[dict[str, object]]:
        """Which entries there are for this page: names and user names, nothing secret."""
        with self._busy:
            grant = self._current(grant_id)
            page = self._on_site(grant, url)
            try:
                self._fresh(grant)
                entries = self.provider.entries()
            except ProviderError:
                raise Refused("unavailable") from None
            return [
                {"id": e.id, "name": e.name, "username": e.username, "has_code": e.has_code}
                for e in entries
                if self._fits(grant, e, page)
            ]

    def domain(self, url: str) -> str:
        """The domain whose hosts belong to this page; empty when its host stands alone."""
        return registrable_domain(self._page(url).host) or ""

    def _on_site(self, grant: Grant, url: str) -> Site:
        page = self._page(url)
        if not same_site(grant.site, page.host):
            raise Refused("wrong_site")
        return page

    def _release(self, grant_id: str, entry_id: str, url: str) -> tuple[Grant, Entry]:
        grant = self._current(grant_id)
        grant.uses += 1
        if grant.uses > self.limits.max_uses:
            self.lock("limit")
            raise Refused("limit")
        try:
            page = self._on_site(grant, url)
        except Refused as exc:
            self.note("refused", why=exc.code, site=grant.site)
            raise
        try:
            self._fresh(grant)
            entry = self.provider.entry(entry_id)
        except ProviderError:
            raise Refused("unavailable") from None
        if entry is None or not entry.usable or grant.collection not in entry.collections:
            self.note("refused", why="not_found", site=grant.site)
            raise Refused("not_found")
        if not self._fits(grant, entry, page):
            self.note("refused", why="wrong_site", site=page.host, entry=entry.name)
            raise Refused("wrong_site")
        return grant, entry

    def _hand_out(self, what: str, grant: Grant, entry: Entry, url: str) -> None:
        """Last look before something leaves: locked or run out while the answer was fetched?"""
        if self._grant is not grant or self._over(grant):
            self.tick()
            raise Refused("locked")
        grant.used = self.clock()
        self.note(what, site=self._page(url).host, entry=entry.name)

    def login(self, grant_id: str, entry_id: str, url: str) -> dict[str, str]:
        with self._busy:
            grant, entry = self._release(grant_id, entry_id, url)
            if not entry.password:
                raise Refused("not_found")
            self._hand_out("login", grant, entry, url)
            return {"username": entry.username, "password": entry.password}

    def code(self, grant_id: str, entry_id: str, url: str) -> dict[str, object]:
        with self._busy:
            grant, entry = self._release(grant_id, entry_id, url)
            if not entry.has_code:
                raise Refused("not_found")
            try:
                code: Code = self.provider.code(entry_id)
            except ProviderError:
                raise Refused("unavailable") from None
            self._hand_out("code", grant, entry, url)
            return {"code": code.value, "seconds": code.seconds}

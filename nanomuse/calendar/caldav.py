"""Calendar accounts (CalDAV): iCloud, Nextcloud, Fastmail, GMX and others, read and written.

An account is one feed to :class:`nanomuse.calendar.CalendarFeeds`: its calendars arrive as one
iCalendar text. New events, changes and deletions go straight to the server; what stood there
before is kept, so the last changes can be taken back.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

import httpx

from nanomuse.calendar.ics import _escape, _fold, make_ics, unescape, unfold
from nanomuse.private import keep_private

DAV = {
    "d": "DAV:",
    "c": "urn:ietf:params:xml:ns:caldav",
    "s": "http://calendarserver.org/ns/",
}
XMLNS = (
    'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav" xmlns:s="http://calendarserver.org/ns/"'
)
MAX_BYTES = 16 * 1024 * 1024
KEEP_CHANGES = 50
BACK, AHEAD = timedelta(days=120), timedelta(days=400)


class CalDavError(ValueError):
    """What went wrong, in words the person can act on."""


def short_id(uid: str) -> str:
    """The event's name in the chat: iCalendar ids are too long to copy without mistakes."""
    return hashlib.sha256(uid.encode()).hexdigest()[:8]


@dataclass
class Collection:
    name: str
    url: str
    writable: bool


@dataclass
class Item:
    url: str
    etag: str
    text: str

    @property
    def uid(self) -> str:
        return _property(self.text, "UID")

    @property
    def title(self) -> str:
        return _property(self.text, "SUMMARY") or "?"

    @property
    def repeats(self) -> bool:
        return any(re.match(r"RRULE[;:]", line, re.I) for line in _event_lines(self.text))


def _event_span(lines: list[str]) -> tuple[int, int]:
    """The master VEVENT: the one without a RECURRENCE-ID, else the first."""
    spans: list[tuple[int, int]] = []
    begin = -1
    for i, line in enumerate(lines):
        if line.upper() == "BEGIN:VEVENT":
            begin = i
        elif line.upper() == "END:VEVENT" and begin >= 0:
            spans.append((begin, i))
            begin = -1
    if not spans:
        raise CalDavError("this entry is not an event")
    for a, b in spans:
        if not any(line.upper().startswith("RECURRENCE-ID") for line in lines[a:b]):
            return a, b
    return spans[0]


def _event_lines(text: str) -> list[str]:
    """The event's own lines, without those of an alarm inside it."""
    lines = unfold(text)
    a, b = _event_span(lines)
    out, depth = [], 0
    for line in lines[a + 1 : b]:
        head = line.upper()
        if head.startswith("BEGIN:"):
            depth += 1
        elif head.startswith("END:"):
            depth -= 1
        elif not depth:
            out.append(line)
    return out


def _property(text: str, name: str) -> str:
    for line in _event_lines(text):
        m = re.match(rf"{name}(?:;[^:]*)?:(.*)", line, re.I)
        if m:
            return unescape(m.group(1)).strip()
    return ""


def edit_ics(text: str, new: dict[str, str | None], times: list[str] | None = None) -> str:
    """``text`` with these properties of its event replaced (None removes one) and everything
    else, alarms, guests and all, as it was. ``times`` replaces start and end."""
    lines = unfold(text)
    a, b = _event_span(lines)
    drop = {k.upper() for k in new} | {"DTSTAMP", "LAST-MODIFIED", "SEQUENCE"}
    if times is not None:
        drop |= {"DTSTART", "DTEND", "DURATION"}
    sequence = _property(text, "SEQUENCE")
    kept, depth = [], 0
    for line in lines[a + 1 : b]:
        head = line.upper()
        if head.startswith("BEGIN:"):
            depth += 1
        name = re.split(r"[;:]", head, maxsplit=1)[0]
        if depth or name not in drop:
            kept.append(line)
        if head.startswith("END:"):
            depth -= 1
    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    fresh = [f"DTSTAMP:{stamp}", f"LAST-MODIFIED:{stamp}"]
    fresh.append(f"SEQUENCE:{int(sequence) + 1 if sequence.isdigit() else 1}")
    fresh += times or []
    fresh += [f"{k.upper()}:{_escape(v)}" for k, v in new.items() if v]
    lines[a + 1 : b] = fresh + kept
    return "\r\n".join(_fold(line) for line in lines if line) + "\r\n"


def _same_house(a: str, b: str) -> bool:
    """May the password go to ``b``? The same host, or a sibling (caldav.icloud.com and
    p42-caldav.icloud.com), never over a weaker connection."""
    x, y = urlsplit(a), urlsplit(b)
    if x.scheme != y.scheme:
        return False
    # iCloud names the usual port in its answers (p42-caldav.icloud.com:443)
    usual = {"https": 443, "http": 80}.get(x.scheme)
    if (x.port or usual) != (y.port or usual):
        return False
    if x.hostname == y.hostname:
        return True
    one, two = (x.hostname or "").split("."), (y.hostname or "").split(".")
    return len(one) > 2 and len(two) > 2 and one[1:] == two[1:]


@dataclass
class CalDavAccount:
    name: str
    url: str
    user: str
    password: str
    changes_file: Path | None = None
    transport: httpx.AsyncBaseTransport | None = None
    own_changes: dict[str, float] = field(default_factory=dict)  # uid → when changed from here
    _collections: list[Collection] = field(default_factory=list)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    # ------------------------------------------------------------------ requests
    async def _call(self, method: str, url: str, body: str = "", **headers: str) -> httpx.Response:
        if not url.startswith(("https://", "http://")):
            raise CalDavError("the server's address must start with https://")
        if not _same_house(self.url, url):
            raise CalDavError("the server points to another host; its address is probably wrong")
        kind = {"Content-Type": "application/xml; charset=utf-8", "User-Agent": "Puck calendar"}
        try:
            async with httpx.AsyncClient(
                timeout=40, auth=(self.user, self.password), transport=self.transport
            ) as client:
                for _ in range(5):
                    answer = await client.request(
                        method, url, content=body.encode() or None, headers=kind | headers
                    )
                    if answer.status_code not in (301, 302, 307, 308):
                        break
                    url = urljoin(url, answer.headers.get("location", ""))
                    if not _same_house(self.url, url):
                        raise CalDavError("the server sends us to another host")
        except httpx.HTTPError as exc:
            raise CalDavError(f"the server did not answer ({type(exc).__name__})") from None
        if answer.status_code in (401, 403) and method in ("PROPFIND", "REPORT"):
            raise CalDavError(
                "the sign-in was refused. iCloud and others need an app-specific password."
            )
        if len(answer.content) > MAX_BYTES:
            raise CalDavError("the calendar is larger than 16 MB")
        return answer

    async def _find(self, url: str, prop: str, depth: str = "0") -> tuple[str, ET.Element]:
        body = f"<d:propfind {XMLNS}><d:prop>{prop}</d:prop></d:propfind>"
        answer = await self._call("PROPFIND", url, body, Depth=depth)
        if answer.status_code != 207:
            raise CalDavError(f"no calendars at this address (HTTP {answer.status_code})")
        return str(answer.url), _xml(answer.text)

    async def collections(self) -> list[Collection]:
        if self._collections:
            return self._collections
        try:
            base, tree = await self._find(self.url, "<d:current-user-principal/>")
        except CalDavError as exc:
            if "HTTP" not in str(exc):
                raise
            root = urljoin(self.url, "/.well-known/caldav")
            base, tree = await self._find(root, "<d:current-user-principal/>")
        who = tree.findtext(".//d:current-user-principal/d:href", "", DAV)
        home = ""
        if who:
            base, tree = await self._find(urljoin(base, who), "<c:calendar-home-set/>")
            home = tree.findtext(".//c:calendar-home-set/d:href", "", DAV)
        home = urljoin(base, home) if home else self.url
        base, tree = await self._find(
            home,
            "<d:displayname/><d:resourcetype/><d:current-user-privilege-set/>"
            "<c:supported-calendar-component-set/>",
            "1",
        )
        found = []
        for row in tree.findall("d:response", DAV):
            if row.find(".//d:resourcetype/c:calendar", DAV) is None:
                continue
            kinds = {
                c.get("name")
                for c in row.findall(".//c:supported-calendar-component-set/c:comp", DAV)
            }
            if kinds and "VEVENT" not in kinds:
                continue  # a list of tasks
            href = row.findtext("d:href", "", DAV)
            rights = row.find(".//d:current-user-privilege-set", DAV)
            writable = rights is None or any(
                rights.find(f".//d:privilege/d:{r}", DAV) is not None
                for r in ("write", "write-content", "all")
            )
            name = (row.findtext(".//d:displayname", "", DAV) or "").strip()
            found.append(
                Collection(name or href.rstrip("/").split("/")[-1], urljoin(base, href), writable)
            )
        if not found:
            raise CalDavError("the account has no calendar")
        self._collections = found
        return found

    # ------------------------------------------------------------------ reading
    async def items(self) -> list[Item]:
        now = datetime.now(UTC)
        window = f'<c:time-range start="{now - BACK:%Y%m%dT%H%M%SZ}" end="{now + AHEAD:%Y%m%dT%H%M%SZ}"/>'
        query = (
            f"<c:calendar-query {XMLNS}><d:prop><d:getetag/><c:calendar-data/></d:prop><c:filter>"
            f'<c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">{window}</c:comp-filter>'
            "</c:comp-filter></c:filter></c:calendar-query>"
        )
        out: list[Item] = []
        for collection in await self.collections():
            answer = await self._call("REPORT", collection.url, query, Depth="1")
            if answer.status_code != 207:
                raise CalDavError(f"{collection.name}: HTTP {answer.status_code}")
            for row in _xml(answer.text).findall("d:response", DAV):
                text = row.findtext(".//c:calendar-data", "", DAV)
                if "BEGIN:VEVENT" in text:
                    href = urljoin(collection.url, row.findtext("d:href", "", DAV))
                    out.append(Item(href, row.findtext(".//d:getetag", "", DAV), text))
        return out

    async def stamp(self) -> str:
        """A value that differs once anything in the account changed; one short request per
        calendar, so it can be asked twice a minute."""
        marks = []
        for collection in await self.collections():
            _, tree = await self._find(collection.url, "<s:getctag/><d:sync-token/>")
            mark = tree.findtext(".//s:getctag", "", DAV) or tree.findtext(
                ".//d:sync-token", "", DAV
            )
            if not mark:  # an old server: the versions of all its events
                _, tree = await self._find(collection.url, "<d:getetag/>", "1")
                rows = tree.findall("d:response", DAV)
                mark = " ".join(sorted(r.findtext(".//d:getetag", "", DAV) or "" for r in rows))
            marks.append(f"{collection.url} {mark}")
        return hashlib.sha256("\n".join(marks).encode()).hexdigest()

    async def read(self) -> str:
        texts = [item.text.strip() for item in await self.items()]
        return "\r\n".join(texts) or "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"

    async def item(self, wanted: str) -> Item:
        for item in await self.items():
            if short_id(item.uid) == wanted.strip().lower():
                return item
        raise CalDavError(f"there is no event {wanted}; read the calendar again")

    # ------------------------------------------------------------------ writing
    async def add(
        self, calendar: str, title: str, start: datetime, end: datetime, **more: Any
    ) -> str:
        """A new event; the answer is the calendar's name."""
        writable = [c for c in await self.collections() if c.writable]
        if not writable:
            raise CalDavError("no calendar of this account can be written")
        usual = ("home", "personal", "privat", "persönlich", "kalender", "calendar")
        if calendar:
            target = next((c for c in writable if c.name.lower() == calendar.lower()), None)
            if target is None:
                names = ", ".join(c.name for c in writable)
                raise CalDavError(f"there is no calendar “{calendar}”; there are: {names}")
        else:
            target = next((c for c in writable if c.name.lower() in usual), writable[0])
        uid = str(uuid.uuid4())
        text = make_ics(title, start, end, uid=uid, **more)
        url = target.url.rstrip("/") + f"/{uid}.ics"
        async with self._lock:
            await self._put(url, text, **{"If-None-Match": "*"})
            self._remember(f"added “{title}”", url, None)
            self.own_changes[uid] = time.time()
        return target.name

    async def change(
        self, wanted: str, new: dict[str, str | None], times: list[str] | None
    ) -> Item:
        item = await self.item(wanted)
        if times is not None and item.repeats:
            raise CalDavError("this event repeats; its time cannot be changed here")
        async with self._lock:
            await self._put(item.url, edit_ics(item.text, new, times), **_match(item))
            self._remember(f"changed “{item.title}”", item.url, item.text)
            self.own_changes[item.uid] = time.time()
        return item

    async def delete(self, wanted: str) -> Item:
        item = await self.item(wanted)
        async with self._lock:
            answer = await self._call("DELETE", item.url, **_match(item))
            _check(answer)
            self._remember(f"deleted “{item.title}”", item.url, item.text)
            self.own_changes[item.uid] = time.time()
        return item

    @property
    def last_change(self) -> float:
        changes = self._changes()
        return float(changes[-1].get("at") or 0) if changes else 0.0

    async def undo(self) -> str:
        """Take back the last change made here; the answer says what it was."""
        async with self._lock:
            changes = self._changes()
            if not changes:
                raise CalDavError("there is no change to take back")
            last = changes[-1]
            if last["before"] is None:
                answer = await self._call("DELETE", last["url"])
                if answer.status_code != 404:
                    _check(answer)
            else:
                await self._put(last["url"], last["before"])
            self._store(changes[:-1])
            uid = (
                _property(last["before"], "UID")
                if last["before"]
                else str(last["url"]).rsplit("/", 1)[-1].removesuffix(".ics")
            )
            self.own_changes[uid] = time.time()
            return str(last["what"])

    async def _put(self, url: str, text: str, **headers: str) -> None:
        kind = {"Content-Type": "text/calendar; charset=utf-8"}
        # reading it out of XML turned the line ends into bare newlines; the format wants both
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        _check(await self._call("PUT", url, text, **kind | headers))

    # ------------------------------------------------------------------ what stood there before
    def _changes(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.changes_file.read_text("utf-8")) if self.changes_file else []
        except (OSError, ValueError):
            return []
        return data if isinstance(data, list) else []

    def _store(self, changes: list[dict[str, Any]]) -> None:
        if self.changes_file is not None:
            self.changes_file.parent.mkdir(parents=True, exist_ok=True)
            self.changes_file.touch(mode=0o600, exist_ok=True)
            self.changes_file.write_text(json.dumps(changes, ensure_ascii=False), "utf-8")
            keep_private(self.changes_file)

    def _remember(self, what: str, url: str, before: str | None) -> None:
        self._store(
            [*self._changes(), {"at": time.time(), "what": what, "url": url, "before": before}][
                -KEEP_CHANGES:
            ]
        )


def _match(item: Item) -> dict[str, str]:
    return {"If-Match": item.etag} if item.etag else {}


def _check(answer: httpx.Response) -> None:
    if answer.status_code == 412:
        raise CalDavError("the event was just changed elsewhere; read it again and retry")
    if answer.status_code == 404:
        raise CalDavError("the event is no longer there")
    if answer.status_code not in (200, 201, 204):
        raise CalDavError(f"the server refused this (HTTP {answer.status_code})")


def _xml(text: str) -> ET.Element:
    if "<!DOCTYPE" in text[:2000].upper():
        raise CalDavError("the server's answer is not a calendar")
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        raise CalDavError("the server's answer is not a calendar") from None


__all__ = ["CalDavAccount", "CalDavError", "edit_ics", "short_id"]

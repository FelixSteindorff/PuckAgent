"""What the iPhone told Puck by itself: what a shortcut says, the places it comes to and leaves,
and a few words about sleep and workouts, kept in one small list.

The phone seals each of these for this server alone (``Seal``, docs/hub.md, "Events of the
iPhone"), so the relay between them passes on what it cannot read. Everything here is private and
may hold somebody else's words: it is a hint to look at, never a yes to anything.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_der_private_key,
)
from puck_proof.box import BoxError, Envelope, b64, reply

from nanomuse.private import keep_private

LABEL = b"puck-phone-1"
#: days; 0 keeps nothing once it was handed over, -1 keeps all
KEEP = (0, 7, 30, 365, -1)
KEEP_DEFAULT = 30
DAY_S = 86_400
#: the phone holds back what it cannot send for seven days; anything older is not taken
OLDEST_S = 8 * DAY_S
#: what comes later than this starts nothing that only made sense at the time
LATE_S = 30 * 60
MAX_TEXT = 6_000
#: where an event can come from: ids of nanomuse/sources.py, and the area of ``phone_data``
SOURCES = {
    "phone.shortcuts": "shortcuts",
    "phone.location": "location",
    "phone.health": "health",
}
#: what the person has the phone say is taken on request too; the rest comes by itself or not at all
TOLD = "phone.shortcuts"
PLACES = "phone.location"
MOVEMENT = "phone.movement"
HEALTH = "phone.health"
#: of the moves in such a stretch of time the last one stays
MOVES_S = 15 * 60
_MOTIONS = {
    "walking": "on foot",
    "running": "running",
    "cycling": "by bicycle",
    "driving": "in a vehicle",
    "still": "standing still",
}
_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


@dataclass(frozen=True)
class PhoneEvent:
    id: str
    source: str
    at: float
    text: str
    device: str = ""
    got: float = 0.0
    #: note | arrive | leave | move | night | workout
    kind: str = "note"
    place: str = ""

    @property
    def late(self) -> bool:
        return self.got - self.at > LATE_S

    @property
    def title(self) -> str:
        return (self.place or " ".join(self.text.split()))[:120]

    def when(self) -> str:
        return datetime.fromtimestamp(self.at).astimezone().strftime("%a %Y-%m-%d %H:%M")

    def render(self) -> str:
        return f"{self.when()}: {self.text}"


def _place_text(raw: dict[str, Any], motion: bool) -> tuple[str, str, str]:
    """(kind, name of the place, what happened), or an empty kind."""
    kind, place = raw.get("kind"), " ".join(str(raw.get("place") or "").split())[:80]
    how = _MOTIONS.get(str(raw.get("motion"))) if motion else None
    tail = f", {how}" if how else ""
    if kind in ("arrive", "leave") and place:
        return kind, place, f"{'Arrived at' if kind == 'arrive' else 'Left'} “{place}”{tail}"
    lat, lon = raw.get("lat"), raw.get("lon")
    if kind != "move" or any(
        isinstance(n, bool) or not isinstance(n, int | float) or not abs(n) <= 180
        for n in (lat, lon)
    ):
        return "", "", ""
    return kind, "", f"Moved, now near {lat:.3f}, {lon:.3f}{tail}"


def _clock(at: float) -> str:
    return datetime.fromtimestamp(at).astimezone().strftime("%H:%M")


def _health_text(raw: dict[str, Any], now: float) -> str:
    """The night or a workout in a few words, or nothing. Every number has to be a likely one."""

    def number(name: str, least: float, most: float) -> float | None:
        n = raw.get(name)
        good = not isinstance(n, bool) and isinstance(n, int | float) and least <= n <= most
        return float(n) if good else None  # type: ignore[arg-type]

    start, end = (number(n, now - 3 * DAY_S, now + DAY_S) for n in ("start", "end"))
    minutes = number("minutes", 1, 2 * 1440)
    if start is None or end is None or minutes is None:
        return ""
    when = f"from {_clock(start)} to {_clock(end)}"
    if raw.get("kind") == "workout":
        name = " ".join(str(raw.get("name") or "").split())[:60] or "Workout"
        km = number("km", 0.05, 1000)
        far = f", {km:.1f} km" if km is not None else ""
        return f"Workout: {name}, {minutes:.0f} minutes{far}, {when}"
    if raw.get("kind") != "night":
        return ""
    said = [f"Slept {minutes // 60:.0f} h {minutes % 60:.0f} min, {when}"]
    if (pulse := number("resting", 20, 200)) is not None:
        said.append(f"resting heart rate {pulse:.0f}")
    if (steps := number("steps", 0, 200_000)) is not None:
        said.append(f"{steps:.0f} steps the day before")
    return "; ".join(said)


def read_event(raw: Any, device: str, now: float, motion: bool = False) -> PhoneEvent | None:
    """None for what is no event, or one this server does not know. ``motion``: whether it may
    say how the person moves."""
    if not isinstance(raw, dict) or not _ID.fullmatch(str(raw.get("id") or "")):
        return None
    source, at, text = raw.get("source"), raw.get("at"), raw.get("text")
    if source not in SOURCES or isinstance(at, bool) or not isinstance(at, int | float):
        return None
    kind = "note"
    place = ""
    if source == PLACES:
        kind, place, text = _place_text(raw, motion)
    elif source == HEALTH:
        kind, text = str(raw.get("kind")), _health_text(raw, now)
    if not isinstance(text, str) or not text.strip() or not now - OLDEST_S <= at:
        return None
    # a phone whose clock is ahead says nothing of the future
    return PhoneEvent(
        str(raw["id"]),
        str(source),
        min(float(at), now),
        text.strip()[:MAX_TEXT],
        device[:80],
        now,
        kind,
        place,
    )


class PhoneEvents:
    def __init__(self, path: Path, keep: Callable[[], int] = lambda: KEEP_DEFAULT):
        self._keep = keep
        self._conn = sqlite3.connect(path, check_same_thread=False)
        keep_private(path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            PRAGMA secure_delete = ON;
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY, source TEXT NOT NULL, at REAL NOT NULL,
                text TEXT NOT NULL, device TEXT NOT NULL, got REAL NOT NULL,
                open INTEGER NOT NULL DEFAULT 0,
                kind TEXT NOT NULL DEFAULT 'note', place TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS events_at ON events (source, at);
            CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY, got REAL NOT NULL);
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    @property
    def keep_days(self) -> int:
        days = self._keep()
        return days if days in KEEP else KEEP_DEFAULT

    def take(self, event: PhoneEvent) -> bool:
        """Keep it; False when it was here before (the phone did not hear our answer)."""
        with self._conn:
            new = self._conn.execute(
                "INSERT OR IGNORE INTO seen (id, got) VALUES (?,?)", (event.id, event.got)
            )
            if not new.rowcount:
                return False
            if event.kind == "night":
                # the watch hands a night over in parts: the whole one takes the place of the first
                self._conn.execute(
                    "DELETE FROM events WHERE kind='night' AND at>?", (event.at - DAY_S / 2,)
                )
            if event.kind == "move":
                start = event.at // MOVES_S * MOVES_S
                self._conn.execute(
                    "DELETE FROM events WHERE kind='move' AND at>=? AND at<=?", (start, event.at)
                )
            self._conn.execute(
                "INSERT OR REPLACE INTO events (id, source, at, text, device, got, kind, place, open)"
                " VALUES (?,?,?,?,?,?,?,?,1)",
                (
                    *(event.id, event.source, event.at, event.text, event.device, event.got),
                    *(event.kind, event.place),
                ),
            )
        return True

    def waiting(self, limit: int = 8) -> list[PhoneEvent]:
        """What no routine took and the review in the background has not seen, oldest first."""
        rows = self._conn.execute("SELECT * FROM events WHERE open ORDER BY at LIMIT ?", (limit,))
        return [self._event(row) for row in rows]

    def done(self, ids: Iterable[str]) -> None:
        """These were handed over. Where nothing is to be kept, they go now."""
        said = (
            "UPDATE events SET open=0 WHERE id=?"
            if self.keep_days
            else "DELETE FROM events WHERE id=?"
        )
        with self._conn:
            self._conn.executemany(said, [(i,) for i in ids])

    @staticmethod
    def _event(row: sqlite3.Row) -> PhoneEvent:
        return PhoneEvent(**{k: row[k] for k in row.keys() if k != "open"})  # noqa: SIM118

    def list(self, source: str = "", since: float = 0.0, limit: int = 50) -> list[PhoneEvent]:
        """The newest first."""
        rows = self._conn.execute(
            "SELECT * FROM events WHERE (?='' OR source=?) AND at>=? ORDER BY at DESC LIMIT ?",
            (source, source, since, limit),
        )
        return [self._event(row) for row in rows]

    def counts(self) -> dict[str, int]:
        rows = self._conn.execute("SELECT source, COUNT(*) AS n FROM events GROUP BY source")
        return {row["source"]: row["n"] for row in rows}

    def forget(self, source: str) -> int:
        with self._conn:
            return self._conn.execute("DELETE FROM events WHERE source=?", (source,)).rowcount

    def would_go(self) -> dict[str, int]:
        """How many each choice deletes at once, for the question."""
        out = {}
        for days in KEEP:
            if days >= 0:
                before = time.time() - days * DAY_S
                row = self._conn.execute("SELECT COUNT(*) AS n FROM events WHERE at<?", (before,))
                out[str(days)] = int(row.fetchone()["n"])
        return out

    def sweep(self, now_too: bool = False) -> None:
        """What is older than the person wants to keep goes. With nothing to be kept, what still
        waits for the review has a day for it, unless they have just said so."""
        now, days = time.time(), self.keep_days
        if days == 0 and not now_too:
            days = 1
        with self._conn:
            self._conn.execute("DELETE FROM seen WHERE got<?", (now - 2 * OLDEST_S,))
            self._conn.execute("UPDATE events SET open=0 WHERE got<?", (now - DAY_S,))
            if days >= 0:
                self._conn.execute("DELETE FROM events WHERE at<?", (now - days * DAY_S,))


def render(events: Iterable[PhoneEvent]) -> str:
    return "\n\n".join(e.render() for e in events)


class Seal:
    """This server's key for what an iPhone tells it, and nothing else. It is made once; the
    phone remembers it the first time and takes no other one later without asking."""

    def __init__(self, path: Path):
        try:
            key = load_der_private_key(path.read_bytes(), None)
        except FileNotFoundError:
            key = ec.generate_private_key(ec.SECP256R1())
            der = key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())
            new = path.with_suffix(".new")
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(der)
            keep_private(new)
            new.replace(path)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise ValueError("another kind of key")
        self._envelope = Envelope(key, LABEL)

    @property
    def public(self) -> str:
        return b64(self._envelope.public)

    def answer(
        self, message: dict[str, Any], act: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> dict[str, str]:
        """Open what a phone sealed, and seal what ``act`` says to it for that phone."""
        try:
            body, back = self._envelope.open(message)
        except BoxError:
            raise ValueError("this was not sealed for this server") from None
        return reply(back, json.loads(json.dumps(act(body))))


__all__ = [
    "KEEP",
    "KEEP_DEFAULT",
    "MOVEMENT",
    "PLACES",
    "SOURCES",
    "TOLD",
    "PhoneEvent",
    "PhoneEvents",
    "Seal",
    "render",
]

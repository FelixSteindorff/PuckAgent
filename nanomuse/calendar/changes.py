"""What changed in the calendars between two looks: events added, moved, called off, deleted.

A snapshot keeps, per calendar, the few fields a person would notice. Comparing two of them
gives sentences for the agent. Bookkeeping (a new revision number, a time stamp) is no change,
and neither is anything that is over.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from nanomuse.calendar.ics import Event, expand

NOTICED = ("title", "when", "place", "called_off", "notes")
NOTES_CHARS = 300
YEAR = timedelta(days=370)
# An event nobody touched for this long is not new: it only came into the window that is read.
RECENT = timedelta(days=2)

Seen = dict[str, dict[str, Any]]


@dataclass(frozen=True)
class Change:
    title: str
    text: str
    key: str


def _when(ev: Event) -> str:
    if ev.all_day:
        last = ev.end - timedelta(days=1)
        text = f"{ev.start:%a %Y-%m-%d}"
        text += (f" to {last:%a %Y-%m-%d}" if last.date() > ev.start.date() else "") + ", all day"
    elif ev.end.date() == ev.start.date():
        text = f"{ev.start:%a %Y-%m-%d %H:%M}–{ev.end:%H:%M}"
    else:
        text = f"{ev.start:%a %Y-%m-%d %H:%M} to {ev.end:%a %Y-%m-%d %H:%M}"
    if ev.rrule:
        text += f", repeats ({ev.rrule.removeprefix('RRULE:')})"
    if ev.exdates:
        text += ", not on " + ", ".join(f"{d:%Y-%m-%d}" for d in sorted(ev.exdates))
    return text


def snapshot(events: Iterable[Event], now: datetime) -> Seen:
    """The noticeable fields of each event, by uid and, for one day of a series, that day."""
    seen: Seen = {}
    for ev in events:
        last = ev.end
        if ev.rrule or ev.rdates:
            ahead = expand([ev], now, now + YEAR)
            last = ahead[-1].end if ahead else ev.end
        day = ev.recurrence_id.astimezone(UTC).isoformat() if ev.recurrence_id else ""
        seen[f"{ev.uid}|{day}"] = {
            "title": ev.summary,
            "when": _when(ev),
            "place": ev.location.replace("\n", ", "),
            "called_off": ev.cancelled,
            "notes": ev.description[:NOTES_CHARS],
            "from": ev.organizer,
            "last": last.astimezone(UTC).isoformat(),
            "touched": ev.revision_time.astimezone(UTC).isoformat() if ev.revision_time else "",
        }
    return seen


def _line(e: dict[str, Any]) -> str:
    return (
        f"{e['title']}, {e['when']}"
        + (f", at {e['place']}" if e["place"] else "")
        + (f", notes: {e['notes']}" if e["notes"] else "")
    )


def compare(
    calendar: str, old: Seen, new: Seen, now: datetime, own: Iterable[str] = ()
) -> list[Change]:
    """The changes from ``old`` to ``new``, without those of the uids in ``own`` (made by the
    agent itself a moment ago)."""
    if old and not new:
        return []  # a calendar that is empty all of a sudden is a server's trouble
    skip, present = set(own), now.astimezone(UTC).isoformat()
    recent = (now - RECENT).astimezone(UTC).isoformat()
    out: list[Change] = []
    for key in sorted(old.keys() | new.keys()):
        uid, _, day = key.rpartition("|")
        was, now_is = old.get(key), new.get(key)
        if uid in skip or max(e["last"] for e in (was, now_is) if e) < present:
            continue
        if was and now_is:
            if all(was[f] == now_is[f] for f in NOTICED):
                continue
            what = f"Before: {_line(was)}\nNow: {_line(now_is)}"
            if now_is["called_off"] and not was["called_off"]:
                what += "\nIt was called off."
            text = f"Event changed in the calendar “{calendar}”\n{what}"
        elif now_is:
            if now_is["touched"] and now_is["touched"] < recent:
                continue
            kind = "One day of a series changed" if day else "New event"
            text = f"{kind} in the calendar “{calendar}”\n{_line(now_is)}"
            if now_is["called_off"]:
                text += "\nIt is called off."
        elif was and not day:
            text = f"Event deleted from the calendar “{calendar}”\n{_line(was)}"
        else:
            continue  # that day follows its series again, whose own entry says so
        event = now_is or was
        assert event is not None
        text += (
            f"\nInvitation from: {event['from']}"
            if event["from"]
            else "\nNo invitation: the user probably did this, unless others share the calendar."
        )
        mark = hashlib.sha256(f"{calendar}\n{key}\n{now_is}\n{present[:16]}".encode()).hexdigest()
        out.append(Change(event["title"], text, f"change:{mark[:24]}"))
    return out


__all__ = ["Change", "Seen", "compare", "snapshot"]

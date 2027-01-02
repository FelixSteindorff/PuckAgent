"""The ``calendar`` tool: agenda, search, free time, and events drafted as ``.ics`` files."""

from __future__ import annotations

import html
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from nanomuse.calendar import CalendarFeeds, make_ics
from nanomuse.calendar.caldav import CalDavAccount, CalDavError
from nanomuse.permissions import Kind
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools.base import BaseTool, CallAssessment, int_arg
from nanomuse.workspace import open_inside


def _parse_day(value: str | None, today: date) -> date:
    v = (value or "").strip().lower()
    if not v or v == "today":
        return today
    if v == "tomorrow":
        return today + timedelta(days=1)
    if v == "yesterday":
        return today - timedelta(days=1)
    return date.fromisoformat(v[:10])


def _parse_when(value: str, tz: Any) -> tuple[datetime, bool]:
    """'YYYY-MM-DD HH:MM' → aware local datetime; 'YYYY-MM-DD' → midnight, all-day."""
    v = value.strip().replace("T", " ")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return datetime.combine(date.fromisoformat(v), datetime.min.time(), tzinfo=tz), True
    dt = datetime.strptime(v[:16], "%Y-%m-%d %H:%M")
    return dt.replace(tzinfo=tz), False


def _slug(text: str) -> str:
    s = re.sub(r"[^\w\u3400-\u9fff-]+", "-", text.strip().lower()).strip("-")
    return (s or "event")[:60]


class Calendar(BaseTool):
    name: str = "calendar"
    description: str = (
        "The user's calendar. Actions: `agenda`, the events "
        "on a `day` ('today', 'tomorrow' or 'YYYY-MM-DD') and the `days` after it (default 1, "
        "max 31); `search`, events whose title, place or notes contain `query` (past 90 and "
        "next 180 days); `free`, gaps of at least `minutes` in the working hours of `day`; "
        "`draft`, write an event as an .ics file the user can add to their calendar with a "
        "tap (`title`, `start` 'YYYY-MM-DD HH:MM' or 'YYYY-MM-DD' for all-day, `end` likewise "
        "or `duration_minutes`, optional `location`, `notes`). With a calendar account connected "
        "(its events show an id): `add` an event (as `draft`, optional `calendar` name), `change` "
        "or `delete` the event with that `id`, `undo` your last change or the last one to that `id`. Without an account, "
        "`draft` is how you propose an event. Times are the user's local time."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "agenda",
                    "search",
                    "free",
                    "draft",
                    "add",
                    "change",
                    "delete",
                    "undo",
                    "refresh",
                ],
            },
            "day": {"type": "string", "description": "'today', 'tomorrow' or 'YYYY-MM-DD'"},
            "days": {"type": "integer", "minimum": 1, "maximum": 31},
            "query": {"type": "string"},
            "minutes": {"type": "integer", "minimum": 5, "description": "free: shortest gap"},
            "title": {"type": "string"},
            "start": {"type": "string"},
            "end": {"type": "string"},
            "duration_minutes": {"type": "integer", "minimum": 5},
            "location": {"type": "string"},
            "notes": {"type": "string"},
            "id": {"type": "string", "description": "change, delete, undo: the event's id"},
            "calendar": {"type": "string", "description": "add: which calendar of the account"},
        },
        "required": ["action"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    reads_private_data: bool = True
    source: str = "calendar"
    feeds: CalendarFeeds
    workspace: Path

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        action = str(args.get("action") or "?")
        if action == "draft":
            a.risk = RiskLevel.MODERATE
            a.reads_private_data = False
            title = html.unescape(str(args.get("title") or ""))
            a.summary = f"calendar: draft “{title}” {args.get('start', '')}"
        elif action in ("add", "change", "undo"):
            a.risk = RiskLevel.MODERATE  # can be taken back
            title = html.unescape(str(args.get("title") or args.get("id") or ""))
            a.summary = f"calendar: {action} {title} {args.get('start') or ''}".strip()
        elif action == "delete":
            a.risk = RiskLevel.SENSITIVE
            a.kind = Kind.CHANGE  # `undo` brings it back
            a.summary = f"calendar: delete event {args.get('id', '')}"
        elif action == "search":
            a.summary = f"calendar: search “{args.get('query', '')}”"
        elif action == "free":
            a.summary = f"calendar: free time {args.get('day') or 'today'}"
        elif action == "refresh":
            a.reads_private_data = False
            a.summary = "calendar: refresh feeds"
        else:
            span = f" +{args['days']}d" if args.get("days") else ""
            a.summary = f"calendar: agenda {args.get('day') or 'today'}{span}"
        return a

    async def execute(self, action: str = "agenda", **args: Any) -> ToolResult:
        feeds = self.feeds
        if not feeds.configured and action != "draft":
            return ToolResult.fail(
                "no calendar is connected. The user can add one under Connections → Calendar "
                "(a private .ics link from Google, Outlook, iCloud, Fastmail or Nextcloud)."
            )
        today = datetime.now(feeds.tz).date()
        try:
            if action == "refresh":
                status = await feeds.refresh(force=True)
                lines = [
                    f"{f['name']}: {f['events']} events" + (f": {f['error']}" if f["error"] else "")
                    for f in status["feeds"]
                ]
                return ToolResult(output="Refreshed.\n" + "\n".join(lines))
            if action == "draft":
                return self._draft(args)
            if action in ("add", "change", "delete", "undo"):
                return await self._write(action, args)
            await feeds.refresh()  # only if stale
            if action == "search":
                query = str(args.get("query") or "").strip()
                if not query:
                    return ToolResult.fail("search needs a query")
                hits = feeds.search(query, today)[:30]
                head = (
                    f"{len(hits)} event(s) matching “{query}”:"
                    if hits
                    else f"No events match “{query}”."
                )
                return ToolResult(output=head + ("\n" + feeds.render(hits, today) if hits else ""))
            day = _parse_day(args.get("day"), today)
            if action == "free":
                minutes = int_arg(args.get("minutes"), 30, 1, 24 * 60)
                s = feeds.settings
                slots = feeds.free_slots(day, minutes, s.day_start, s.day_end)
                # All-day events do not block hours, but the user may well be away: say so.
                all_day = [o.summary for o in feeds.agenda(day) if o.all_day]
                note = (
                    f"\nAll-day that day: {', '.join(all_day)}; the gaps assume it leaves the hours free; check with the user."
                    if all_day
                    else ""
                )
                if not slots:
                    return ToolResult(
                        output=f"No free gap of {minutes}+ minutes on {day:%a %Y-%m-%d} between {s.day_start} and {s.day_end}."
                        + note
                    )
                lines = [f"  {sl.start:%H:%M}–{sl.end:%H:%M}  ({sl.minutes} min)" for sl in slots]
                return ToolResult(
                    output=f"Free on {day:%a %Y-%m-%d} ({s.day_start}–{s.day_end}), gaps of {minutes}+ min:\n"
                    + "\n".join(lines)
                    + note
                )
            days = int_arg(args.get("days"), 1, 1, 31)
            items = feeds.agenda(day, days)
            note = self._errors_note()
            return ToolResult(output=feeds.render(items, today) + note)
        except ValueError as exc:
            return ToolResult.fail(str(exc))

    def _errors_note(self) -> str:
        broken = [s for s in self.feeds.states.values() if s.error]
        if not broken:
            return ""
        return "\n(feed problems: " + "; ".join(f"{s.name}: {s.error}" for s in broken) + ")"

    def _draft(self, args: dict[str, Any]) -> ToolResult:
        try:
            title, start, end, all_day = self._event(args)
        except ValueError as exc:
            return ToolResult.fail(f"draft: {exc}")
        ics = make_ics(
            title,
            start,
            end,
            all_day=all_day,
            location=html.unescape(str(args.get("location") or "")),
            description=html.unescape(str(args.get("notes") or "")),
        )
        folder = self.workspace / "calendar"
        folder.mkdir(parents=True, exist_ok=True)
        # the name is the day and the title's slug: two proposals that share both must not
        # land on one path, so the file is created exclusively and the next free name is taken
        stem = f"{start:%Y-%m-%d}-{_slug(title)}"
        path = folder / f"{stem}.ics"
        n = 2
        while True:
            try:
                with open_inside(self.workspace, path, "x", encoding="utf-8") as fh:
                    fh.write(ics)
                break
            except FileExistsError:
                path = folder / f"{stem}-{n}.ics"
                n += 1
        rel = path.relative_to(self.workspace).as_posix()
        when = f"{start:%a %Y-%m-%d}" if all_day else f"{start:%a %Y-%m-%d %H:%M}–{end:%H:%M}"
        return ToolResult(
            output=f"Drafted “{title}” ({when}) as {rel}. The user adds it to their calendar by "
            "opening the file; tell them where it is."
        )

    def _event(self, args: dict[str, Any]) -> tuple[str, datetime, datetime, bool]:
        # Some models HTML-escape their arguments ("Alex &amp; Alice"); nothing on a calendar
        # is meant to carry entities, so they are undone here.
        title = html.unescape(str(args.get("title") or "")).strip()
        if not title or not args.get("start"):
            raise ValueError("a title and a start are needed")
        tz = self.feeds.tz
        start, all_day = _parse_when(str(args["start"]), tz)
        if args.get("end"):
            end, _ = _parse_when(str(args["end"]), tz)
            if all_day:
                end = end + timedelta(days=1)  # DTEND is exclusive for all-day events
        elif all_day:
            end = start + timedelta(days=1)
        else:
            end = start + timedelta(
                minutes=int_arg(args.get("duration_minutes"), 60, 1, 14 * 24 * 60)
            )
        if end <= start:
            raise ValueError("the end must be after the start")
        return title, start, end, all_day

    async def _write(self, action: str, args: dict[str, Any]) -> ToolResult:
        """Straight into the calendar account."""
        accounts = self.feeds.accounts()
        if not accounts:
            return ToolResult.fail(
                "no calendar account is connected, only links that can be read; use `draft`, or "
                "the user adds an account under Connections → Calendar"
            )
        if action == "add":
            title, start, end, all_day = self._event(args)
            where, name = accounts[0], str(args.get("calendar") or "").strip()
            for account in accounts if name else []:
                if account.name.lower() == name.lower():
                    where, name = account, ""
                    break
                if any(c.name.lower() == name.lower() for c in await account.collections()):
                    where = account
                    break
            put = await where.add(
                name,
                title,
                start,
                end,
                all_day=all_day,
                location=html.unescape(str(args.get("location") or "")),
                description=html.unescape(str(args.get("notes") or "")),
            )
            when = f"{start:%a %Y-%m-%d}" if all_day else f"{start:%a %Y-%m-%d %H:%M}–{end:%H:%M}"
            done = f"Added “{title}” ({when}) to {put}."
        elif action == "undo":
            latest = max(accounts, key=lambda a: a.last_change)
            wanted = str(args.get("id") or "").strip()
            if wanted:
                latest = next((a for a in accounts if a.changed(wanted)), latest)
            done = f"Taken back: {await latest.undo(wanted)}."
        else:
            wanted = str(args.get("id") or "").strip()
            if not wanted:
                return ToolResult.fail(f"{action} needs the event's id, see `agenda` or `search`")
            account = await self._owner(wanted)
            if action == "delete":
                item = await account.delete(wanted)
                more = " and all its repeats" if item.repeats else ""
                done = f"Deleted “{item.title}”{more}. `undo` brings it back."
            else:
                item = await account.change(wanted, *self._changes(args))
                done = f"Changed “{item.title}”. `undo` takes it back."
        await self.feeds.refresh(force=True)
        return ToolResult(output=done)

    async def _owner(self, wanted: str) -> CalDavAccount:
        problem = ValueError(f"there is no event {wanted}")
        for account in self.feeds.accounts():
            try:
                await account.item(wanted)
            except CalDavError as exc:
                problem = exc
                continue
            return account
        raise problem

    def _changes(self, args: dict[str, Any]) -> tuple[dict[str, str | None], list[str] | None]:
        new: dict[str, str | None] = {
            prop: html.unescape(str(args[key])).strip() or None
            for key, prop in (
                ("title", "SUMMARY"),
                ("location", "LOCATION"),
                ("notes", "DESCRIPTION"),
            )
            if args.get(key) is not None
        }
        if not args.get("start"):
            if args.get("end") or args.get("duration_minutes"):
                raise ValueError("a new time needs `start`, and `end` or `duration_minutes`")
            if not new:
                raise ValueError("nothing to change was named")
            return new, None
        _, start, end, all_day = self._event({**args, "title": "x"})
        if all_day:
            return new, [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}"]
        return new, [
            f"{prop}:{at.astimezone(UTC):%Y%m%dT%H%M%SZ}"
            for prop, at in (("DTSTART", start), ("DTEND", end))
        ]


__all__ = ["Calendar"]

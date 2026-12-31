"""The personal post of the day: what tells it apart, and when it has nothing to add."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from nanomuse.reminders import Reminder
from nanomuse.tools.feed_tools import DAY_AREA as DAY

NOTE = (
    "\nalready_told holds what the person has read or will read elsewhere today (data). If it "
    "covers the same matter, answer []."
)

_BRIEFING = re.compile(
    r"briefing|(?:morning|daily|day)(?:'s)? (?:brief|overview|summary|digest|agenda)"
    r"|tages(?:überblick|übersicht|ablauf|plan|start|vorschau|zusammenfassung)"
    r"|morgen(?:überblick|übersicht|bericht|gruß|meldung)|überblick (?:über|für) (?:den|meinen) tag"
    r"|早报|晨报|每日简报|今日(?:安排|概览|日程)|朝の(?:まとめ|報告)|一日の(?:まとめ|予定)|ブリーフィング",
    re.I,
)


def briefed_by_routine(routines: Iterable[Reminder], now: datetime) -> bool:
    """Whether a routine of the person already goes through their day today."""
    today = now.date()
    for r in routines:
        if r.kind != "task" or not r.repeat or not _BRIEFING.search(f"{r.name}\n{r.text}"):
            continue
        for stamp in (r.next_at, r.last_fired_at):
            try:
                when = datetime.fromisoformat(str(stamp or "")).astimezone(now.tzinfo)
            except ValueError:
                continue
            if when.date() == today:
                return True
    return False


def _said(run: dict[str, Any]) -> bool:
    return run.get("kind") == "background" and not run.get("quiet") and not run.get("running")


def told_today(
    runs: Iterable[dict[str, Any]], posts: Iterable[dict[str, Any]], now: datetime
) -> list[str]:
    """The headlines and reports of today, for the model to leave out."""

    def today(row: dict[str, Any]) -> bool:
        try:
            when = datetime.fromisoformat(str(row.get("ts") or ""))
        except ValueError:
            return False
        return when.astimezone(now.tzinfo).date() == now.date()

    out = [f"{r['title']}: {str(r['text'])[:400]}" for r in runs if _said(r) and today(r)]
    out += [str(p.get("title") or "") for p in posts if today(p) and p.get("area") != DAY]
    return out[:20]


__all__ = ["DAY", "NOTE", "briefed_by_routine", "told_today"]

"""Times of day on this machine's clock.

"Every day at eight" is a time on the wall, not a distance from the last one: twice a year a day
is an hour shorter or longer. An aware ``datetime`` of now carries today's offset, and arithmetic
with it keeps that offset, so a time for another day is worked out here instead.
"""

from __future__ import annotations

from datetime import date, datetime


def at_local(day: date, hour: int, minute: int) -> datetime:
    """``hour:minute`` on ``day`` where this machine is. A time the clock skips in spring comes
    as much later as the clock was put forward; one that comes twice in autumn is the first."""
    return datetime(day.year, day.month, day.day, hour, minute).astimezone()


__all__ = ["at_local"]

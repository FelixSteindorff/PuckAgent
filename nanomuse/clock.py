"""Times of day on this machine's clock.

"Every day at eight" is a time on the wall, not a distance from the last one: twice a year a day
is an hour shorter or longer. An aware ``datetime`` of now carries today's offset, and arithmetic
with it keeps that offset, so a time for another day is worked out here instead.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta


def at_local(day: date, hour: int, minute: int) -> datetime:
    """``hour:minute`` on ``day`` where this machine is. A time the clock skips in spring comes
    as much later as the clock was put forward; one that comes twice in autumn is the first."""
    return local_time(datetime(day.year, day.month, day.day, hour, minute))


def local_time(when: datetime) -> datetime:
    """``when`` on this machine's clock; without an offset it is a time on the wall here, as
    :func:`at_local` says. ``datetime.astimezone`` alone is not enough: Python 3.11 puts a time
    the clock skips as much earlier instead of later."""
    if when.tzinfo is not None:
        return when.astimezone()
    wall = when.replace(tzinfo=UTC)
    try:
        offsets = [(wall + timedelta(days=d)).astimezone().utcoffset() for d in (-1, 1)]
    except OverflowError:  # the first or the last day there is
        return when.astimezone()
    # with the offset of the day before, then with that of the day after
    first, second = ((wall - (o or timedelta())).astimezone() for o in offsets)
    fits = second.replace(tzinfo=None) == when.replace(fold=0) != first.replace(tzinfo=None)
    return second if fits else first


__all__ = ["at_local", "local_time"]

"""A time of day is one on the wall: over the two days a year on which the clocks change, and
when the server moves to another time zone."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path

import pytest

from nanomuse.config import Settings
from nanomuse.goals.store import next_check_in, put_right
from nanomuse.llm import MockLLM
from nanomuse.reminders import ReminderStore
from nanomuse.reminders.store import parse_when
from nanomuse.server.service import MuseService, Profile

Clock = Callable[[str], None]


def berlin(text: str, fold: int = 0) -> datetime:
    return datetime.fromisoformat(text).replace(fold=fold).astimezone()


def utc(when: datetime) -> str:
    return when.astimezone(UTC).isoformat(timespec="seconds")


@pytest.mark.parametrize(
    "before,day",
    [("2026-10-24 08:00:05", "2026-10-25"), ("2026-03-28 08:00:05", "2026-03-29")],
)
def test_eight_stays_eight_and_comes_once(clock: Clock, before: str, day: str) -> None:
    clock("Europe/Berlin")
    first = next_check_in("daily 08:00", berlin(before))
    assert first == berlin(f"{day} 08:00") and f"{first:%H:%M}" == "08:00"
    second = next_check_in("daily 08:00", first)
    assert second is not None and second.date() == first.date() + timedelta(days=1)
    assert f"{second:%H:%M}" == "08:00"


def test_the_hour_that_is_skipped_and_the_one_that_comes_twice(clock: Clock) -> None:
    clock("Europe/Berlin")
    # 29 March: there is no 02:30. It comes once, at 03:30
    spring = next_check_in("daily 02:30", berlin("2026-03-28 12:00"))
    assert spring == berlin("2026-03-29 03:30")
    assert next_check_in("daily 02:30", spring) == berlin("2026-03-30 02:30")
    # 25 October: 02:30 comes twice. The first one counts, also when asked during the second
    autumn = next_check_in("daily 02:30", berlin("2026-10-24 12:00"))
    assert autumn == berlin("2026-10-25 02:30") and autumn.utcoffset() == timedelta(hours=2)
    assert next_check_in("daily 02:30", autumn) == berlin("2026-10-26 02:30")
    again = berlin("2026-10-25 02:10", fold=1)
    assert next_check_in("daily 02:30", again) == berlin("2026-10-26 02:30")


def test_a_date_for_the_hour_that_is_skipped(clock: Clock) -> None:
    clock("Europe/Berlin")
    assert parse_when("2026-03-29 02:30") == berlin("2026-03-29 03:30")
    assert parse_when("2026-10-25 02:30") == berlin("2026-10-25 02:30")


def test_a_reminder_fires_once_a_day_over_the_change(clock: Clock, tmp_path: Path) -> None:
    clock("Europe/Berlin")
    store = ReminderStore(tmp_path / "r.db")
    item = store.create("Tabletten", repeat="daily 08:00")
    store._conn.execute(
        "UPDATE reminders SET next_at=? WHERE id=?", (utc(berlin("2026-10-23 08:00")), item.id)
    )
    now, fired = berlin("2026-10-23 00:00"), []
    while now < berlin("2026-10-28 00:00"):
        for due in store.due(now):
            fired.append(f"{now:%d %H:%M}")
            store.mark_fired(due.id, now, occurrence=due.next_at)
        now = (now.astimezone(UTC) + timedelta(minutes=30)).astimezone()
    assert fired == ["23 08:00", "24 08:00", "25 08:00", "26 08:00", "27 08:00"]


def test_quiet_hours_end_on_the_wall(clock: Clock) -> None:
    clock("Europe/Berlin")
    profile = Profile(quiet_hours="22:00-07:00")
    assert profile.quiet_hours_end(berlin("2026-10-24 23:00")) == berlin("2026-10-25 07:00")
    assert profile.quiet_hours_end(berlin("2026-03-28 23:00")) == berlin("2026-03-29 07:00")


def test_the_time_an_earlier_build_got_wrong(clock: Clock) -> None:
    clock("Europe/Berlin")
    daily = "daily 08:00"

    def fixed(planned: str, last: str, now: str) -> datetime | None:
        ran = utc(berlin(last)) if last else ""
        return put_right(daily, utc(berlin(planned)), ran, berlin(now))

    # the evening before: 07:00 and 09:00 become 08:00
    assert fixed("2026-10-25 07:00", "2026-10-24 08:00", "2026-10-24 20:00") == berlin(
        "2026-10-25 08:00"
    )
    assert fixed("2026-03-29 09:00", "2026-03-28 08:00", "2026-03-28 20:00") == berlin(
        "2026-03-29 08:00"
    )
    # it came at 07:00 already, so 08:00 on the same day is not for today
    assert fixed("2026-10-25 08:00", "2026-10-25 07:00", "2026-10-25 07:30") == berlin(
        "2026-10-26 08:00"
    )
    # today's 08:00 is over and it has not come: an hour late rather than not at all
    assert fixed("2026-03-29 09:00", "2026-03-28 08:00", "2026-03-29 08:30") is None
    # right as it is, and what is due already is not touched
    assert fixed("2026-10-26 08:00", "2026-10-25 08:00", "2026-10-25 20:00") is None
    assert fixed("2026-10-25 07:00", "2026-10-24 08:00", "2026-10-25 07:30") is None
    # moved from 07:00 to 08:00 by the person on an ordinary day: both count
    assert fixed("2026-06-10 08:00", "2026-06-10 07:00", "2026-06-10 07:30") is None
    # the hour that does not exist is not wrong
    night = utc(berlin("2026-03-29 03:30"))
    assert put_right("daily 02:30", night, "", berlin("2026-03-28 12:00")) is None


@pytest.mark.parametrize(
    ("moved", "daily_at"),
    [
        ("2026-06-10 18:00", "08:00"),  # 07:00 in Tokyo: today's 08:00 is still to come
        ("2026-06-10 20:00", "21:00"),  # 09:00 there: 08:00 is over, late today and right after
    ],
)
def test_the_server_moves_to_another_time_zone(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, moved: str, daily_at: str
) -> None:
    clock("America/New_York")
    at = datetime.fromisoformat(moved).astimezone()

    class Stopped(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:  # type: ignore[override]
            return at.astimezone(tz)

    monkeypatch.setattr("nanomuse.goals.store.datetime", Stopped)
    monkeypatch.setattr("nanomuse.reminders.store.datetime", Stopped)
    store = ReminderStore(tmp_path / "r.db")
    daily = store.create("Tabletten", repeat="daily 08:00")
    weekly = store.create("Müll", repeat="weekly 20:00")
    once = store.create("Anruf", at="2099-05-01 10:00")
    named = store.create("Flug", at="2099-05-01T10:00:00+09:00")
    paused = store.set_paused(store.create("Pause", repeat="daily 08:00").id, True)
    clock("Asia/Tokyo")
    assert store.put_right(lambda _id: "") >= 1
    assert f"{datetime.fromisoformat(store.get(daily.id).next_at).astimezone():%H:%M}" == daily_at
    assert f"{datetime.fromisoformat(store.get(weekly.id).next_at).astimezone():%H:%M}" == "20:00"
    assert store.get(once.id).next_at == once.next_at
    assert store.get(named.id).next_at == named.next_at
    assert paused is not None and store.get(paused.id).next_at == paused.next_at
    assert store.put_right(lambda _id: "") == 0


async def test_the_start_corrects_and_starts_nothing(clock: Clock, settings: Settings) -> None:
    clock("Europe/Berlin")
    svc = MuseService(settings, MockLLM([]))
    daily = svc.app.reminders.create("Tabletten", repeat="daily 08:00")
    goal = svc.app.goals.create("Lesen", check_in="daily 09:00")
    off = (datetime.fromisoformat(daily.next_at) + timedelta(minutes=30)).isoformat()
    svc.app.reminders._conn.execute("UPDATE reminders SET next_at=?", (off,))
    svc.app.goals._conn.execute("UPDATE goals SET next_check_in=?", (off,))
    svc._put_times_right()
    assert svc.app.reminders.get(daily.id).next_at == daily.next_at
    assert svc.app.goals.get(goal.id).next_check_in == goal.next_check_in
    assert not svc.deliveries.pending() and svc.threads["main"].inbox.empty()
    await svc.stop()

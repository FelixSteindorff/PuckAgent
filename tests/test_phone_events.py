"""What the iPhone tells by itself: sealed for the server, kept as long as the person said, and
handed to the routines that wait for it."""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from typing import Any

import pytest
from test_confirm import opened, seal
from test_sources import IPHONE, _phone, level, view

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.permissions import Kind
from nanomuse.phone_events import LABEL, Seal, read_event
from nanomuse.server import context_review, data_export, feed_privacy
from nanomuse.server.service import MuseService

CUTS, WHERE = "phone.shortcuts", "phone.location"


@pytest.fixture
def svc(settings: Settings) -> MuseService:
    service = MuseService(settings, llm=MockLLM([]))
    _phone(service)
    service.app.tools.get("phone_data").events = service.app.phone_events  # type: ignore[union-attr]
    return service


@pytest.fixture
def fired(svc: MuseService, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    monkeypatch.setattr(svc, "fire_trigger", lambda trigger, **kw: out.append({"t": trigger, **kw}))
    return out


def event(text: str = "The washing machine is done", ago: float = 0, **more: Any) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "source": CUTS, "at": time.time() - ago, "text": text, **more}


def tell(svc: MuseService, *events: Any, call: str = "events", **more: Any) -> dict[str, Any]:
    key = svc.phone_inbox.apply({"op": "phone_key"})["key"]
    body = {"call": call, "device": "iPhone", "events": list(events), **more}
    message, back = seal(key, body, LABEL)
    return opened(svc.phone_inbox.apply({"op": "phone_sealed", **message})["sealed"], back)


def texts(svc: MuseService) -> list[str]:
    return [e.text for e in svc.app.phone_events.list()]


async def read(svc: MuseService, command: str = "list") -> str:
    tool = svc.app.tools.get("phone_data")
    assert tool is not None
    result = await tool.execute(area="shortcuts", command=command)
    return result.output or result.error or ""


def test_the_key_stays_and_is_private(svc: MuseService) -> None:
    key = svc.phone_inbox.apply({"op": "phone_key"})["key"]
    path = svc.data_dir / "phone.key"
    assert Seal(path).public == key
    assert "phone.key" not in data_export.FILES
    assert "phone-events.db" in data_export.DATABASES


def test_only_what_was_sealed_for_it_is_opened(svc: MuseService) -> None:
    key = svc.phone_inbox.apply({"op": "phone_key"})["key"]
    message, _ = seal(key, {"call": "events", "events": [event()]}, b"puck-confirm-1")
    with pytest.raises(ValueError, match="not sealed"):
        svc.phone_inbox.apply({"op": "phone_sealed", **message})
    good, _ = seal(key, {"call": "events", "events": [event()]}, LABEL)
    svc.phone_inbox.apply({"op": "phone_sealed", **good})
    with pytest.raises(ValueError, match="not sealed"):  # the same letter again
        svc.phone_inbox.apply({"op": "phone_sealed", **good})
    assert len(texts(svc)) == 1
    assert tell(svc, call="something") == {"error": "unknown_call"}


def test_what_is_taken_and_what_is_not(svc: MuseService) -> None:
    good, old = event(), event(ago=9 * 86_400)
    ahead = event("from tomorrow", ago=-86_400)
    strange = [event(source="mail"), event(""), event(at="now"), event(id="../x"), "text"]
    answer = tell(svc, good, old, ahead, *strange)
    assert answer["taken"] == [good["id"], ahead["id"]]
    assert set(answer["refused"].values()) == {"unknown"} and old["id"] in answer["refused"]
    assert answer["reach"] == dict.fromkeys(
        (CUTS, WHERE, "phone.movement", "phone.health"), "automatic"
    )
    assert all(e.at <= time.time() for e in svc.app.phone_events.list())
    # the answer was lost on the way: taken again, kept once
    assert tell(svc, good)["taken"] == [good["id"]] and len(texts(svc)) == 2


@pytest.mark.parametrize("reach", ("off", "on_request", "automatic"))
async def test_the_level_says_what_becomes_of_it(
    svc: MuseService, fired: list[dict[str, Any]], reach: str
) -> None:
    own = svc.app.triggers.create("phone", "say it", match="washing")
    level(svc, CUTS, reach)
    one = event()
    answer = tell(svc, one)
    assert bool(answer["refused"]) is (reach == "off")
    assert [f["t"] for f in fired] == ([own.id] if reach == "automatic" else [])
    assert bool(texts(svc)) is (reach != "off")
    assert not svc.app.phone_events.waiting()
    rests = {i["id"]: i.get("rests") for i in svc.triggers_view()["items"]}[own.id]
    assert rests == (None if reach == "automatic" else [CUTS])


def test_a_routine_of_its_own_comes_before_the_one_for_everything(
    svc: MuseService, fired: list[dict[str, Any]]
) -> None:
    own = svc.app.triggers.create("phone", "say it", match="washing")
    watch = svc.app.triggers.create("watch", "what matters")
    tell(svc, event(), event("Parked on level 3"))
    assert [f["t"] for f in fired] == [own.id]
    waiting = svc.arrivals._waiting()
    assert [(i["trigger"], i["title"]) for i in waiting] == [(watch.id, "Parked on level 3")]
    assert not svc.app.phone_events.waiting()
    level(svc, CUTS, "off")
    svc.arrivals.hand_over()
    assert len(fired) == 1 and not svc.arrivals._waiting()


def test_what_comes_late_starts_nothing_of_the_moment(
    svc: MuseService, fired: list[dict[str, Any]]
) -> None:
    svc.app.triggers.create("phone", "say it")
    tell(svc, event(ago=3 * 3600))
    assert not fired and len(texts(svc)) == 1
    assert len(svc.app.phone_events.waiting()) == 1  # the review may still make something of it


async def test_without_a_routine_the_review_looks_once(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    async def review(_llm: Any, sources: Any, changed: Any, **_: Any) -> None:
        seen.append([s.text for k, s in sources.items() if k in changed])

    monkeypatch.setattr(context_review, "review", review)
    monkeypatch.setattr("nanomuse.server.context_watch.llm_ready", lambda *_: True)
    noon = datetime.now().astimezone().replace(hour=12)
    await svc.context_watch.poll(noon)
    assert not seen
    tell(svc, event("Parked on level 3"))
    await svc.context_watch.poll(noon)
    await svc.context_watch.poll(noon)
    assert len(seen) == 1 and "Parked on level 3" in seen[0][0]
    assert texts(svc) == ["Parked on level 3"]


def test_how_long_it_is_kept(svc: MuseService, fired: list[dict[str, Any]]) -> None:
    store = svc.app.phone_events
    tell(svc, event("old", ago=7.5 * 86_400), event("new"))
    store.done(e.id for e in store.waiting())
    assert svc.connections.sources_view()["keep"] == {
        "days": 30,
        "would_go": {"0": 2, "7": 1, "30": 0, "365": 0},
    }
    svc.phone_inbox.set_keep(7)
    assert texts(svc) == ["new"]
    svc.phone_inbox.set_keep(0)
    assert texts(svc) == []
    svc.app.triggers.create("phone", "say it")
    one = event()
    tell(svc, one)
    tell(svc, one)
    assert len(fired) == 1 and texts(svc) == []  # it did its work, and nothing stays
    for wrong in (1, True, "7", None):
        with pytest.raises(ValueError):
            svc.phone_inbox.set_keep(wrong)


def test_deleting_what_is_kept(svc: MuseService) -> None:
    svc.app.triggers.create("watch", "what matters")
    tell(svc, event(), event())
    assert view(svc)[CUTS]["kept"] == 2
    svc.phone_inbox.forget(CUTS)
    assert "kept" not in view(svc)[CUTS]
    assert not texts(svc) and not svc.arrivals._waiting()
    assert b"washing" not in (svc.data_dir / "phone-events.db").read_bytes()
    with pytest.raises(KeyError):
        svc.phone_inbox.forget("mail")


async def test_it_is_read_while_the_phone_is_closed(svc: MuseService) -> None:
    def parts() -> list[str]:
        found = feed_privacy.offered(list(svc.app.tools), svc.app.sources)
        tool = next((t for t in found if t.name == "phone_data"), None)
        return tool.parameters["properties"]["area"]["enum"] if tool else []

    svc.hub.others = lambda: [{**IPHONE, "online": False}]  # type: ignore[method-assign]
    assert parts() == []
    assert await read(svc) == "nothing in that time"
    tell(svc, event("first", ago=3 * 86_400), event("second"))
    assert parts() == ["shortcuts"]
    both = await read(svc)
    assert both.index("second") < both.index("first")
    assert "first" not in await read(svc, "list --days 1")
    assert "first" not in await read(svc, "list --limit 1")
    assert "only" in await read(svc, "delete --all")


# ------------------------------------------------------------------ places
def place(kind: str, name: str = "", ago: float = 0, **more: Any) -> dict[str, Any]:
    spot = {"place": name} if name else {"lat": 52.52031, "lon": 13.40502}
    at = time.time() - ago
    return {"id": str(uuid.uuid4()), "source": WHERE, "kind": kind, "at": at, **spot, **more}


def test_what_a_place_says(svc: MuseService) -> None:
    bad = [place("arrive"), place("move", lat="x"), place("move", lat=True), place("stay", "Home")]
    answer = tell(svc, place("arrive", "Home", motion="driving"), *bad)
    assert len(answer["taken"]) == 1 and len(answer["refused"]) == 4
    assert texts(svc) == ["Arrived at “Home”, in a vehicle"]
    level(svc, "phone.movement", "on_request")
    tell(svc, place("leave", "Home", motion="walking"))
    assert "Left “Home”" in texts(svc)


@pytest.mark.parametrize("reach", ("off", "on_request"))
def test_places_come_by_themselves_or_not_at_all(svc: MuseService, reach: str) -> None:
    level(svc, WHERE, reach)
    assert list(tell(svc, place("arrive", "Home"))["refused"].values()) == [reach]
    assert not texts(svc)


def test_arriving_and_leaving_start_what_waits_for_them(
    svc: MuseService, fired: list[dict[str, Any]]
) -> None:
    triggers = svc.app.triggers
    come = triggers.create("arrive", "say it", match="home")
    go, _watch = triggers.create("leave", "say it"), triggers.create("watch", "what matters")
    tell(svc, place("arrive", "Home"), place("arrive", "Work"), place("leave", "Work"))
    assert [(f["t"], f["title"]) for f in fired] == [(come.id, "Home"), (go.id, "Work")]
    assert [i["title"] for i in svc.arrivals._waiting()] == ["Work"]
    tell(svc, place("arrive", "Home", ago=3600))  # too late to matter, but in the list
    assert len(fired) == 2 and len(svc.arrivals._waiting()) == 1 and len(texts(svc)) == 4


def test_of_the_moves_of_a_quarter_of_an_hour_the_last_stays(svc: MuseService) -> None:
    start = time.time() // 900 * 900 - 3600
    for minute in (1, 6, 11, 16):
        tell(svc, place("move", lat=50 + minute, lon=8, ago=time.time() - start - minute * 60))
    assert texts(svc) == ["Moved, now near 66.000, 8.000", "Moved, now near 61.000, 8.000"]


#: an ordinary working day: (hour, what), a night in two parts, the moves of a commute by car and a
#: run in the evening among it
DAY = (
    *((6.6, "night"), (7.0, "night"), (19.5, "workout")),
    *((8.0, "leave Home"), (8.2, "move"), (8.3, "move"), (8.5, "arrive Work"), (12.2, "move")),
    *((12.9, "move"), (17.0, "leave Work"), (17.3, "move"), (17.5, "move"), (18.0, "arrive Home")),
)


@pytest.mark.parametrize(("mails", "runs"), [((), 1), ((9.0, 14.0, 20.0), 3)])
def test_what_a_day_costs(
    svc: MuseService,
    fired: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    mails: tuple[float, ...],
    runs: int,
) -> None:
    """Going to work and back starts no run of its own while there is mail, and one without."""
    watch = svc.app.triggers.create("watch", "what matters")
    svc.profile.quiet_hours = ""
    midnight = time.time() - 30 * 3600
    now = [midnight]
    monkeypatch.setattr(time, "time", lambda: now[0])
    left, letters = sorted(DAY), list(mails)
    for step in range(24 * 60):
        now[0] = midnight + step * 60
        if left and left[0][0] * 60 <= step:
            what, _, name = left.pop(0)[1].partition(" ")
            made = health(what) if what in ("night", "workout") else place(what, name)
            assert tell(svc, made)["taken"]
        if letters and letters[0] * 60 <= step:
            letters.pop(0)
            svc.arrivals._add(watch, "mail", "Hello", "Hello", f"mail:{step}")
        svc.arrivals.hand_over()
    assert len(fired) == runs
    assert all(f["context"].count("\n\n---\n\n") <= 4 for f in fired)
    assert any("Work" in f["context"] for f in fired)


async def test_the_review_knows_where_but_does_not_start_for_it(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, str]] = []

    async def review(_llm: Any, sources: Any, changed: Any, **_: Any) -> None:
        seen.append({s.kind: s.text for s in sources.values()})
        assert all(sources[k].kind != "place" for k in changed)

    monkeypatch.setattr(context_review, "review", review)
    monkeypatch.setattr("nanomuse.server.context_watch.llm_ready", lambda *_: True)
    noon = datetime.now().astimezone().replace(hour=12)
    tell(svc, place("arrive", "Work"))
    await svc.context_watch.poll(noon)
    assert not seen
    tell(svc, event("Parked on level 3"))
    monkeypatch.setattr(
        svc.app.phone_events,
        "list",
        lambda *_, **__: [read_event(place("arrive", "Work"), "", time.time())],
    )
    await svc.context_watch.poll(noon)
    assert "Work" in seen[0]["place"] and "level 3" in seen[0]["phone"]


async def test_the_history_of_places_is_read_here(svc: MuseService) -> None:
    tell(svc, place("arrive", "Work"))
    tool = svc.app.tools.get("phone_data")
    assert tool is not None
    svc.hub.others = lambda: [{**IPHONE, "online": False}]  # type: ignore[method-assign]
    assert "Arrived at “Work”" in (await tool.execute(area="location", command="history")).output
    assert tool.assess({"area": "location", "command": "remember --name Gym"}).kind == Kind.CHANGE


# ------------------------------------------------------------------ health
def health(kind: str, ago: float = 0, **more: Any) -> dict[str, Any]:
    at = time.time() - ago
    times = {"start": at - 8 * 3600, "end": at - 600, "minutes": 430}
    return {
        "id": str(uuid.uuid4()),
        "source": "phone.health",
        "kind": kind,
        "at": at,
        **times,
        **more,
    }


def test_what_a_night_and_a_workout_say(svc: MuseService) -> None:
    tell(svc, health("night", resting=54, steps=8200.4, ago=60))
    tell(svc, health("workout", name="Running", minutes=32, km=5.12, resting=54))
    run, night = texts(svc)
    assert run.startswith("Workout: Running, 32 minutes, 5.1 km, from ")
    assert night.startswith("Slept 7 h 10 min, from ")
    assert night.endswith("; resting heart rate 54; 8200 steps the day before")
    odd = [
        health("night", minutes="x"),
        health("night", start=5),
        health("pulse"),
        health("night", minutes=True),
    ]
    assert len(tell(svc, *odd)["refused"]) == 4
    tell(svc, health("night", resting=900, steps=-1))  # an unlikely number is left out
    assert texts(svc)[0].count(";") == 0


def test_of_a_night_the_whole_one_stays_and_starts_nothing(
    svc: MuseService, fired: list[dict[str, Any]]
) -> None:
    svc.app.triggers.create("watch", "what matters")
    tell(svc, health("night", minutes=200, ago=1800))
    tell(svc, health("night", minutes=430))
    tell(svc, health("workout", name="Yoga"))
    assert len(texts(svc)) == 2
    assert ["Slept" in i["text"] for i in svc.arrivals._waiting()] == [True, False]
    svc.arrivals.hand_over()
    assert not fired
    level(svc, "phone.health", "on_request")
    assert list(tell(svc, health("night"))["refused"].values()) == ["on_request"]


async def test_health_is_read_here_without_the_phone(svc: MuseService) -> None:
    tell(svc, health("night"))
    tool = svc.app.tools.get("phone_data")
    assert tool is not None
    svc.hub.others = lambda: [{**IPHONE, "online": False}]  # type: ignore[method-assign]
    assert "Slept 7 h 10" in (await tool.execute(area="health", command="history")).output

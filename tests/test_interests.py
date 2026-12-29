"""Interests: evidence in, a ranking out, and the person has the last word."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.memory import MemoryStore
from nanomuse.memory.consolidate import plan
from nanomuse.memory.interests import Event, Interests, Signal, learn, level_of, score_of
from nanomuse.schema import MAIN_THREAD, LLMResponse, now_iso
from nanomuse.server.api import create_app
from nanomuse.server.service import MuseService
from nanomuse.tools.memory_tools import InterestTool


@pytest.fixture
def book(tmp_path: Path) -> Interests:
    return Interests(MemoryStore(tmp_path / "m.db"))


def test_old_evidence_counts_less_and_silence_never_switches_off() -> None:
    now = datetime.now(UTC)
    old = (now - timedelta(days=45)).isoformat()
    assert score_of([Signal(now.isoformat(), "said")], now) == pytest.approx(2)
    assert score_of([Signal(old, "said")], now) == pytest.approx(1)
    assert score_of([Signal(now.isoformat(), "disliked")], now) < 0
    assert [level_of(s) for s in (-5, 0, 0.9, 3, 6)] == [2, 2, 3, 4, 5]


def test_the_ranking_follows_the_evidence_until_the_person_decides(book: Interests) -> None:
    jazz = book.note("Jazz piano", "liked", "a trio record")
    for day in ("2026-12-01", "2026-12-02"):
        book.note("Rail travel", "asked", f"night train {day}")
    assert [i.item.content for i in book.ranked()][0] == "Rail travel"
    again = book.note("jazz piano", "liked", "a trio record")  # same topic, same day, same words
    assert again.item.id == jazz.item.id and len(again.signals) == 1

    book.set_level(jazz.item.id, 5)
    assert book.ranked()[0].item.content == "Jazz piano" and book.ranked()[0].chosen
    book.set_level(jazz.item.id, 1)
    assert "Not interested, leave out: Jazz piano" in book.section()
    assert "Jazz piano:" not in book.section()
    auto = book.set_level(jazz.item.id, None)
    assert auto and not auto.chosen and auto.level == 3
    with pytest.raises(ValueError):
        book.set_level(jazz.item.id, 9)
    assert book.set_level("m_nope", 3) is None


def test_a_reworded_interest_keeps_its_evidence_and_its_level(book: Interests) -> None:
    first = book.note("Jazz", "liked", "a record")
    book.set_level(first.item.id, 4)
    changed = book.store.update(first.item.id, "Jazz piano trios")
    assert changed is not None
    view = book.get(changed.id)
    assert view and view.level == 4 and view.signals[0].note == "a record"


def test_forgetting_takes_an_interest_out_and_undo_brings_it_back(book: Interests) -> None:
    view = book.note("Jazz piano", "liked", "a record")
    assert book.store.forget(view.item.id)
    assert book.ranked() == []
    book.store.restore(book.store.history(1)[0].id)
    assert [s.note for s in book.ranked()[0].signals] == ["a record"]


def test_tidying_never_drops_an_interest_or_mixes_it_with_a_fact(book: Interests) -> None:
    interest = book.note("Jazz piano", "liked").item
    fact = book.store.add("Plays jazz piano", "general")
    reply = json.dumps(
        [
            {"op": "drop", "id": interest.id, "reason": "not a fact"},
            {"op": "merge", "ids": [interest.id, fact.id], "content": "Plays jazz piano"},
        ]
    )
    ops, skipped = plan(book.store.all(), reply)
    assert ops == [] and len(skipped) == 2


async def test_the_model_only_says_which_interest_an_event_belongs_to(book: Interests) -> None:
    known = book.note("Jazz piano", "liked", "a record").item.id
    reply = json.dumps(
        [
            {"event": "e1", "interest": known, "kind": "said", "weight": 99},
            {"event": "e2", "topic": "Night trains"},
            {"event": "e3", "topic": "Celebrity gossip"},  # a dislike starts no interest
            {"event": "e4", "interest": "m_invented"},
            {"event": "e99", "topic": "Nothing"},
        ]
    )
    touched = await learn(
        book,
        MockLLM([LLMResponse(content=reply)]),
        [
            Event("disliked", "piano news", now_iso()),
            Event("asked", "is there a night train to Vienna", now_iso()),
            Event("disliked", "gossip", now_iso()),
            Event("asked", "what time is it now", now_iso()),
        ],
    )
    assert {i.item.content for i in touched} == {"Jazz piano", "Night trains"}
    view = book.get(known)
    assert view and sorted(s.kind for s in view.signals) == ["disliked", "liked"]
    assert len(book.ranked()) == 2


async def test_the_tool_notes_ranks_and_lists(book: Interests) -> None:
    tool = InterestTool(book=book)
    assert "No interests" in (await tool.execute()).output
    await tool.execute(action="note", topic="Audio dramas", kind="used", why="12 hours in May")
    ident = book.ranked()[0].item.id
    assert "very important" in (await tool.execute(action="level", id=ident, level=5)).output
    assert "12 hours in May" in (await tool.execute(action="list")).output
    assert (await tool.execute(action="note", topic="x", kind="guessed")).error
    assert (await tool.execute(action="level", id="m_nope", level=2)).error


async def test_a_daily_pass_learns_from_messages_thumbs_and_likes(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = MockLLM([])
    svc = MuseService(settings, llm=llm)
    assert not svc.interests_due()  # an empty agent has nothing to learn from
    events = svc.threads[MAIN_THREAD].timeline.events
    events.append({"type": "user", "text": "which night trains go to Vienna", "ts": now_iso()})
    events.append({"type": "assistant", "text": "Two.", "feedback": "up", "feedback_at": now_iso()})
    post = {"id": "p1", "title": "A new sleeper line", "liked": True}
    monkeypatch.setattr(svc, "feed_posts", lambda: {"posts": [post]})
    assert svc.interests_due()
    kinds = [e.kind for e in svc._interest_events("")[0]]
    assert sorted(kinds) == ["asked", "liked", "liked"]

    llm.script.append(LLMResponse(content='[{"event": "e1", "topic": "Night trains"}]'))
    learned = await svc.learn_interests()
    assert [i["topic"] for i in learned] == ["Night trains"]
    assert "Interest: Night trains" in svc.app.docs.read("memory")
    assert not svc.interests_due()  # tomorrow at the earliest
    assert svc._interest_events(now_iso())[0] == []  # the like is not counted twice


def test_the_api_lists_adds_ranks_and_forgets(settings: Settings) -> None:
    settings.server.token = "secret-token"
    svc = MuseService(settings, llm=MockLLM([]))
    with TestClient(create_app(settings, svc)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        assert client.get("/api/interests").json() == []
        made = client.post("/api/interests", json={"topic": "Night trains"}).json()
        url = f"/api/interests/{made['id']}"
        assert made["level"] == 3 and not made["chosen"]
        assert client.put(url, json={"level": 7}).status_code == 422
        assert client.put(url, json={"level": 1}).json()["level"] == 1
        shared = svc.app.docs.read("memory")
        assert "Not interested in: Night trains" in shared and "Interest: Night" not in shared
        assert client.put(url, json={"level": None}).json()["chosen"] is False
        assert "Interest: Night trains" in svc.app.docs.read("memory")
        assert client.put("/api/interests/m_nope", json={"level": 2}).status_code == 404
        assert client.delete(f"/api/memory/{made['id']}").json() == {"ok": True}
        assert client.get("/api/interests").json() == []
        assert "Night trains" not in svc.app.docs.read("memory")

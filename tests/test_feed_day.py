"""The personal post of the day and what the ideas are written from."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.memory import MemoryStore
from nanomuse.reminders import Reminder
from nanomuse.schema import LLMResponse
from nanomuse.server import feed_day, ideas_context
from nanomuse.server.service import MuseService

NOW = datetime.now().astimezone().replace(hour=9, minute=0, second=0, microsecond=0)


def review(title: str = "Ready for the review", body: str = "Start with the decision.") -> Any:
    return LLMResponse(
        content=json.dumps(
            [
                {
                    "form": "brief",
                    "title": title,
                    "why_now": "Before the Atlas review",
                    "body": body,
                    "area": "research",
                    "anchor": "S1",
                    "sources": [
                        {"id": "S1", "quote": "Atlas review"},
                        {"id": "S2", "quote": "start with the decision"},
                    ],
                }
            ]
        )
    )


@pytest.fixture
def svc(settings: Settings) -> MuseService:
    service = MuseService(settings, llm=MockLLM([]))
    service.profile.quiet_hours = ""
    service.settings.agent.user_profile = "For reviews, start with the decision and its owner."
    service.app.goals.create("Atlas review", steps=["Draft agenda"])
    return service


def routine(text: str, name: str = "", at: datetime = NOW, repeat: str = "daily") -> Reminder:
    return Reminder("r1", text, "task", "main", "active", at.isoformat(), repeat, "", "", 0, name)


# ------------------------------------------------------------------------- the day's post
async def test_the_personal_post_is_marked_as_the_day_and_has_no_tools(svc: MuseService) -> None:
    svc.app.llm.script.append(review())
    post = (await svc.write_feed_posts(scheduled=True))["posts"][0]
    assert post["area"] == feed_day.DAY
    assert not svc.app.llm.calls[0]["tools"]


async def test_a_second_look_replaces_the_mornings_post(svc: MuseService) -> None:
    svc.app.llm.script.append(review())
    await svc.write_feed_posts(scheduled=True)
    data = svc.feed_posts()
    data["generated_at"] = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    svc._save_feed(data)
    goal = svc.app.goals.list("active")[0]
    svc.app.goals.update(goal.id, description="The meeting moved to Friday")
    svc.app.llm.script.append(review("The review is on Friday now"))
    posts = (await svc.write_feed_posts(scheduled=True, changed=True))["posts"]
    assert [p["title"] for p in posts] == ["The review is on Friday now"]


async def test_off_and_a_briefing_leave_the_day_out(svc: MuseService) -> None:
    svc.profile.proactivity = "off"
    assert not svc.feed_posts_due()
    assert (await svc.write_feed_posts(scheduled=True))["posts"] == []
    svc.profile.proactivity = "default"
    svc.app.reminders.create(
        "Go through mail and calendar for me",
        kind="task",
        title="Morning briefing",
        repeat="daily 23:59",
    )
    data = await svc.write_feed_posts(scheduled=True)
    assert data["posts"] == [] and data["generated_at"]  # done for today
    assert not svc.app.llm.calls


async def test_what_the_feed_tells_already_is_not_told_as_the_day(svc: MuseService) -> None:
    svc.add_feed_post("Ready for the Atlas review meeting", "All about it.", "goals")
    svc.app.llm.script.append(review("Atlas review meeting: ready"))
    data = await svc.write_feed_posts(scheduled=True)
    assert [p["title"] for p in data["posts"]] == ["Ready for the Atlas review meeting"]
    sent = json.loads(svc.app.llm.calls[0]["messages"][-1].content)
    assert sent["already_told"] == ["Ready for the Atlas review meeting"]


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (routine("Dein Tagesüberblick: Termine und Wetter"), True),
        (routine("每日简报：日程和天气"), True),
        (routine("Look for new jazz records"), False),
        (routine("x", "Daily briefing", NOW + timedelta(days=2)), False),
        (routine("x", "Daily briefing", repeat=""), False),
    ],
)
def test_which_routine_is_a_briefing_of_today(row: Reminder, expected: bool) -> None:
    assert feed_day.briefed_by_routine([row], NOW) is expected


async def test_the_day_is_read_on_the_other_devices_too(svc: MuseService) -> None:
    svc.app.llm.script.append(review())
    await svc.write_feed_posts(scheduled=True)
    _, rows = svc.sync.feed._local()
    assert [r["title"] for r in rows if r.get("area") == feed_day.DAY] == ["Ready for the review"]


# -------------------------------------------------------------------------------- ideas
def filled(tmp_path: Any) -> MemoryStore:
    store = MemoryStore(tmp_path / "m.db")
    store.add("Allergic to nuts", category="profile")
    old = (datetime.now(UTC) - timedelta(days=400)).isoformat()
    store._conn.execute("UPDATE memories SET created_at=?, updated_at=?", (old, old))
    store._conn.commit()
    for n in range(60):
        store.add(f"Passing remark number {n}", category="note")
        at = (datetime.now(UTC) - timedelta(hours=60 - n)).isoformat()
        store._conn.execute(
            "UPDATE memories SET created_at=?, updated_at=? WHERE content LIKE ?",
            (at, at, f"% {n}"),
        )
    store._conn.commit()
    return store


async def test_an_old_fact_that_matters_stays_in(tmp_path: Any) -> None:
    chosen = [m.content for m in await ideas_context.memories(filled(tmp_path), "")]
    assert len(chosen) == ideas_context.MEMORIES
    assert "Allergic to nuts" in chosen and "Passing remark number 59" in chosen


async def test_what_fits_comes_before_what_is_new_and_recall_by_meaning_may_be_missing(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = filled(tmp_path)

    async def missing(*_: Any, **__: Any) -> Any:
        raise RuntimeError("no embedding endpoint")

    monkeypatch.setattr(store, "search_async", missing)
    chosen = [m.content for m in await ideas_context.memories(store, "remark number 7")]
    assert "Passing remark number 7" in chosen and "Allergic to nuts" in chosen


async def test_ideas_are_written_from_interests_likes_and_the_calendar(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ideas_context, "coming_up", lambda *_: "Friday: concert")
    svc.app.interests.note("Night trains", "said", "asked for news")
    svc.add_feed_post("A sleeper returns", "From spring.", "research")
    data = svc.feed_posts()
    data["posts"][0]["liked"] = True
    svc._save_feed(data)
    svc.app.llm.script.append(LLMResponse(content="[]"))
    await svc._refresh_ideas(6, keep=False)
    sent = "\n".join(str(m.content) for m in svc.app.llm.calls[0]["messages"])
    for part in ("Friday: concert", "Night trains", "A sleeper returns", "Atlas review"):
        assert part in sent

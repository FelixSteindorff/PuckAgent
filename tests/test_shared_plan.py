"""Goals and routines kept by this runtime and changed from any device of the account."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nanomuse.config import Settings
from nanomuse.server import create_app
from nanomuse.server.service import MuseService


@pytest.fixture()
def world(settings: Settings) -> tuple[MuseService, Any]:
    settings.server.token = "secret-token"
    settings.server.share_url = "http://192.0.2.7:8787"
    svc = MuseService(settings)
    client = TestClient(create_app(settings, service=svc))
    auth = {"Authorization": f"Bearer {svc.roles.key()}"}

    def ask(op: str, expect: int = 200, **body: Any) -> dict[str, Any]:
        r = client.post("/models/v1/plan", json={"op": op, **body}, headers=auth)
        assert r.status_code == expect, r.text
        return dict(r.json())

    ask.client = client  # type: ignore[attr-defined]
    return svc, ask


def test_a_goal_moves_over_once_and_is_changed_from_a_device(world):
    svc, ask = world
    steps = [{"title": "Shoes", "done": True}, {"title": "Run", "done": False}]
    goal = {"title": "Run 5 km", "steps": steps, "category": "health", "check_in": "daily 09:00"}
    gid = ask("goal_new", **goal, note="Half way", paused=True)["id"]
    again = ask("goal_new", **goal)
    assert again["id"] == gid and len(again["plan"]["goals"]) == 1
    row = again["plan"]["goals"][0]
    assert (row["status"], row["progress"], row["next"], row["note"]) == (
        "paused",
        "1/2",
        "Run",
        "Half way",
    )
    row = ask("goal_change", id=gid, status="active", title="Run 10 km", due="2027-03-01")
    assert (row["plan"]["goals"][0]["title"], row["plan"]["goals"][0]["due"]) == (
        "Run 10 km",
        "2027-03-01",
    )
    assert json.loads(svc.hub.docs.plan()) == row["plan"]
    ask("goal_change", 400, id=gid, status="gone")
    ask("goal_change", 400, id=gid, step_index=9, step_status="done")
    ask("goal_change", 410, id="g_none", title="x")
    assert ask("goal_change", id=gid, status="done")["plan"]["goals"] == []
    ask("goal_delete", id=gid)
    ask("goal_delete", id=gid)
    assert svc.app.goals.get(gid) is None


def test_a_goal_without_steps_is_still_worked_on(world):
    svc, ask = world
    ask("goal_new", title="Learn Morse")
    goal = svc._pick_goal_for_pass()
    assert goal is not None and goal.next_step.title == "Learn Morse"


def test_goals_take_turns(world):
    svc, ask = world
    one = svc._next_pass_delay()
    first, second = (ask("goal_new", title=t)["id"] for t in ("One", "Two"))
    svc.app.goals._conn.execute("UPDATE goals SET updated_at = '2026-01-01T00:00:00+00:00'")
    picked = svc._pick_goal_for_pass().id
    svc._goal_passed[picked] = "2026-01-02T00:00:00+00:00"
    assert {picked, svc._pick_goal_for_pass().id} == {first, second}
    # overdue goes first, and still lets the other one have its turn
    svc.app.goals._conn.execute("UPDATE goals SET due = '2026-01-01' WHERE id = ?", (first,))
    svc._goal_passed.clear()
    assert svc._pick_goal_for_pass().id == first
    svc._goal_passed[first] = "2026-01-02T00:00:00+00:00"
    assert svc._pick_goal_for_pass().id == second
    assert svc._next_pass_delay() <= one


def test_a_routine_is_made_paused_changed_and_ended(world):
    svc, ask = world
    ask("routine_new", 400, text="Mails", repeat="sometimes")
    rid = ask("routine_new", text="Mails", repeat="daily 08:00")["id"]
    assert ask("routine_new", text="Mails", repeat="daily 08:00")["id"] == rid
    row = ask("routine_change", id=rid, paused=True)["plan"]["routines"][0]
    assert (row["status"], row["kind"]) == ("paused", "task")
    assert svc.app.reminders.due() == [] and svc.app.reminders.list("active") == []
    svc.app.reminders.list(None)  # prunes finished ones, not paused ones
    ask("routine_run", 400, id=rid)
    row = ask("routine_change", id=rid, paused=False, text="Mail", repeat="weekly mon 07:30")
    assert row["plan"]["routines"][0] | {"next_at": ""} == {
        "id": rid,
        "title": "Mail",
        "text": "Mail",
        "kind": "task",
        "status": "active",
        "repeat": "weekly mon 07:30",
        "next_at": "",
    }
    ask("routine_change", 400, id=rid, repeat="", at="2020-01-01 08:00")
    ask("routine_change", id=rid, paused=True)
    assert ask("routine_delete", id=rid)["plan"]["routines"] == []
    ask("routine_change", 410, id=rid, text="x")


def test_only_with_the_key_and_only_when_shared(world):
    svc, ask = world
    client = ask.client
    assert client.post("/models/v1/plan", json={"op": "goal_new"}).status_code == 401
    ask("format_disk", 400)
    svc.settings.server.share_url = ""
    assert svc.shared_plan.view()["writable"] is False
    ask("goal_new", 404, title="x")


def test_the_web_app_pauses_a_routine(world):
    svc, ask = world
    rid = ask("routine_new", text="Mails", repeat="daily 08:00")["id"]
    auth = {"Authorization": "Bearer secret-token"}
    r = ask.client.patch(f"/api/reminders/{rid}", json={"paused": True}, headers=auth)
    assert r.json()["status"] == "paused"
    assert [x["id"] for x in ask.client.get("/api/reminders", headers=auth).json()] == [rid]


def test_interests_are_ranked_and_corrected_from_a_device(world):
    svc, ask = world
    assert svc.sync is not None and svc.interests_view() == []
    iid = ask("interest_new", topic="Night trains")["id"]
    row = ask("interest_level", id=iid, level=5)["plan"]["interests"][0]
    assert (row["topic"], row["level"], row["chosen"]) == ("Night trains", 5, True)
    row = ask("interest_level", id=iid, level=0)["plan"]["interests"][0]
    assert (row["level"], row["chosen"]) == (3, False)
    ask("interest_new", 400, topic=" ")
    ask("interest_level", 400, id=iid, level=9)
    ask("interest_level", 410, id="m_none", level=2)
    fact = svc.app.memory.add("Lives by the sea", "profile")
    ask("interest_delete", id=fact.id)  # not an interest: stays
    assert svc.app.memory.get(fact.id) is not None
    assert ask("interest_delete", id=iid)["plan"]["interests"] == []

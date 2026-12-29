"""Goals that wait for somebody: left alone until their day, never forgotten."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from nanomuse.config import Settings
from nanomuse.goals import GoalStore
from nanomuse.llm import MockLLM
from nanomuse.server.service import MuseService, goal_to_dict
from nanomuse.tools.goal_tools import Goals

LATER = (date.today() + timedelta(days=5)).isoformat()
TODAY = date.today().isoformat()


def test_a_wait_always_has_a_day(tmp_path: Path) -> None:
    store = GoalStore(tmp_path / "g.db")
    goal = store.create("Refund", steps=["Write"], waiting_for=" the shop's\nreply ")
    assert goal.waiting_for == "the shop's reply"
    assert goal.recheck == (date.today() + timedelta(days=3)).isoformat() and goal.held
    assert "waiting for: the shop's reply" in goal.render()
    goal = store.update(goal.id, recheck=LATER)
    assert goal and goal.recheck == LATER
    goal = store.update(goal.id, waiting_for="the bank")  # another wait, another day
    assert goal and goal.recheck != LATER
    with pytest.raises(ValueError):
        store.update(goal.id, recheck="soon")
    goal = store.update(goal.id, waiting_for="")
    assert goal and goal.recheck == "" and not goal.held and goal.workable
    assert store.update(goal.id, recheck=LATER).recheck == ""  # type: ignore[union-attr]
    # nothing left to do but wait: its day still comes
    idle = store.create("Parcel", waiting_for="the parcel", recheck=TODAY)
    assert idle.workable and not idle.held


def test_an_older_database_gets_the_new_columns(tmp_path: Path) -> None:
    path = tmp_path / "g.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE goals (id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL "
        "DEFAULT '', status TEXT NOT NULL DEFAULT 'active', notes TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL);"
        "INSERT INTO goals (id, title, created_at, updated_at) VALUES ('g_1', 'Old', '', '');"
    )
    conn.close()
    goal = GoalStore(path).get("g_1")
    assert goal and (goal.done_when, goal.waiting_for, goal.recheck) == ("", "", "")


async def test_the_tool_sets_and_clears_a_wait(tmp_path: Path) -> None:
    tool = Goals(store=GoalStore(tmp_path / "g.db"))
    await tool.execute(action="create", title="Refund", done_when="The money is on the account")
    gid = tool.store.list()[0].id
    said = await tool.execute(action="update", goal_id=gid, waiting_for="a reply", recheck=LATER)
    assert LATER in said.output and "done when: The money" in said.output
    assert "waiting_for" in tool.assess({"action": "update", "waiting_for": ""}).summary
    said = await tool.execute(action="update", goal_id=gid, waiting_for="")
    assert "waiting for" not in said.output


async def test_a_background_pass_leaves_a_waiting_goal_alone_until_its_day(
    settings: Settings,
) -> None:
    svc = MuseService(settings, llm=MockLLM([]))
    store = svc.app.goals
    held = store.create("Refund", steps=["Write"], waiting_for="a reply", recheck=LATER)
    assert svc._pick_goal_for_pass() is None and svc.upcoming()["queue"] == []
    assert goal_to_dict(held)["waiting_for"] == "a reply"
    store.update(held.id, recheck=TODAY)
    picked = svc._pick_goal_for_pass()
    assert picked and picked.id == held.id
    assert "waiting for a reply" in svc.app.agent.build_system_prompt("hi")

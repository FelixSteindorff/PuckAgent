"""Tasks, ideas, triggers, saved posts and files: one list, changed from any device."""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nanomuse.config import Settings
from nanomuse.llm.mock import MockLLM
from nanomuse.schema import Function, LLMResponse, RiskLevel, ToolCall
from nanomuse.server import create_app
from nanomuse.server.rooms import same_idea
from nanomuse.server.service import MuseService
from nanomuse.ui import ApprovalRequest

IDEA = {
    "title": "Compare bike lights",
    "prompt": "Compare three bike lights for me",
    "kind": "chat",
}


@pytest.fixture()
def world(settings: Settings) -> tuple[MuseService, Any]:
    settings.server.token = "secret-token"
    settings.server.share_url = "http://192.0.2.7:8787"
    svc = MuseService(settings, llm=MockLLM([]))
    client = TestClient(create_app(settings, service=svc))
    device = {"Authorization": f"Bearer {svc.roles.key()}"}

    def ask(op: str, expect: int = 200, **body: Any) -> str:
        r = client.post("/models/v1/plan", json={"op": op, **body}, headers=device)
        assert r.status_code == expect, r.text
        return str(r.json().get("id"))

    ask.client, ask.device = client, device  # type: ignore[attr-defined]
    ask.web = {"Authorization": "Bearer secret-token"}  # type: ignore[attr-defined]
    return svc, ask


def call(name: str, **args: Any) -> ToolCall:
    return ToolCall(function=Function(name=name, arguments=json.dumps(args)))


def ideas(svc: MuseService, *rows: dict[str, Any]) -> None:
    data = {"generated_at": "2026-01-01T00:00:00+00:00", "source": "model", "ideas": list(rows)}
    svc._ideas_file().write_text(json.dumps(data), "utf-8")


def test_an_empty_puck_has_empty_rooms(world):
    svc, ask = world
    view = ask.client.get("/api/rooms", headers=ask.web).json()
    assert view["tasks"] == {"waiting": [], "running": [], "planned": [], "done": []}
    assert view["ideas"]["ideas"] == [] and view["posts"] == []
    assert view == ask.client.get("/models/v1/rooms", headers=ask.device).json()
    assert svc.shared_plan.view()["rooms"] == {"stamp": view["stamp"], "waiting": 0}
    assert ask.client.get("/api/library", headers=ask.web).json() == []
    assert ask.client.get("/models/v1/rooms", headers=ask.web).status_code == 401
    assert not svc.ideas_due()  # nothing is known about the person yet


async def test_an_approval_waits_in_one_list_and_is_answered_once(world):
    svc, ask = world
    request = ApprovalRequest(
        tool="email", args={}, summary="Send a mail to Kim", risk=RiskLevel.SENSITIVE,
        purpose="Working on your goal: Party",
    )  # fmt: skip
    svc.app.goals.create("Party", "", ["Invite people"])
    asking = asyncio.create_task(svc.ui.ask_approval(request))
    await asyncio.sleep(0)
    before = svc.rooms.badge()
    assert before["waiting"] == 1
    row = svc.tasks.view()["waiting"][0]
    assert (row["kind"], row["title"], row["chat"]) == ("approval", "Send a mail to Kim", "main")
    assert row["goal"] == "Party" and row["goal_id"]
    with pytest.raises(ValueError):
        svc.shared_plan.apply({"op": "approval_decide", "id": row["id"]})
    svc.shared_plan.apply({"op": "approval_decide", "id": row["id"], "approved": True})
    assert (await asking).approved
    assert svc.timeline("main").get(row["id"])["status"] == "approved"
    with pytest.raises(KeyError):
        svc.shared_plan.apply({"op": "approval_decide", "id": row["id"], "approved": False})
    after = svc.rooms.badge()
    assert after["waiting"] == 0 and after["stamp"] != before["stamp"]


async def test_another_device_gives_the_answers_the_card_offers(world):
    svc, _ = world
    request = ApprovalRequest(
        tool="email", args={}, summary="Send a mail to Kim", risk=RiskLevel.SENSITIVE,
    )  # fmt: skip
    asking = asyncio.create_task(svc.ui.ask_approval(request))
    await asyncio.sleep(0)
    row = svc.tasks.view()["waiting"][0]
    assert row["scopes"] == ["once"] and row["covers"] == "once"
    assert row["timeout"] == int(svc.ui.approval_timeout)
    change = {"op": "approval_decide", "id": row["id"], "approved": True}
    # an app of an earlier version may still say how long; a yes means what the card says
    svc.shared_plan.apply({**change, "scope": "conversation"})
    assert (await asking).approved


def test_a_card_nobody_listens_to_is_not_waiting(world):
    svc, _ = world
    svc.timeline("main").add({"type": "approval", "status": "pending", "summary": "Old"})
    assert svc.tasks.view()["waiting"] == []


async def test_a_question_waits_until_it_is_answered(world):
    svc, _ = world
    asking = asyncio.create_task(svc.ui.ask_user("Which day?"))
    await asyncio.sleep(0)
    assert [r["title"] for r in svc.tasks.view()["waiting"]] == ["Which day?"]
    svc.ui.answer_question("main", "Monday")
    await asking
    assert svc.tasks.view()["waiting"] == []


def test_a_changed_plan_waits_for_an_answer(world):
    svc, ask = world
    goal = svc.app.goals.create("Move", "", ["Boxes"])
    svc.app.goals.propose(goal.id, "A van first", ["Van", "Boxes"])
    row = svc.tasks.view()["waiting"][0]
    assert (row["kind"], row["title"], row["goal"]) == ("proposal", "A van first", "Move")
    ask("proposal_decide", id=row["id"], approved=True)
    ask("proposal_decide", 410, id=row["id"], approved=True)
    assert [s.title for s in svc.app.goals.get(goal.id).steps] == ["Van", "Boxes"]


def test_what_is_planned_names_its_goal(world):
    svc, _ = world
    svc.create_reminder("Call mum", at="2099-01-01 18:00")
    svc.create_reminder("Weekly look back", repeat="monthly 1 09:00", kind="task")
    first = svc.app.goals.create("Run 5 km", "", ["Buy shoes"])
    svc.app.goals.update(first.id, due=(date.today() + timedelta(days=2)).isoformat())
    svc.app.goals.create("Read more", "", ["Next book, never finished"])
    svc.app.goals.create("Paint the fence", "", ["Paint"], due="2099-05-01")
    second = svc.app.goals.create("Passport", "", ["Photo"])
    svc.app.goals.update(second.id, waiting_for="the office", recheck="2099-02-01")
    rows = {r["title"]: r for r in svc.tasks.view()["planned"]}
    assert rows["Call mum"]["kind"] == "reminder" and rows["Call mum"]["routine_id"]
    assert rows["Buy shoes"]["goal"] == "Run 5 km" and rows["Buy shoes"]["goal_id"] == first.id
    assert rows["the office"]["state"] == "waiting_for" and rows["the office"]["goal"] == "Passport"
    # a goal itself is no task, and a routine only when its next run is near
    assert not {"Run 5 km", "Passport"} & set(rows)
    # what goes on without a date, or is due much later, is under Goals
    assert not {"Next book, never finished", "Paint"} & set(rows)
    near = "Weekly look back" in rows
    due = svc.app.reminders.list("active")
    assert near == any(r.repeat and _near(r.next_at) for r in due)


def _near(iso: str) -> bool:
    from datetime import UTC, datetime, timedelta

    return datetime.fromisoformat(iso) - datetime.now(UTC) <= timedelta(hours=24)


def test_what_is_done_leaves_out_small_talk_and_runs_that_said_nothing(world):
    svc, _ = world
    add = svc.timeline("main").add
    add({"type": "user", "text": "Hello"})
    add({"type": "assistant", "text": "Hi", "final": True})
    add({"type": "user", "text": "Make a table of the bills"})
    add({"type": "artifact", "path": "bills.csv", "name": "bills.csv"})
    add({"type": "assistant", "text": "Here it is.", "final": True})
    run = {"type": "assistant", "source": "background", "final": True}
    add({**run, "text": "Nothing new", "about": "New mail: Shop", "quiet": True})
    add({**run, "text": "**Shoes** are ordered.", "about": "Working on your goal: Run 5 km"})
    add({**run, "text": "Rain today.", "about": "Routine: Morning brief"})
    broken = {"type": "notice", "level": "error", "source": "background", "text": "No model"}
    add({**broken, "about": "Routine: Evening brief"})
    rows = [(r["kind"], r["title"], r["goal"], r["state"]) for r in svc.tasks.view()["done"]]
    assert sorted(rows) == [
        ("chat", "Make a table of the bills", "", "done"),
        ("routine", "Evening brief", "", "failed"),
        ("routine", "Morning brief", "", "done"),
        ("step", "Shoes are ordered.", "Run 5 km", "done"),
    ]


async def test_what_runs_is_named_by_what_it_is_for(settings: Settings):
    svc = MuseService(settings, llm=MockLLM([]))
    seen: list[dict[str, Any]] = []
    goal = svc.app.goals.create("Garden", "", ["Buy seeds"])

    async def run(*_: Any, **__: Any) -> str:
        seen.append(svc.tasks.view())
        return "Seeds are bought."

    svc.threads["main"].agent.run = run  # type: ignore[method-assign]
    svc.advance_goal(goal.id)
    await svc.threads["main"].worker
    (row,) = seen[0]["running"]
    assert (row["kind"], row["title"], row["goal"]) == ("step", "Buy seeds", "Garden")
    assert not any(r["goal"] == "Garden" and r["state"] == "queued" for r in seen[0]["planned"])
    after = svc.tasks.view()
    assert after["running"] == [] and after["done"][0]["goal_id"] == goal.id


def test_an_idea_becomes_a_message_a_routine_or_a_goal(world, monkeypatch):
    svc, ask = world
    sent: list[str] = []
    monkeypatch.setattr(svc, "send", lambda tid, text, **_: sent.append(text))
    routine = {
        "title": "Evening news",
        "prompt": "Sum up the news",
        "kind": "routine",
        "time": "19:30",
    }
    goal = {
        "title": "Learn Morse",
        "detail": "Ten minutes a day",
        "prompt": "Make a plan",
        "kind": "goal",
    }
    ideas(svc, IDEA, routine, goal)
    by_title = {i["title"]: i["id"] for i in svc.rooms.ideas()["ideas"]}
    assert ask("idea_accept", id=by_title["Compare bike lights"]) == "chat:main"
    assert sent == [IDEA["prompt"]]
    assert ask("idea_accept", id=by_title["Evening news"]).startswith("routine:")
    assert svc.app.reminders.list("active")[0].repeat == "daily 19:30"
    assert ask("idea_accept", id=by_title["Learn Morse"]).startswith("goal:")
    assert svc.app.goals.list("active")[0].title == "Learn Morse"
    assert svc.rooms.ideas()["ideas"] == []
    ask("idea_accept", 410, id=by_title["Evening news"])  # another device was faster


async def test_a_dismissed_idea_stays_away_after_new_ones_are_written(settings: Settings):
    again = '[{"title": "Compare lights for your bike", "prompt": "Compare bike lights"},'
    again += ' {"title": "Plan the garden", "prompt": "Plan my garden for spring"}]'
    llm = MockLLM([LLMResponse(content=again)])
    svc = MuseService(settings, llm=llm)
    svc.app.goals.create("Ride more", "", ["Lights"])
    ideas(svc, IDEA)
    svc.shared_plan.apply({"op": "idea_dismiss", "id": svc.rooms.ideas()["ideas"][0]["id"]})
    await svc.refresh_ideas()
    assert [i["title"] for i in svc.rooms.ideas()["ideas"]] == ["Plan the garden"]
    assert "Compare bike lights" in str(llm.calls[-1])
    # and after a restart
    later = MuseService(settings, llm=MockLLM([]))
    assert [i["title"] for i in later.rooms.ideas()["ideas"]] == ["Plan the garden"]


def test_an_idea_of_the_built_in_list_is_answered_for_every_device(world):
    svc, ask = world
    ask("idea_dismiss", id="cat:week", idea={"title": "Plan my week", "prompt": "Plan"})
    assert svc.rooms.ideas()["answered"] == ["cat:week"]
    ask("idea_dismiss", 410, id="cat:week", idea={"title": "Plan my week"})
    ask("idea_dismiss", 410, id="idea_unknown")


def test_same_idea():
    assert same_idea({"title": "Plan the week"}, {"title": "Plan the week!"})
    assert not same_idea({"title": "Plan the week"}, {"title": "Plan the holiday"})
    assert not same_idea({"title": ""}, {"title": ""})


def test_triggers_are_changed_from_a_device_without_the_webhook_key(world):
    svc, ask = world
    hook = svc.create_trigger("hook", "Check the site", match="deploy")
    item = svc.rooms.view()["triggers"]["items"][0]
    assert item["id"] == hook.id and not {"secret", "url"} & set(item)
    assert hook.secret not in str(svc.rooms.view())
    ask("trigger_change", id=hook.id, text="Check both sites")
    assert svc.app.triggers.get(hook.id).text == "Check both sites"
    ask("trigger_new", 400, kind="hook", text="x")
    ask("trigger_delete", id=hook.id)
    ask("trigger_change", 410, id=hook.id, text="x")


def test_the_library_knows_favourites_and_the_way_back(world):
    svc, ask = world
    ws = svc.workspace()
    for path in ("report.md", "spaces/Garden/index.html", "node_modules/x/a.js", ".secret/key"):
        (ws / path).parent.mkdir(parents=True, exist_ok=True)
        (ws / path).write_text("hello", "utf-8")
    ev = svc.timeline("main").add({"type": "artifact", "path": "report.md", "name": "report.md"})
    ask("file_star", path="report.md", on=True)
    ask("file_star", 410, path="gone.md", on=True)
    ask("file_star", 400, path="../out.md", on=True)
    files = {f["path"]: f for f in ask.client.get("/api/library", headers=ask.web).json()}
    assert set(files) == {"report.md", "spaces/Garden/index.html"}
    row = files["report.md"]
    assert (row["starred"], row["chat"], row["event"], row["kind"]) == (
        True,
        "main",
        ev["id"],
        "artifact",
    )
    assert files["spaces/Garden/index.html"]["name"] == "Garden"
    get = lambda path: ask.client.get(f"/models/v1/files{path}", headers=ask.device)  # noqa: E731
    assert {f["path"] for f in get("").json()["files"]} == set(files)
    assert get("/report.md").content == b"hello"
    assert get("/.secret/key").status_code == 410 and get("/gone.md").status_code == 410
    ask("file_star", path="report.md", on=False)
    assert svc.rooms.state["stars"] == {}


def test_the_browsers_sign_ins_and_the_data_folder_are_nobodys_files(world):
    svc, ask = world
    ws = svc.workspace()
    profile = svc.app.browser_tool().profile_dir.resolve()
    svc.settings.data_dir = ws / "own"
    inner = [profile / "Default" / "Cookies", ws / "own" / "vault.key"]
    for path in inner:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("secret", "utf-8")
    (ws / "link.txt").symlink_to(inner[0])
    assert svc.rooms.files() == [] and svc.list_files() == []
    client = ask.client
    assert client.get("/api/files", headers=ask.web).json() == []
    names = [p.relative_to(ws).as_posix() for p in inner]
    names += ["link.txt", names[0].upper(), "x/../" + names[0]]
    for name in names:
        with pytest.raises(PermissionError):
            svc.resolve_workspace_path(name)
        quoted = name.replace("..", "%2e%2e")
        assert client.get(f"/models/v1/files/{quoted}", headers=ask.device).status_code == 410
        assert client.get(f"/api/files/{quoted}", headers=ask.web).status_code == 403
        ask("file_star", 400, path=name, on=True)
    assert svc.rooms.state["stars"] == {}


def test_the_library_holds_what_was_made(world):
    svc, _ = world
    for path in ("attachments/2026-01-01/a.pdf", "from-devices/x/b.txt", "screenshots/c.png"):
        (svc.workspace() / path).parent.mkdir(parents=True, exist_ok=True)
        (svc.workspace() / path).write_text("x", "utf-8")
        assert Path(svc.resolve_workspace_path(path)).is_file()  # the chat still shows it
    (svc.workspace() / "downloads").mkdir()
    (svc.workspace() / "downloads" / "form.pdf").write_text("x", "utf-8")
    assert [f["path"] for f in svc.rooms.files()] == ["downloads/form.pdf"]


LONG = "Morning look: call the overview tool and read single mails, events or notes where needed."


def test_a_routine_has_a_short_name_that_can_be_changed(world):
    svc, ask = world
    rid = ask("routine_new", text=LONG, repeat="daily 08:00")
    listed = lambda: svc.shared_plan.view()["routines"][0]  # noqa: E731
    assert (listed()["title"], listed()["text"]) == ("Morning look", LONG)
    for label in (LONG[:59] + "…", "Morning look"):  # before and since it has a name
        svc.timeline("main").add(
            {
                "type": "assistant",
                "final": True,
                "source": "background",
                "about": "Routine: " + label,
                "text": "All quiet.",
            }
        )
    assert {r["title"] for r in svc.tasks.view()["done"]} == {"Morning look"}
    ask("routine_change", id=rid, title="Early view")
    assert (listed()["title"], listed()["text"]) == ("Early view", LONG)
    assert "Early view" in {r["title"] for r in svc.tasks.view()["done"]}
    ask("routine_change", id=rid, title="")
    assert listed()["title"] == "Morning look"


def test_a_run_without_a_word_is_no_entry_and_a_failed_one_names_its_goal(world):
    svc, _ = world
    svc.app.goals.create("Garden", "", ["Plan"])
    for status in ("success", "failure"):
        svc.timeline("main").add(
            {
                "type": "assistant",
                "final": True,
                "source": "background",
                "about": "Working on your goal: Garden",
                "text": f"Task finished with status: {status}",
            }
        )
    rows = svc.tasks.view()["done"]
    assert [(r["title"], r["goal"], r["state"]) for r in rows] == [("Garden", "Garden", "failed")]


def test_no_idea_repeats_a_goal_or_a_routine(world):
    svc, _ = world
    svc.app.goals.create("Compare bike lights", "", ["Look"])
    svc.create_reminder("Check the weather for the ride", repeat="daily 07:00", kind="task")
    offered = [IDEA, {"title": "Weather check for the ride"}, {"title": "Sort the photos"}]
    assert [i["title"] for i in svc.rooms.fresh(offered)] == ["Sort the photos"]


def test_a_saved_post_outlives_the_feed(world):
    svc, ask = world
    key = ask("post_save", title="Rain", body="Take a coat", area="planning", on=True)
    assert [p["title"] for p in svc.rooms.view()["posts"]] == ["Rain"]
    ask("post_save", id=key, on=False)
    assert svc.rooms.view()["posts"] == []
    ask("post_save", 400, title="", body="x", on=True)


async def test_devices_hear_of_a_change_once(world, monkeypatch):
    svc, _ = world
    pushed: list[int] = []

    async def push() -> bool:
        pushed.append(1)
        return True

    monkeypatch.setattr(svc.hub.docs, "push_plan", push)
    queue = svc.bus.subscribe()
    await svc.rooms.announce()
    await svc.rooms.announce()
    svc.app.goals.create("Sail", "", ["Knots"])
    await svc.rooms.announce()
    kinds = []
    while not queue.empty():
        kinds.append(queue.get_nowait()["kind"])
    assert len(pushed) == 2 and kinds == ["rooms", "rooms"]


def test_an_event_routine_is_paused_named_and_resumed_from_a_device(world):
    svc, ask = world
    mail = svc.app.triggers.create("watch", "My own words", thread="main")
    ask("trigger_change", id=mail.id, paused=True)
    (row,) = svc.rooms.view()["triggers"]["items"]
    assert (row["status"], row["title"], row["text"]) == ("paused", "", "My own words")
    ask("trigger_run", 400, id=mail.id)  # a paused one does not run
    ask("trigger_change", id=mail.id, title="Post", paused=False)
    (row,) = svc.rooms.view()["triggers"]["items"]
    assert (row["status"], row["title"], row["text"]) == ("active", "Post", "My own words")
    ask("trigger_delete", id=mail.id)
    assert svc.rooms.view()["triggers"]["items"] == []


def test_one_level_for_every_device(world):
    svc, ask = world
    assert svc.shared_plan.view()["safety_level"] == "balanced"
    ask("safety_level_set", level="independent")
    assert svc.settings.sentinel.mode == "auto"
    assert svc.shared_plan.view()["safety_level"] == "independent"
    settings = ask.client.get("/api/settings", headers=ask.web).json()
    assert settings["sentinel"]["mode"] == "auto"
    ask("safety_level_set", expect=400, level="unattended")
    ask.client.put("/api/settings", json={"sentinel_mode": "unattended_local"}, headers=ask.web)
    assert svc.settings.sentinel.mode == "auto"
    # without a sign-in nobody changes it
    change = {"op": "safety_level_set", "level": "cautious"}
    assert ask.client.post("/models/v1/plan", json=change).status_code == 401
    assert ask.client.put("/api/settings", json={"sentinel_mode": "strict"}).status_code == 401


async def test_a_routine_goes_on_while_a_step_waits(settings: Settings):
    llm = MockLLM(
        [
            LLMResponse(tool_calls=[call("shell", command="echo tidy")]),
            LLMResponse(content="The rest is done, one step is waiting."),
            LLMResponse(content="Now that is done as well."),
        ]
    )
    svc = MuseService(settings, llm=llm)
    svc.send("main", "Tidy up", source="routine", label="Tidy up")
    async with asyncio.timeout(20):
        while svc.threads["main"].busy or len(llm.calls) < 2:
            await asyncio.sleep(0.02)
        [card] = svc.tasks.view()["waiting"]
        assert (card["covers"], card["kind_of_step"]) == ("task", "command")
        assert card["timeout"] >= 3600
        svc.shared_plan.apply({"op": "approval_decide", "id": card["id"], "approved": True})
        while len(llm.calls) < 3 or svc.threads["main"].busy:
            await asyncio.sleep(0.02)
    heard = json.dumps([m.content for m in llm.calls[2]["messages"]], ensure_ascii=False)
    assert "tidy" in heard
    texts = [e["text"] for e in svc.timeline("main").events if e["type"] == "assistant"]
    assert texts[-1] == "Now that is done as well."


def test_a_phone_begins_the_first_conversation_and_picks_the_name(world):
    svc, ask = world
    rooms = lambda: ask.client.get("/models/v1/rooms", headers=ask.device).json()  # noqa: E731
    before = rooms()
    assert before["firstrun"]["phase"] == "none"
    ask("firstrun_pick", 410, name="Wren")  # nothing to choose yet
    ask("firstrun_start", lang="de-DE")
    after = rooms()
    assert (after["firstrun"]["phase"], after["firstrun"]["opening"]) == ("ask_user_name", "user")
    assert after["stamp"] != before["stamp"]  # the phone looks again
    assert svc.firstrun.state.lang == "de"

    svc.update_profile({"user_name": "Kim"})  # a name that is known is not asked for
    state = rooms()["firstrun"]
    assert state["phase"] == "ask_agent_name" and len(state["chips"]) == 2
    ask("firstrun_pick", 400, name="  ")
    ask("firstrun_pick", name=" Wren ")
    assert svc.profile.name == "Wren" and rooms()["firstrun"]["phase"] == "named"
    ask("firstrun_pick", 410, name="Juno")


def test_a_phone_with_both_names_known_hears_no_question_for_one(world):
    svc, ask = world
    svc.update_profile({"user_name": "Kim", "name": "Wren"})
    ask("firstrun_start", lang="fr")
    state = ask.client.get("/models/v1/rooms", headers=ask.device).json()["firstrun"]
    assert (state["phase"], state["opening"]) == ("done", "none")

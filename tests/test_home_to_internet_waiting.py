"""Work in the background whose model at home is away: it waits, once, and is not lost."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
from tenacity import wait_none

from nanomuse.schema import RiskLevel, Role, ToolResult
from nanomuse.server.failures import passes
from nanomuse.server.outbox import DeliveryOutbox
from nanomuse.server.service import MuseService
from nanomuse.tools.base import BaseTool
from tests.test_home_to_internet import HOME, HOME_TOO, NET, host
from tests.test_home_to_internet_chat import Talking, call, svc, upstream  # noqa: F401

# ruff: noqa: F811


RUN_IDEAS = MuseService._run_ideas  # the real one, before conftest puts a stand-in there


@pytest.fixture
def home(svc: MuseService, upstream: Talking) -> MuseService:
    svc.roles.choose("background", "home", "h1")
    upstream.down[host(HOME)] = 0
    return svc


def routine(svc: MuseService, ago: timedelta, repeat: str = "", **more: Any) -> str:
    """One that was due ``ago``."""
    at = datetime.now().astimezone()
    item = svc.create_reminder(
        "look at the news",
        at="" if repeat else (at + timedelta(hours=1)).isoformat(),
        repeat=repeat,
        kind="task",
        **more,
    )
    due(svc, item.id, at - ago)
    return item.id


def due(svc: MuseService, item: str, at: datetime) -> None:
    store = svc.app.reminders
    stamp = at.astimezone(UTC).isoformat(timespec="seconds")
    store._conn.execute("UPDATE reminders SET next_at = ? WHERE id = ?", (stamp, item))
    store._conn.commit()


async def work(svc: MuseService) -> None:
    for thread in list(svc.threads.values()):
        while thread.worker is not None and not thread.worker.done():
            await asyncio.wait({thread.worker})
        await asyncio.sleep(0)


async def bring(svc: MuseService) -> None:
    svc._hold_until = 0.0
    svc.roles._failed.clear()
    await svc._bring_held()
    await work(svc)


def said(svc: MuseService, chat: str = "main") -> list[tuple[str, str]]:
    return [
        (e["type"], e.get("code") or e["text"])
        for e in svc.threads[chat].timeline.events
        if e["type"] in ("notice", "assistant")
    ]


LABEL = ("notice", "Routine: look at the news")


async def test_a_routine_waits_and_runs_when_the_model_is_back(
    home: MuseService,
    upstream: Talking,
) -> None:
    item = routine(home, timedelta(hours=3))
    home._run_due_reminders()
    await work(home)
    assert said(home) == [LABEL, ("notice", "waits_home")]
    assert home.app.reminders.get(item).fired == 0
    assert home.threads["main"].agent.messages == []  # it got nowhere and leaves no trace
    home._run_due_reminders()  # still due: that is no second one
    # the server answers, the model does not: tried again, not said again
    upstream.down[host(HOME)] = 200
    looks = home.roles.client

    def half_awake(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if request.method == "GET" else 503, json={})

    home.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(half_awake))
    await bring(home)
    assert home._hold_pause == 120.0 and said(home) == [LABEL, ("notice", "waits_home")]
    assert len(home.deliveries.held()) == 1
    home.roles._client = looks
    await bring(home)
    assert said(home)[2:] == [LABEL, ("assistant", "from h1")]
    assert home.app.reminders.get(item).fired == 1 and home.deliveries.pending() == []
    asked = str(upstream.heard[-1]["messages"][-1]["content"])
    assert "This was planned for" in asked and "look at the news" in asked
    assert host(NET) not in upstream.asked


async def test_nothing_is_tried_while_the_server_is_away(
    home: MuseService,
    upstream: Talking,
) -> None:
    routine(home, timedelta())
    home._run_due_reminders()
    await work(home)
    upstream.drop()
    await bring(home)
    assert upstream.drop() == [host(HOME)]  # the look, and no run
    assert len(said(home)) == 2


async def test_on_time_it_hears_nothing_of_a_plan(
    home: MuseService,
    upstream: Talking,
) -> None:
    upstream.down.clear()
    routine(home, timedelta(minutes=1))
    home._run_due_reminders()
    await work(home)
    assert "planned for" not in str(upstream.heard[-1]["messages"][-1]["content"])


async def test_allowed_it_runs_at_once_on_the_internet(
    home: MuseService,
    upstream: Talking,
) -> None:
    routine(home, timedelta())
    home._run_due_reminders()
    await work(home)
    assert host(NET) not in upstream.asked and home._hold_until > 0
    home.roles.allow_internet(True)
    assert home._hold_until == 0 and home._wake.is_set()
    await home._bring_held()
    await work(home)
    assert said(home)[-1] == ("assistant", "from from-file")


async def test_of_a_daily_one_only_the_latest_is_done(
    home: MuseService,
    upstream: Talking,
) -> None:
    now = datetime.now().astimezone()
    at = now - timedelta(minutes=30)
    item = routine(home, timedelta(), repeat=f"daily {at:%H:%M}")
    due(home, item, at - timedelta(days=3))
    home._run_due_reminders()
    await work(home)
    for _ in range(3):  # the days go by
        home._run_due_reminders()
    assert len(home.deliveries.pending()) == 1
    upstream.down.clear()
    await bring(home)
    home._run_due_reminders()
    await work(home)
    assert [s for s in said(home) if s[0] == "assistant"] == [("assistant", "from h1")]
    assert f"planned for {at:%A, %Y-%m-%d %H:%M}" in str(upstream.heard[-1]["messages"])
    after = home.app.reminders.get(item)
    assert after.fired == 1 and datetime.fromisoformat(after.next_at) > now


async def test_it_waits_across_a_restart(
    home: MuseService,
    upstream: Talking,
) -> None:
    routine(home, timedelta())
    home._run_due_reminders()
    await work(home)
    client, home.roles._client = home.roles._client, None
    home.threads["main"].timeline.flush_sync()
    again = MuseService(home.settings)
    again.app.memory = None
    again.roles._client = client
    again._active_deliveries.clear()
    again._recover_deliveries()
    again._put_times_right()
    await work(again)
    assert said(again) == [LABEL, ("notice", "waits_home")]  # not begun before it can be
    await bring(again)
    assert len(said(again)) == 2
    assert [r["held"] for r in again.tasks.view()["planned"] if r["state"] == "queued"] == [True]


@pytest.mark.parametrize(
    ("status", "says"), [(400, "maximum context length"), (413, ""), (404, "no such model")]
)
async def test_what_is_refused_is_reported_and_over(
    home: MuseService,
    upstream: Talking,
    status: int,
    says: str,
) -> None:
    upstream.down[host(HOME)], upstream.says = status, says
    item = routine(home, timedelta())
    home._run_due_reminders()
    await work(home)
    assert said(home) == [LABEL, ("notice", "home_only")]
    assert home.deliveries.pending() == [] and home.app.reminders.get(item).fired == 1
    assert host(NET) not in upstream.asked


class Send(BaseTool):
    name: str = "send_it"
    description: str = "sends"
    parameters: dict[str, Any] = {"type": "object", "properties": {"to": {"type": "string"}}}
    risk: RiskLevel = RiskLevel.SENSITIVE
    sent: list[str] = []

    async def execute(self, **args: Any) -> ToolResult:
        self.sent.append(str(args.get("to")))
        return ToolResult(output="sent")


async def begun(
    svc: MuseService, upstream: Talking, chat: str = "main", answered: bool = True
) -> Send:
    """A routine whose model goes away after a step that needs a yes. ``answered``: the step was
    agreed to and done before that; else its card is still open."""
    tool = Send()
    svc.threads[chat].agent.tools.add(tool)
    svc.app.sentinel.settings.mode = "auto"
    del upstream.down[host(HOME)]
    upstream.turns = [call("send_it", to="anna")]

    async def once(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and not upstream.turns:
            await until(lambda: cards(svc, chat))
            if answered:
                svc.ui.resolve_approval(cards(svc, chat)[0]["id"], True)
                await until(lambda: tool.sent)
            upstream.down[host(HOME)] = 0  # and then it is gone
        return upstream(request)

    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(once))
    svc.create_reminder("send it", at="", repeat="daily 00:00", kind="task", thread=chat)
    item = svc.app.reminders.list("active")[0]
    due(svc, item.id, datetime.now().astimezone())
    svc._run_due_reminders()
    await work(svc)
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    assert svc.deliveries.held()[0].held == "begun"
    assert said(svc, chat)[-1] == ("notice", "waits_home")
    return tool


def cards(svc: MuseService, chat: str = "main", status: str = "pending") -> list[dict[str, Any]]:
    events = svc.threads[chat].timeline.events
    return [e for e in events if e["type"] == "approval" and e["status"] == status]


async def until(what: Callable[[], Any]) -> None:
    async with asyncio.timeout(10):
        while not what():
            await asyncio.sleep(0.01)


def heard(svc: MuseService) -> str:
    """What the model reads of the step, in the place of its result."""
    return next(str(m.content) for m in svc.threads["main"].agent.messages if m.role == Role.TOOL)


async def back(svc: MuseService, upstream: Talking) -> None:
    """The model is there again, and makes the same step once more."""
    upstream.down.clear()
    upstream.turns = [call("send_it", to="anna")]
    await bring(svc)
    assert svc.deliveries.pending() == []


async def test_what_was_sent_is_not_sent_again_unasked(
    home: MuseService,
    upstream: Talking,
) -> None:
    tool = await begun(home, upstream)
    assert tool.sent == ["anna"] and heard(home) == "sent"
    await back(home, upstream)
    # the model knows what it did before, and doing it again is a question that says so
    assert any(m.get("content") == "sent" for m in upstream.heard[-1]["messages"][:-1])
    await until(lambda: cards(home))
    assert "already ran" in " ".join(cards(home)[0]["warnings"]) and tool.sent == ["anna"]


async def test_an_open_card_stays_the_only_one(
    home: MuseService,
    upstream: Talking,
) -> None:
    tool = await begun(home, upstream, answered=False)
    card = cards(home)[0]["id"]
    await back(home, upstream)
    await asyncio.sleep(0.05)
    assert [c["id"] for c in cards(home)] == [card] and tool.sent == []
    told = [str(m["content"]) for m in upstream.heard[-1]["messages"] if m["role"] == "tool"]
    assert len(told) == 2 and all("waits for the person's yes" in t for t in told)
    home.ui.resolve_approval(card, True)
    await until(lambda: said(home)[-1] == ("assistant", "from h1") and len(upstream.heard) == 4)
    assert tool.sent == ["anna"] and cards(home) == []
    assert "has been carried out now" in str(upstream.heard[-1]["messages"][-1]["content"])


async def test_agreed_to_while_the_model_was_away(
    home: MuseService,
    upstream: Talking,
) -> None:
    tool = await begun(home, upstream, answered=False)
    upstream.drop()
    before = said(home)
    home.ui.resolve_approval(cards(home)[0]["id"], True)
    await until(lambda: heard(home) == "sent")
    await work(home)
    assert tool.sent == ["anna"] and upstream.drop() == [] and said(home) == before
    await back(home, upstream)
    await until(lambda: cards(home))
    assert "already ran" in " ".join(cards(home)[0]["warnings"])
    home.ui.resolve_approval(cards(home)[0]["id"], False)
    await until(lambda: not cards(home))
    assert tool.sent == ["anna"]


async def test_declined_while_the_model_was_away(
    home: MuseService,
    upstream: Talking,
) -> None:
    tool = await begun(home, upstream, answered=False)
    home.ui.resolve_approval(cards(home)[0]["id"], False)
    await until(lambda: "declined" in heard(home))
    await back(home, upstream)
    await asyncio.sleep(0.05)
    assert cards(home) == [] and tool.sent == []
    assert "already said no" in str(upstream.heard[-1]["messages"][-1]["content"])


@pytest.mark.parametrize("seen", [True, False])
async def test_called_off_with_its_card_open(
    home: MuseService,
    upstream: Talking,
    seen: bool,
) -> None:
    """The card goes with the work, and a yes that is quicker than that does nothing."""
    tool = await begun(home, upstream, answered=False)
    card = cards(home)[0]["id"]
    home.cancel_reminder(home.deliveries.held()[0].source_id)
    if seen:
        home._look_at_held()
        assert cards(home) == [] and cards(home, status="expired")[0]["id"] == card
        await until(lambda: card not in home.ui.pending_approvals)
    else:
        home.ui.resolve_approval(card, True)
        await until(lambda: "called off" in heard(home))
        home._look_at_held()
    assert home.deliveries.pending() == [] and tool.sent == []


async def test_an_open_card_over_a_restart(
    home: MuseService,
    upstream: Talking,
) -> None:
    await begun(home, upstream, answered=False)
    home.threads["main"].timeline.flush_sync()
    again = MuseService(home.settings)
    again.app.memory = None
    again.roles._client = home.roles._client  # the address is still served by the first
    again._active_deliveries.clear()
    tool = Send()
    again.threads["main"].agent.tools.add(tool)
    assert cards(again) == [] and len(cards(again, status="expired")) == 1
    assert "went away unanswered" in heard(again)
    await back(again, upstream)
    await until(lambda: cards(again))
    assert len(cards(again)) == 1 and cards(again)[0]["warnings"] == []
    again.ui.resolve_approval(cards(again)[0]["id"], True)
    await until(lambda: tool.sent)
    await work(again)
    assert tool.sent == ["anna"] and cards(again) == []


async def test_stop_ends_the_second_attempt_for_good(
    home: MuseService,
    upstream: Talking,
) -> None:
    tool = await begun(home, upstream)
    upstream.down.clear()
    go = asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            go.set()
            await asyncio.sleep(30)
        return upstream(request)

    home.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    home._hold_until = 0.0
    home.roles._failed.clear()
    await home._bring_held()
    await go.wait()
    home.stop_thread("main")
    await work(home)
    assert home.deliveries.pending() == [] and tool.sent == ["anna"]


async def test_run_now_looks_at_once(
    home: MuseService,
    upstream: Talking,
) -> None:
    item = routine(home, timedelta())
    home._run_due_reminders()
    await work(home)
    until_then = home._hold_until
    home._run_due_reminders()
    assert home._hold_until == until_then > 0  # the clock itself does not press the button
    home.fire_reminder(item)
    assert home._hold_until == 0 and home._wake.is_set() and len(home.deliveries.pending()) == 1


@pytest.mark.parametrize("how", ["delete", "clear"])
async def test_with_its_chat_goes_what_was_begun_there(
    home: MuseService,
    upstream: Talking,
    how: str,
) -> None:
    side = home.create_thread("Side")
    await begun(home, upstream, side.id)
    assert home.deliveries.held()[0].held == "begun"
    assert home.delete_thread(side.id) if how == "delete" else home.clear_thread(side.id)
    assert home.deliveries.pending() == []


async def test_what_had_not_begun_comes_in_the_main_chat(
    home: MuseService,
    upstream: Talking,
) -> None:
    side = home.create_thread("Side")
    routine(home, timedelta(), thread=side.id)
    home._run_due_reminders()
    await work(home)
    assert home.delete_thread(side.id) and len(home.deliveries.held()) == 1
    upstream.down.clear()
    await bring(home)
    assert said(home)[-1] == ("assistant", "from h1")


@pytest.mark.parametrize("how", ["cancel", "pause", "move"])
async def test_called_off_while_it_waited(
    home: MuseService,
    upstream: Talking,
    how: str,
) -> None:
    item = routine(home, timedelta())
    home._run_due_reminders()
    await work(home)
    if how == "cancel":
        home.cancel_reminder(item)
    elif how == "pause":
        store = home.app.reminders
        store._conn.execute("UPDATE reminders SET status = 'paused' WHERE id = ?", (item,))
    else:
        due(home, item, datetime.now().astimezone() + timedelta(hours=2))
    upstream.down.clear()
    await bring(home)
    assert len(said(home)) == 2 and home.deliveries.pending() == []
    if how == "move":
        assert home.app.reminders.get(item).fired == 0  # its new time still comes


async def test_a_goal_waits_as_one_step(
    home: MuseService,
    upstream: Talking,
) -> None:
    goals = [home.app.goals.create(t, steps=["one"]) for t in ("Garden", "Boat")]
    home.advance_goal(goals[0].id)
    await work(home)
    assert said(home)[-1] == ("notice", "waits_home")
    home.profile.proactivity = "default"
    home.profile.quiet_hours = ""
    home.next_goal_pass_at = None
    home._run_goal_pass()
    home.advance_goal(goals[0].id)
    assert len(home.deliveries.pending()) == 1
    upstream.down.clear()
    await bring(home)
    assert home.deliveries.pending() == [] and said(home)[-1] == ("assistant", "from h1")


async def test_a_reminder_comes_on_time_all_the_same(
    home: MuseService,
    upstream: Talking,
) -> None:
    at = datetime.now().astimezone() + timedelta(hours=1)
    item = home.create_reminder("take the pill", at=at.isoformat())
    due(home, item.id, datetime.now())
    home._run_due_reminders()
    await work(home)
    assert ("assistant", "take the pill") in said(home)
    assert home.deliveries.pending() == [] and host(NET) not in upstream.asked


async def test_from_the_internet_it_is_as_before(
    svc: MuseService,
    upstream: Talking,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Background on the internet, the stand-in at home; both away: reported and over."""
    monkeypatch.setattr("nanomuse.llm.openai_chat.wait_with_retry_after", lambda **_: wait_none())
    svc.roles.choose("background", "net", "n1")
    svc.roles.choose_standin("home2", "k1")
    upstream.down = {host(NET): 503, host(HOME_TOO): 503}
    item = routine(svc, timedelta())
    svc._run_due_reminders()
    await work(svc)
    assert said(svc) == [LABEL, ("notice", "provider")]
    assert svc.deliveries.pending() == [] and svc.app.reminders.get(item).fired == 1


async def test_ideas_are_tried_again_within_the_day(
    home: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def away(*_: Any, **__: Any) -> Any:
        raise openai.APIConnectionError(request=httpx.Request("POST", HOME))

    monkeypatch.setattr(home, "refresh_ideas", away)
    before = home.cached_ideas()["generated_at"]
    await RUN_IDEAS(home)
    assert home.cached_ideas()["generated_at"] == before
    assert home._ideas_failed_at is not None and not home.ideas_due()


def test_which_failures_pass() -> None:
    request = httpx.Request("POST", HOME)

    def answered(status: int, message: str = "") -> BaseException:
        kinds = {400: openai.BadRequestError, 429: openai.RateLimitError}
        kind = kinds.get(
            status, openai.InternalServerError if status >= 500 else openai.APIStatusError
        )
        body = {"error": {"message": message}}
        return kind(message, response=httpx.Response(status, request=request), body=body)

    assert passes(openai.APIConnectionError(request=request)) and passes(TimeoutError())
    assert [passes(answered(s)) for s in (503, 500, 429, 413, 400, 422)] == [True] * 3 + [False] * 3
    assert not passes(answered(500, "the request exceeds the available context size"))
    assert not passes(ValueError("no"))


def test_a_store_from_before_gets_the_new_column(tmp_path: Path) -> None:
    path = tmp_path / "outbox.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE scheduled_deliveries (id TEXT PRIMARY KEY, source_key TEXT NOT NULL UNIQUE,"
        " kind TEXT NOT NULL, source_id TEXT NOT NULL, occurrence TEXT NOT NULL, thread TEXT NOT"
        " NULL, text TEXT NOT NULL, label TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',"
        " finalized INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, completed_at TEXT NOT"
        " NULL DEFAULT '')"
    )
    old.execute(
        "INSERT INTO scheduled_deliveries (id,source_key,kind,source_id,occurrence,thread,text,"
        "label,created_at) VALUES ('d','k','goal','g','o','main','t','l','2026-01-01')"
    )
    old.commit()
    old.close()
    for _ in range(2):
        store = DeliveryOutbox(path)
        assert [d.id for d in store.pending()] == ["d"]
        store.close()
    store = DeliveryOutbox(path)
    store.hold("d", False)
    assert store.held()[0].held == "waits"
    store.hold("d", True)
    store.hold("d", False)
    assert store.held()[0].held == "begun"
    assert json.dumps(store.get("d").created_at) == '"2026-01-01"'
    store.close()

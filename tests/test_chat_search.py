"""The search through the chats, what is locked on a phone, and old tool results cut short."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nanomuse.agent.context import SHORT, trimmed
from nanomuse.channels.base import InboundMessage
from nanomuse.channels.manager import ChannelManager
from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import Function, LLMResponse, Message, Role, ToolCall
from nanomuse.server.api import create_app
from nanomuse.server.service import MuseService, Thread
from nanomuse.tools.chats_tool import Said, excerpt, matches

KEY = "sk-abcdefg"


def turn(n: int, result: str = "", words: str = "") -> list[Message]:
    asked = Message.user(words or f"question {n}")
    asked.meta.update(turn_start=True, user_request=True, request_id=f"r{n}")
    if not result:
        return [asked, Message.assistant(f"answer {n}")]
    call = ToolCall(id=f"call{n}", function=Function(name="web_fetch", arguments="{}"))
    return [
        asked,
        Message.assistant("", tool_calls=[call]),
        Message.tool(result, f"call{n}", "web_fetch"),
        Message.assistant(f"answer {n}"),
    ]


LONG = "start " + "x" * 9000 + " end"


# ------------------------------------------------------------------ shortened results
def test_long_results_are_cut_except_in_the_last_two_turns() -> None:
    history = [m for n in range(10) for m in turn(n, LONG)]
    seen = trimmed(history, 80)
    results = [m.content or "" for m in seen if m.role == Role.TOOL]
    assert [len(r) < 1200 for r in results] == [True] * 8 + [False] * 2
    assert results[0].startswith("start ") and results[0].endswith(" end")
    assert "action=read id=call0 gives the rest" in results[0]
    assert all(m.content == LONG for m in history if m.role == Role.TOOL), "the chat is as it was"


def test_short_results_and_what_people_wrote_stay() -> None:
    history = [m for n in range(10) for m in turn(n, "y" * 2 * SHORT, words="long words " * 900)]
    assert trimmed(history, 80) == history


def test_the_cut_moves_in_steps_so_a_provider_can_go_on() -> None:
    history = [m for n in range(60) for m in turn(n, LONG)]
    moved, before = 0, trimmed(history[:100], 80)
    for end in range(101, 200):
        now = trimmed(history[:end], 80)
        moved += now[: len(before)] != before
        before = now
    assert moved == 4, "once in twenty messages"


# ------------------------------------------------------------------ words
def test_all_words_count_before_some() -> None:
    def said(text: str) -> Said:
        return Said(text, "user", text)

    both, one = said("the blue Hotelzimmer in Ulm"), said("a hotel")
    assert matches([one, both], "HOTEL ulm") == [both]
    assert matches([one], "hotel ulm") == [one]
    assert matches([one], "boat") == matches([one], " ") == []
    words = excerpt("a " * 300 + "find\n me" + " b" * 300, "FIND")
    assert "find me" in words and words[0] == words[-1] == "…" and "\n" not in words


# ------------------------------------------------------------------ the server
@pytest.fixture
def svc(settings: Settings) -> MuseService:
    return MuseService(settings, llm=MockLLM([]))


def say(thread: Thread, text: str, who: str = "user", **more: Any) -> str:
    return str(thread.timeline.add({"type": who, "text": text, **more})["id"])


def synced(svc: MuseService, thread: Thread, cid: str) -> None:
    svc.sync.state["cids"][thread.id] = cid


class Relay:
    """The account's devices and live sign-ins, as the hub names them."""

    def __init__(self, svc: MuseService, monkeypatch: pytest.MonkeyPatch) -> None:
        self.phones: list[str] = []
        self.seen: dict[str, float] = {}
        self.keys = ["sk-server0", KEY]
        self.fails = False
        online = SimpleNamespace(connected=SimpleNamespace(is_set=lambda: True))
        monkeypatch.setattr(svc.hub, "client", online)
        monkeypatch.setattr(svc.hub, "key_prefix", lambda _n: "sk-server0")
        monkeypatch.setattr(svc.hub, "others", self.others)
        monkeypatch.setattr(svc.hub, "sessions", self.sessions)

    def others(self) -> list[dict[str, Any]]:
        return [
            {"id": p, "kind": "phone", "name": f"{p} of Kim", "last_seen": self.seen.get(p, 0)}
            for p in self.phones
        ]

    async def sessions(self) -> list[dict[str, Any]]:
        if self.fails:
            raise OSError("no relay")
        return [{"prefix": key} for key in self.keys]  # with the server's own


def lock(svc: MuseService, *chats: str, phone: str = "phone", key: str = KEY) -> None:
    svc.shared_plan.apply({"op": "locks", "phone": phone, "sign_in": key, "chats": list(chats)})


async def found(svc: MuseService, query: str) -> list[str]:
    return [hit["thread"] for hit in (await svc.chat_search.chats(query))["hits"]]


async def test_the_person_finds_a_chat_by_what_was_said(svc: MuseService) -> None:
    main, side = svc.threads["main"], svc.create_thread("Holiday in Ulm")
    say(main, "the boat costs 40 euros", "assistant", ts="2027-01-01T10:00:00+01:00")
    newest = say(main, "and the other boat?", ts="2027-01-02T10:00:00+01:00")
    say(main, "a diary boat", stays_here=True)
    say(main, "half a boat", "assistant", quiet=True)
    say(side, "no water there", ts="2026-12-01T10:00:00+01:00")
    answer = TestClient(create_app(svc.settings, svc)).get(
        "/api/search", params={"q": "BOAT"}, headers={"Authorization": f"Bearer {svc.token}"}
    )
    (hit,) = answer.json()["hits"]
    assert hit["event"] == newest and hit["excerpt"] == "and the other boat?"
    assert await found(svc, "water") == [side.id]
    assert await found(svc, "diary") == await found(svc, "half") == await found(svc, "") == []
    svc.delete_thread(side.id)
    assert await found(svc, "water") == []


async def test_what_the_page_dropped_long_ago_is_found(svc: MuseService) -> None:
    main = svc.threads["main"]
    main.timeline.max_events = 4
    for n in range(4):
        main.agent.messages += turn(n, words="the green door" if n == 0 else "")
        say(main, "the green door" if n == 0 else f"question {n}")
        say(main, f"answer {n}", "assistant")
    (hit,) = (await svc.chat_search.chats("green door"))["hits"]
    assert hit["event"] == "" and hit["excerpt"] == "the green door"
    assert await found(svc, "question 3") == ["main"]


async def test_a_lock_on_any_phone_counts_until_it_is_taken_off(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    relay = Relay(svc, monkeypatch)
    relay.phones = ["phone", "tablet"]
    side = svc.create_thread("Side")
    synced(svc, side, "c1")
    say(side, "a secret boat")
    say(svc.threads["main"], "a boat")
    lock(svc, "c1")
    lock(svc, phone="tablet", key="sk-tablet0")
    relay.keys.append("sk-tablet0")
    answer = await svc.chat_search.chats("boat")
    assert [h["thread"] for h in answer["hits"]] == ["main"] and answer["locked"] == 1
    assert "secret" not in str(answer)
    # kept over a restart
    again = type(svc.chat_locks)(svc)
    assert (await again.look()).threads == {side.id}
    lock(svc)
    assert side.id in await found(svc, "boat")


async def test_a_phone_that_said_nothing_may_have_locked_any(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    relay = Relay(svc, monkeypatch)
    relay.phones = ["phone", "old"]
    side, here = svc.create_thread("Side"), svc.create_thread("Only here")
    synced(svc, side, "c1")
    say(side, "a boat")
    say(here, "a boat")
    lock(svc)
    answer = await svc.chat_search.chats("boat")
    assert [h["thread"] for h in answer["hits"]] == [here.id], "one that no phone has"
    assert answer["silent"] == ["old of Kim"]
    relay.phones.remove("old")
    assert set(await found(svc, "boat")) == {side.id, here.id}


async def test_a_phone_that_was_signed_out_locks_nothing_any_more(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    relay = Relay(svc, monkeypatch)
    relay.phones = ["phone", "lost"]
    side = svc.create_thread("Side")
    synced(svc, side, "c1")
    say(side, "a boat")
    lock(svc)
    lock(svc, "c1", phone="lost", key="sk-lost000")
    relay.fails = True
    assert await found(svc, "boat") == [], "not known: the lock stands"
    relay.fails = False
    relay.keys.append("sk-lost000")
    assert await found(svc, "boat") == []
    relay.keys.remove("sk-lost000")
    svc.chat_locks._asked = 0.0
    assert await found(svc, "boat") == [side.id], "it is no unknown phone either"
    relay.seen["lost"] = time.time() + 5
    assert await found(svc, "boat") == [], "signed in again, and has not said what is locked"
    relay.seen.clear()
    assert await found(svc, "boat") == [], "until it does"
    lock(svc, phone="lost", key=KEY)
    assert await found(svc, "boat") == [side.id]


async def test_a_list_of_sign_ins_without_the_server_itself_says_nothing(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    relay = Relay(svc, monkeypatch)
    side = svc.create_thread("Side")
    synced(svc, side, "c1")
    say(side, "a boat")
    lock(svc, "c1")
    relay.keys.clear()
    assert await found(svc, "boat") == []


async def test_where_anyone_may_write_no_other_chat_is_searched(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = ChannelManager(svc)
    say(svc.threads["main"], "a boat")
    allowed = ["*"]
    monkeypatch.setattr(manager.store, "config", lambda _n: SimpleNamespace(allow_from=allowed))
    there = manager._thread_for(InboundMessage(channel="telegram", chat_id="7", sender_id="7"))
    assert "a boat" not in (await puck(svc, thread=there, action="search", query="boat")).output
    allowed[:] = ["7"]
    assert "a boat" in (await puck(svc, thread=there, action="search", query="boat")).output


@pytest.mark.parametrize("body", [{}, {"phone": "p", "chats": []}, {"phone": "p", "sign_in": KEY}])
def test_half_a_report_of_locks_is_refused(svc: MuseService, body: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="locks needs"):
        svc.shared_plan.apply({"op": "locks", **body})


# ------------------------------------------------------------------ for Puck
def call(**args: Any) -> ToolCall:
    import json

    return ToolCall(function=Function(name="chats", arguments=json.dumps(args)))


async def puck(svc: MuseService, run: str = "person", thread: str = "main", **args: Any) -> Any:
    """Asked with the very words that are searched for, which must not find the question."""
    say(svc.threads[thread], f"what was it with {args.get('query')}?")
    sentinel = svc.app.sentinel
    token = sentinel.begin_task("x", conversation=thread, run=run)
    try:
        tool = svc.app.tools.get("chats")
        assert tool is not None
        return await sentinel.guard(call(**args), tool)
    finally:
        sentinel.end_task(token)


async def test_puck_gets_a_shortened_result_back_and_is_not_asked_for_it(svc: MuseService) -> None:
    main = svc.threads["main"]
    main.agent.messages = [m for n in range(10) for m in turn(n, LONG + str(n))]
    shown = main.agent.context_messages()
    assert "id=call3 gives the rest" in str([m.content for m in shown])
    for run in ("person", "goal"):
        result = await puck(svc, run, action="read", id="call3")
        assert LONG + "3" in result.output
    assert not svc.app.sentinel.tainted_for("main"), "it stood in this chat already"
    assert not (await puck(svc, action="read", id="call99")).ok


async def test_what_comes_from_another_chat_counts_as_private(svc: MuseService) -> None:
    side = svc.create_thread("Side")
    svc.threads["main"].agent.messages = turn(1, "a result with a boat")
    first = say(side, "how much is the boat", ts="2026-12-01T10:00:00+01:00")
    say(side, "40 euros", "assistant", ts="2026-12-01T10:01:00+01:00")
    result = await puck(svc, action="search", query="boat")
    assert f"[{first}] Side · 2026-12-01 10:00 · user" in result.output
    assert "call1" in result.output, "the results of this chat are in it"
    assert svc.app.sentinel.tainted_for("main")
    whole = await puck(svc, action="read", id=first)
    assert "40 euros" in whole.output


@pytest.mark.parametrize("run", ["goal", "schedule", "feed", "trigger"])
async def test_a_run_nobody_started_stays_in_its_chat(svc: MuseService, run: str) -> None:
    side = svc.create_thread("Side")
    theirs = say(side, "a boat")
    say(svc.threads["main"], "my own boat")
    result = await puck(svc, run, action="search", query="boat")
    assert "my own boat" in result.output and "Side" not in result.output
    assert not (await puck(svc, run, action="read", id=theirs)).ok


async def test_puck_finds_its_way_in_a_locked_chat_and_not_into_one(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    relay = Relay(svc, monkeypatch)
    relay.phones = ["phone"]
    side = svc.create_thread("Side")
    synced(svc, side, "c1")
    secret = say(side, "a secret boat")
    lock(svc, "c1")
    result = await puck(svc, action="search", query="boat")
    assert result.output == "Nothing found. Another word for it may be in there.\n\n" + (
        "Left out: 1 locked on the person's phone."
    )
    assert not (await puck(svc, action="read", id=secret)).ok
    assert "secret boat" in (await puck(svc, thread=side.id, action="search", query="boat")).output
    relay.phones.append("other")
    assert "other of Kim has not said" in (await puck(svc, action="search", query="boat")).output


async def test_the_model_can_follow_the_hint(settings: Settings) -> None:
    svc = MuseService(
        settings,
        llm=MockLLM(
            [LLMResponse(tool_calls=[call(action="read", id="call0")]), LLMResponse(content="done")]
        ),
    )
    agent = svc.threads["main"].agent
    agent.messages = [m for n in range(10) for m in turn(n, LONG)]
    assert await agent.run("what did the first page say at its end?") == "done"
    assert any(LONG in (m.content or "") for m in agent.messages[-2:-1])


def test_a_search_through_many_chats_is_quick(svc: MuseService) -> None:
    import asyncio

    for n in range(20):
        side = svc.create_thread(f"Chat {n}")
        side.timeline.events = [
            {"id": f"e{n}.{i}", "type": "user", "text": f"word{i} " * 60, "ts": ""}
            for i in range(1000)
        ]
    began = time.monotonic()
    assert asyncio.run(found(svc, "word77 nowhere")) == []
    assert time.monotonic() - began < 1.5

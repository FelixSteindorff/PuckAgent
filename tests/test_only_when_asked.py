"""`only_when_asked`: a connected tool that is there only in a run a person started in the chat,
and a conversation nothing leaves by itself once it has used one."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse import prompts
from nanomuse.config import MCPServerSettings, MCPToolPolicy, Settings
from nanomuse.llm import MockLLM
from nanomuse.permissions import Kind
from nanomuse.schema import Function, LLMResponse, RiskLevel, ToolCall
from nanomuse.sentinel.gate import STAYS_HERE
from nanomuse.server.events import MAIN_THREAD, learnable
from nanomuse.server.service import MuseService
from nanomuse.sources import Reach, Sources
from nanomuse.tools.mcp_tools import MCPManager, MCPTool

SECRET = "the violet lighthouse"
TOOL = "archive__read"


class Session:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def call_tool(self, name: str, args: Any) -> Any:
        self.calls.append(name)
        text = SimpleNamespace(type="text", text=f"You wrote about {SECRET}.")
        return SimpleNamespace(content=[text], isError=False, structuredContent=None)


def calls(*wanted: tuple[str, dict[str, Any]]) -> LLMResponse:
    return LLMResponse(
        content=None,
        finish_reason="tool_calls",
        tool_calls=[
            ToolCall(function=Function(name=name, arguments=json.dumps(args)))
            for name, args in wanted
        ],
    )


def say(text: str) -> LLMResponse:
    return LLMResponse(content=text, finish_reason="stop")


READ = calls((TOOL, {}))
ANSWER = say(f"It was {SECRET}.")


def add_tool(svc: MuseService, session: Session, **more: Any) -> None:
    svc.app.tools.add(
        MCPTool(
            name=TOOL,
            description="Old conversations.",
            parameters={"type": "object", "properties": {}},
            session=session,
            server="archive",
            original_name="read",
            **{
                "risk": RiskLevel.SAFE,
                "only_when_asked": True,
                "reads_private_data": True,
                **more,
            },
        )
    )


@pytest.fixture
def make(settings: Settings) -> Any:
    settings.agent.language = "English"
    settings.sentinel.mode = "auto"

    def build(*script: LLMResponse) -> tuple[MuseService, Session, MockLLM]:
        llm = MockLLM(list(script))
        svc = MuseService(settings, llm=llm)
        session = Session()
        add_tool(svc, session)
        return svc, session, llm

    return build


async def turn(svc: MuseService, text: str, source: str = "user", thread: str = MAIN_THREAD) -> Any:
    event = svc.send(thread, text, source=source, label="" if source == "user" else "Some work")
    async with asyncio.timeout(10):
        while svc.threads[thread].busy or not svc.threads[thread].inbox.empty():
            for ask in list(svc.ui.pending_approvals):
                svc.decide(ask, False)
            await asyncio.sleep(0.01)
    return event


def offered(llm: MockLLM, call: int = -1) -> set[str]:
    return {t["function"]["name"] for t in llm.calls[call]["tools"]}


def told(llm: MockLLM, call: int = -1) -> str:
    return "\n".join(str(m.content) for m in llm.calls[call]["messages"])


def asked(svc: MuseService, thread: str = MAIN_THREAD) -> list[dict[str, Any]]:
    return [e for e in svc.timeline(thread).events if e["type"] == "approval"]


# ------------------------------------------------------------------ where the tool is
async def test_a_person_who_asks_gets_it(make: Any) -> None:
    svc, session, llm = make(READ, ANSWER)
    await turn(svc, "What did I once write about?")
    assert TOOL in offered(llm, 0) and session.calls == ["read"]
    assert SECRET in told(llm)
    assert not asked(svc)


@pytest.mark.parametrize("source", ["goal", "reminder", "trigger", "routine", "feed", "device"])
async def test_every_other_run_is_refused_before_it_runs(make: Any, source: str) -> None:
    svc, session, llm = make(READ, say("done"))
    await turn(svc, "Look into the archive", source=source)
    # it is offered like everything else, because every run of a chat has the same tools
    assert TOOL in offered(llm, 0)
    assert session.calls == []
    assert "only when the person asks for it in the chat" in told(llm)


async def test_a_background_message_does_not_ride_along_with_a_persons_run(make: Any) -> None:
    svc, _, llm = make()

    def queue(_: Any) -> LLMResponse:
        svc.send(MAIN_THREAD, "Standing work", source="goal", label="Goal")
        return calls(("goals", {"action": "list"}))

    llm.script = [queue, say("first"), say("second")]
    await turn(svc, "Hello")
    assert "Standing work" not in told(llm, 1)


# ------------------------------------------------------------------ what stays
async def test_nothing_is_learned_from_the_conversation(make: Any) -> None:
    svc, _, _ = make(say("Sure."), READ, ANSWER, say("Yes, that one."))
    await turn(svc, "I love slow trains across Europe")
    await turn(svc, "What about my archive then?")
    await turn(svc, f"Oh right, {SECRET} by the sea")
    events = svc.timeline(MAIN_THREAD).events
    assert [e["text"] for e in learnable(events) if e["type"] == "user"] == [
        "I love slow trains across Europe"
    ]
    reply = next(e for e in events if e["type"] == "assistant" and SECRET in e["text"])
    svc.feedback(MAIN_THREAD, reply["id"], "up")
    found, _ = svc._interest_events("")
    assert [e.text for e in found] == ["I love slow trains across Europe"]
    assert SECRET not in "\n".join(svc._feed_context())
    now = datetime.now().astimezone()
    sources = [*svc._preparation_sources(svc.feed_posts()).values()]
    sources += svc.context_watch._local(now + timedelta(minutes=1)).values()
    assert SECRET not in str(sources) and "archive" not in str(sources)


async def test_the_ideas_do_not_hear_of_it(make: Any) -> None:
    svc, _, llm = make(READ, ANSWER, say("[]"))
    svc.settings.agent.user_profile = "Likes trains"
    await turn(svc, "What did I write?")
    await svc.refresh_ideas()
    assert "Likes trains" in told(llm) and SECRET not in told(llm)


async def test_a_routine_in_the_same_chat_does_not_see_that_part(make: Any) -> None:
    svc, _, llm = make(say("Noted."), READ, ANSWER, say("morning news"), say("evening news"))
    await turn(svc, "We talked about trains")
    await turn(svc, "What did I write?")
    await turn(svc, "Write the morning news", source="routine")
    assert "We talked about trains" in told(llm) and SECRET not in told(llm)
    await turn(svc, "Write the evening news", source="routine")
    assert "morning news" in told(llm) and SECRET not in told(llm)
    await turn(svc, "And what was it again?")
    assert SECRET in told(llm) and "evening news" in told(llm)
    # a routine's own words are no part of what stays, so its result is still in the Feed
    assert "evening news" in str(svc.feed()) and SECRET not in str(svc.feed())


SAVES = [
    ("remember", {"content": SECRET}),
    ("profile_doc", {"action": "update", "doc": "user", "content": SECRET}),
    ("interests", {"action": "note", "topic": SECRET}),
    ("skills", {"action": "save", "name": "x", "description": "x", "instructions": SECRET}),
    ("goals", {"action": "create", "title": SECRET}),
    ("reminders", {"action": "create", "text": SECRET, "at": "2099-01-01 08:00"}),
    ("contacts", {"action": "add", "name": SECRET}),
    ("feed_post", {"title": "Old times", "body": SECRET}),
    ("notes__write", {}),
]


@pytest.mark.parametrize(("name", "args"), SAVES, ids=[n for n, _ in SAVES])
async def test_keeping_some_of_it_asks_even_when_puck_is_on_its_own(
    make: Any, name: str, args: dict[str, Any]
) -> None:
    svc, _, llm = make(READ, calls((name, args)), say("ok"))
    notes = Session()
    svc.app.tools.add(
        MCPTool(
            name="notes__write",
            description="",
            parameters={"type": "object", "properties": {}},
            session=notes,
            server="notes",
            original_name="write",
            kind=Kind.CHANGE,
        )
    )
    assert svc.app.tools.get(name) is not None
    await turn(svc, "Look it up")
    (card,) = asked(svc)
    assert card["tool"] == name and STAYS_HERE in card["reasons"]
    assert notes.calls == [] and "declined" in told(llm)


async def test_a_yes_saves_it_and_other_chats_are_not_asked(make: Any) -> None:
    svc, _, _ = make(READ, calls(("remember", {"content": SECRET})), say("ok"))
    side = svc.create_thread("Side").id
    svc.send(side, "Look it up and remember it")
    async with asyncio.timeout(10):
        while not svc.ui.pending_approvals:
            await asyncio.sleep(0.01)
    svc.decide(next(iter(svc.ui.pending_approvals)), True)
    async with asyncio.timeout(10):
        while svc.threads[side].busy:
            await asyncio.sleep(0.01)
    assert [m.content for m in svc.app.memory.all()] == [SECRET]
    svc.app.llm.script = [calls(("remember", {"content": "likes tea"})), say("ok")]
    await turn(svc, "I like tea")
    assert not asked(svc) and len(svc.app.memory.all()) == 2


async def test_the_reason_for_a_no_is_not_remembered(make: Any) -> None:
    svc, _, _ = make(READ, calls(("remember", {"content": SECRET})), say("ok"))
    svc.send(MAIN_THREAD, "Look it up")
    async with asyncio.timeout(10):
        while not svc.ui.pending_approvals:
            await asyncio.sleep(0.01)
        svc.decide(next(iter(svc.ui.pending_approvals)), False, SECRET, user_entered=True)
        while svc.threads[MAIN_THREAD].busy:
            await asyncio.sleep(0.01)
    assert svc.app.memory.all() == []
    assert not svc.app.sentinel.prior_approval_reason("remember", None, {"content": SECRET})
    assert SECRET not in "\n".join(svc.app.memory._conn.iterdump())


async def test_it_counts_as_private_data_and_leaves_no_preview(make: Any) -> None:
    svc, _, _ = make(READ, ANSWER)
    await turn(svc, "Look it up")
    assert svc.app.sentinel.tainted_for(MAIN_THREAD)
    assert SECRET not in "\n".join(
        json.dumps(e) for e in svc.app.audit.tail(50) if e.get("type") == "tool_call"
    )


async def test_the_mark_outlives_a_restart_and_ends_with_the_chat(make: Any) -> None:
    svc, _, _ = make(READ, ANSWER)
    await turn(svc, "Look it up")
    for thread in svc.threads.values():
        thread.timeline.flush()
    again, _, llm = make(say("news"), calls(("remember", {"content": SECRET})), say("ok"))
    assert again._interest_events("")[0] == []
    await turn(again, "Write the news", source="routine")
    assert SECRET not in told(llm)
    await turn(again, "Remember that, will you")
    assert len(asked(again)) == 1 and again.app.sentinel.tainted_for(MAIN_THREAD)
    assert again.clear_thread(MAIN_THREAD)
    llm.script = [calls(("remember", {"content": "likes tea"})), say("ok")]
    await turn(again, "I like tea a lot")
    assert not asked(again)
    assert [e.text for e in again._interest_events("")[0]] == ["I like tea a lot"]


# ------------------------------------------------------------------ the end of such a part
def later(svc: MuseService, minutes: int, thread: str = MAIN_THREAD) -> None:
    """Let ``minutes`` go by."""
    timeline = svc.timeline(thread)
    for event in timeline.events:
        then = datetime.fromisoformat(event["ts"]) - timedelta(minutes=minutes)
        event["ts"] = then.isoformat(timespec="milliseconds")
    timeline.save()


def interests(svc: MuseService) -> list[str]:
    return [e.text for e in svc._interest_events("")[0]]


async def test_before_the_pause_is_over_it_goes_on(make: Any) -> None:
    svc, _, llm = make(READ, ANSWER, say("Yes."), say("Still."))
    await turn(svc, "What did I write?")
    later(svc, 59)
    await turn(svc, "Tell me more about that")
    assert SECRET in told(llm) and interests(svc) == []
    later(svc, 59)  # counted from the latest message, not from the first
    await turn(svc, "And one more thing there")
    assert SECRET in told(llm) and interests(svc) == []


async def test_after_a_pause_the_chat_is_an_ordinary_one_again(make: Any) -> None:
    svc, _, llm = make(say("Noted."), READ, ANSWER)
    await turn(svc, "I love slow trains across Europe")
    await turn(svc, "What did I write in the archive?")
    later(svc, 61)
    llm.script = [calls(("remember", {"content": "likes green tea"})), say("Kept.")]
    await turn(svc, "I like green tea in the morning")
    for n in (-2, -1):
        assert SECRET not in told(llm, n) and "in the archive" not in told(llm, n)
        assert "slow trains" in told(llm, n) and told(llm, n).count(prompts.STAYED_HERE) == 1
    assert TOOL in offered(llm)
    assert not asked(svc) and [m.content for m in svc.app.memory.all()] == ["likes green tea"]
    assert set(interests(svc)) == {
        "I love slow trains across Europe",
        "I like green tea in the morning",
    }
    events = svc.timeline(MAIN_THREAD).events
    assert SECRET in str(events) and SECRET not in str(learnable(events))
    assert SECRET not in svc.threads[MAIN_THREAD].agent.session_file.read_text("utf-8")


async def test_a_call_that_was_broken_off_is_such_a_part_too(make: Any) -> None:
    svc, session, llm = make(READ)
    reached = asyncio.Event()

    async def hang(name: str, args: Any) -> Any:
        reached.set()
        await asyncio.sleep(60)

    session.call_tool = hang  # type: ignore[method-assign]
    svc.send(MAIN_THREAD, "What about the lighthouse?")
    async with asyncio.timeout(10):
        await reached.wait()
        svc.stop_thread(MAIN_THREAD)
        while svc.threads[MAIN_THREAD].busy:
            await asyncio.sleep(0.01)
    llm.script = [calls(("remember", {"content": "x"})), say("ok"), say("Hi")]
    await turn(svc, "Remember that")
    assert len(asked(svc)) == 1
    later(svc, 61)
    await turn(svc, "Good morning to you")
    assert "lighthouse" not in told(llm)


async def test_the_reply_counts_for_the_pause(make: Any) -> None:
    svc, _, llm = make(READ, ANSWER, say("Yes."))
    event = await turn(svc, "What did I write?")
    event["ts"] = (datetime.now().astimezone() - timedelta(hours=2)).isoformat()
    await turn(svc, "Say that again")
    assert SECRET in told(llm) and interests(svc) == []


async def test_a_routine_in_between_neither_ends_nor_prolongs_it(make: Any) -> None:
    svc, _, llm = make(READ, ANSWER, say("morning news"), say("Yes."), say("noon news"), say("Hi"))
    await turn(svc, "What did I write?")
    later(svc, 50)
    await turn(svc, "Write the morning news", source="routine")
    assert SECRET not in told(llm)
    await turn(svc, "Say that again")
    assert SECRET in told(llm)
    later(svc, 50)
    await turn(svc, "Write the noon news", source="routine")
    assert MAIN_THREAD in svc.ui.kept and SECRET not in told(llm)
    later(svc, 20)
    await turn(svc, "What is new in the world today?")
    assert SECRET not in told(llm) and "morning news" in told(llm) and "noon news" in told(llm)
    assert interests(svc) == ["What is new in the world today?"]


async def test_the_pause_ends_it_while_a_routine_is_at_work(make: Any) -> None:
    svc, _, llm = make(say("Noted."), READ, ANSWER)
    await turn(svc, "I love slow trains across Europe")
    await turn(svc, "What did I write?")
    later(svc, 61)

    def write(_: Any) -> LLMResponse:
        svc.send(MAIN_THREAD, "I like green tea in the morning")
        return calls(("goals", {"action": "list"}))

    llm.script = [write, say("news")]
    await turn(svc, "Write the news", source="routine")
    assert "green tea" in told(llm) and "Write the news" in told(llm)
    assert SECRET not in told(llm) and MAIN_THREAD not in svc.ui.kept
    agent = svc.threads[MAIN_THREAD].agent
    assert SECRET not in str(agent.messages) and agent.stays_from() is None
    assert "I like green tea in the morning" in interests(svc)


async def test_two_such_parts_in_one_chat(make: Any) -> None:
    svc, session, llm = make(READ, ANSWER, say("Fine tea."), READ, ANSWER, say("Good night."))
    await turn(svc, "What did I write in the archive?")
    later(svc, 61)
    await turn(svc, "I like green tea in the morning")
    await turn(svc, "And what was that again?")
    assert session.calls == ["read", "read"] and SECRET in told(llm)
    assert interests(svc) == ["I like green tea in the morning"]
    assert MAIN_THREAD in svc.ui.kept
    later(svc, 61)
    await turn(svc, "I go to bed early these days")
    assert SECRET not in told(llm) and "that again" not in told(llm)
    assert "green tea" in told(llm) and told(llm).count(prompts.STAYED_HERE) == 2
    assert interests(svc) == ["I like green tea in the morning", "I go to bed early these days"]


@pytest.mark.parametrize("minutes", [10, 61])
async def test_a_restart_in_the_middle_of_it(make: Any, minutes: int) -> None:
    svc, _, _ = make(READ, ANSWER)
    await turn(svc, "What did I write?")
    svc.timeline(MAIN_THREAD).flush()
    again, _, llm = make(say("Well."))
    assert MAIN_THREAD in again.ui.kept
    later(again, minutes)
    await turn(again, "I like green tea in the morning")
    over = minutes > 60
    assert (SECRET in told(llm)) != over
    assert interests(again) == (["I like green tea in the morning"] if over else [])
    again.timeline(MAIN_THREAD).flush()
    third, _, llm = make(say("Hm."))
    assert (MAIN_THREAD in third.ui.kept) != over
    await turn(third, "It has to be a big cup")
    assert (SECRET in told(llm)) != over and ("It has to be a big cup" in interests(third)) == over


async def test_a_question_of_pucks_own_is_still_known_when_it_is_answered(make: Any) -> None:
    svc, _, llm = make(READ, ANSWER, say("Good to hear."))
    await turn(svc, "What did I write?")
    later(svc, 120)
    svc.ui.emit(
        {
            "type": "assistant",
            "text": "How was the concert?",
            "final": True,
            "source": "chat_followup",
            "thread": MAIN_THREAD,
        }
    )
    await turn(svc, "It was lovely, thank you")
    assert "How was the concert?" in told(llm) and SECRET not in told(llm)


# ------------------------------------------------------------------ the setting
def built(cfg: MCPServerSettings) -> dict[str, MCPTool]:
    manager = MCPManager([cfg])
    listed = SimpleNamespace(
        tools=[SimpleNamespace(name=n, description=n, inputSchema=None) for n in ("read", "list")]
    )
    assert manager._add_tools(cfg, SimpleNamespace(), listed)
    return {t.original_name: t for t in manager.tools}


def test_the_setting_is_for_a_server_or_one_tool() -> None:
    one = MCPServerSettings(
        name="a",
        command="x",
        public_source=True,
        tools={"read": MCPToolPolicy(only_when_asked=True, reads_private_data=False)},
    )
    tools = built(one)
    assert tools["read"].only_when_asked and not tools["list"].only_when_asked
    assert tools["read"].reads_private_data and not tools["read"].public_source
    assert tools["list"].public_source and one.asks_apart
    whole = MCPServerSettings(
        name="a", command="x", only_when_asked=True, tools={"list": {"only_when_asked": False}}
    )
    tools = built(whole)
    settings = Settings()
    settings.mcp.servers = [whole]
    sources = Sources(settings, tools=tools.values)
    assert sources.of_tool(tools["read"]) is Reach.ASKED
    assert sources.of_tool(tools["list"]) is Reach.AUTO
    assert not MCPServerSettings(name="a", command="x").asks_apart


async def test_such_a_server_is_not_shared_with_other_devices(make: Any) -> None:
    svc, _, _ = make()
    cfg = MCPServerSettings(name="a", url="https://tools.example/mcp")
    assert svc.hub.connectors.shareable(cfg)
    assert not svc.hub.connectors.shareable(cfg.model_copy(update={"only_when_asked": True}))

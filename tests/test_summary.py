"""What gets out of view in a long chat is written down, and stays what it was: private, in this
chat only, and gone with it."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from nanomuse import prompts
from nanomuse.agent import summary
from nanomuse.agent.notes import BEFORE
from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import Function, LLMResponse, Message, Role, ToolCall
from nanomuse.server.service import MuseService, Thread
from tests.test_chat_search import turn

MOST = 8  # of `max_context_messages`: 4,000 tokens
WORDS = "we talked about the garden fence " * 20


@pytest.fixture
def svc(settings: Settings) -> MuseService:
    settings.agent.max_context_messages = MOST
    return MuseService(settings, llm=Writes([]))


class Writes(MockLLM):
    """Writes ``notes`` when asked to sum up, and answers as scripted otherwise."""

    notes = "The fence is to be green."
    fails = False

    def __init__(self, script: list[LLMResponse]) -> None:
        super().__init__(script)
        self.asked: list[str] = []
        self.gate = asyncio.Event()
        self.gate.set()

    async def ask(self, messages: list[Message], *args: Any, **more: Any) -> LLMResponse:
        if (messages[0].content or "").startswith(summary.ASK[:40]):
            self.asked.append(messages[0].content or "")
            await self.gate.wait()
            if self.fails:
                raise RuntimeError("no model")
            return LLMResponse(content=self.notes)
        return await super().ask(messages, *args, **more)


def chat(svc: MuseService, turns: int = 40, **more: Any) -> tuple[Thread, Writes]:
    thread = svc.threads["main"]
    thread.agent.messages = [
        m for n in range(turns) for m in turn(n, words=f"{n}: {WORDS}", **more)
    ]
    assert isinstance(svc.app.llm, Writes)
    return thread, svc.app.llm


async def look(svc: MuseService, thread: Thread) -> None:
    svc.summaries.look(thread)
    await asyncio.gather(*svc.summaries.tasks.values())


def sent(thread: Thread) -> str:
    agent = thread.agent
    return "\n".join(m.content or "" for m in agent._with_notes(agent.context_messages()))


# ------------------------------------------------------------------ where it ends
def test_nothing_while_the_history_fits() -> None:
    history = [m for n in range(5) for m in turn(n)]
    assert summary.pieces(history, 80, 4000) == []


def test_half_stays_and_no_exchange_is_cut() -> None:
    history = [m for n in range(30) for m in turn(n, "y" * 1900)]
    parts = summary.pieces(history, 80, 4000)
    assert len(parts) > 1 and all(a[1] == b[0] for a, b in zip(parts, parts[1:], strict=False))
    end = parts[-1][1]
    assert history[end].meta.get("turn_start")
    assert 1000 < sum(summary.costs(history[end:])) <= 2000
    assert sum(summary.costs(history[parts[0][0] : end])) <= 16000, "the newest of a long past"


def test_a_long_turn_is_cut_before_a_call() -> None:
    history = turn(0)[:1] + [m for n in range(30) for m in turn(n, "y" * 1900)[1:3]]
    end = summary.pieces(history, 80, 4000)[-1][1]
    assert history[end].role == Role.ASSISTANT and history[end].tool_calls


def test_a_small_model_sums_up_earlier() -> None:
    assert summary.limit(80) == summary.limit(80, 1_000_000) == 80 * summary.TOKENS
    assert summary.limit(80, 8000) == 6000


# ------------------------------------------------------------------ in the chat
async def test_it_stands_for_what_is_out_of_view(svc: MuseService) -> None:
    thread, llm = chat(svc)
    whole = [m.content for m in thread.agent.messages]
    await look(svc, thread)
    text = sent(thread)
    assert BEFORE in text and llm.notes in text
    assert "39: we" in text and "\n2: we" not in text
    assert [m.content for m in thread.agent.messages] == whole, "the chat is as it was"
    assert "garden fence" in llm.asked[0] and "written_down_before" not in llm.asked[0]
    asked = len(llm.asked)
    await look(svc, thread)
    assert len(llm.asked) == asked, "not again before it is too long again"

    thread.agent.messages += [m for n in range(40, 60) for m in turn(n, words=f"{n}: {WORDS}")]
    llm.notes = "Green, and a gate."
    await look(svc, thread)
    assert "The fence is to be green." in llm.asked[asked], "it goes on from the last one"
    assert "Green, and a gate." in sent(thread) and "to be green" not in sent(thread)


async def test_it_is_there_after_a_restart_and_private_stays_private(svc: MuseService) -> None:
    thread, llm = chat(svc)
    thread.agent.sentinel.taint(thread.agent.conversation_id or "")
    await look(svc, thread)
    again = MuseService(svc.settings, llm=Writes([]))
    fresh = again.threads["main"]
    assert llm.notes in sent(fresh)
    assert fresh.agent._private()


async def test_a_background_run_sees_only_what_came_before_what_stays(svc: MuseService) -> None:
    thread, llm = chat(svc)
    agent = thread.agent
    await look(svc, thread)
    agent.messages += [m for n in range(40, 80) for m in turn(n, words=f"{n}: {WORDS}")]
    agent.messages[81].meta["stays_here"] = True
    llm.notes = "A secret between us."
    await look(svc, thread)
    assert "secret" in sent(thread)
    agent._run_kind, agent._task_start = "schedule", len(agent.messages)
    assert "secret" not in sent(thread) and "to be green" in sent(thread)

    agent._run_kind = "person"
    assert agent.end_what_stays()
    assert "secret" not in sent(thread)
    assert agent.session_file and "secret" not in agent.session_file.read_text("utf-8")


@pytest.mark.parametrize("how", ["cleared", "over"])
async def test_what_goes_meanwhile_is_not_written_down(svc: MuseService, how: str) -> None:
    thread, llm = chat(svc)
    thread.agent.messages[11].meta["stays_here"] = True
    llm.gate.clear()
    svc.summaries.look(thread)
    await asyncio.sleep(0)
    if how == "cleared":
        thread.agent.reset()
    else:
        assert thread.agent.end_what_stays()
    llm.gate.set()
    await asyncio.gather(*svc.summaries.tasks.values())
    assert summary.last(thread.agent.messages) is None


async def test_a_deleted_chat_does_not_come_back(svc: MuseService) -> None:
    thread, llm = svc.create_thread("Fence"), svc.app.llm
    file = thread.agent.session_file
    assert isinstance(llm, Writes) and file
    thread.agent.messages = [m for n in range(40) for m in turn(n, words=f"{n}: {WORDS}")]
    thread.agent._save_session()
    llm.gate.clear()
    svc.summaries.look(thread)
    await asyncio.sleep(0)
    assert svc.delete_thread(thread.id)
    llm.gate.set()
    await asyncio.gather(*svc.summaries.tasks.values())
    assert llm.asked and not file.exists()


async def test_without_an_answer_the_chat_goes_on(svc: MuseService) -> None:
    thread, llm = chat(svc)
    llm.fails = True
    await look(svc, thread)
    await look(svc, thread)
    assert len(llm.asked) == 1, "not at every step"
    window = thread.agent.context_messages()
    assert sum(summary.costs(window)) <= summary.limit(MOST) * 1.5
    assert "39: we" in sent(thread) and BEFORE not in sent(thread)
    llm.fails = False
    thread.agent.messages += [m for n in range(40, 50) for m in turn(n)]
    await look(svc, thread)
    assert BEFORE in sent(thread)


async def test_a_long_turn_keeps_what_was_asked(svc: MuseService) -> None:
    thread, llm = chat(svc, 1)
    steps = [m for n in range(30) for m in turn(n, "y" * 1900)[1:3]]
    thread.agent.messages = turn(0, words="paint the fence")[:1] + steps
    await look(svc, thread)
    window = thread.agent.context_messages()
    assert window[0].content == "paint the fence" and len(window) < 30
    assert window[1].tool_calls and llm.notes in sent(thread)


async def test_a_run_has_it_written_beside_it(svc: MuseService) -> None:
    thread, llm = chat(svc)
    llm.script = [LLMResponse(content="Yes, green.")]  # type: ignore[attr-defined]
    svc.send("main", "Which colour?")
    while not llm.calls or thread.busy or svc.summaries.tasks:
        await asyncio.sleep(0.01)
    assert llm.asked and summary.last(thread.agent.messages) is not None
    assert thread.agent.session_file
    saved = json.loads(thread.agent.session_file.read_text("utf-8"))
    assert any(m["meta"].get(summary.KEY) for m in saved["messages"])
    shown = json.dumps(thread.timeline.events[-20:], ensure_ascii=False)
    assert llm.notes not in shown, "the chat does not show it"


async def test_not_on_a_call(svc: MuseService) -> None:
    thread, llm = chat(svc)
    thread.agent.calling = object()  # type: ignore[assignment]
    await look(svc, thread)
    assert not llm.asked


async def test_not_by_a_model_that_was_allowed_for_one_answer(svc: MuseService) -> None:
    thread, llm = chat(svc)
    svc.roles.once.add(thread.id)
    await look(svc, thread)
    assert not llm.asked


async def test_a_client_of_its_own_is_closed(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    thread, _ = chat(svc)
    own, closed = Writes([]), []

    async def close() -> None:
        closed.append(own)

    monkeypatch.setattr(own, "close", close)
    monkeypatch.setattr(svc.chat_models, "client", lambda _thread: own)
    await look(svc, thread)
    await asyncio.sleep(0)
    assert own.asked and closed == [own]


async def test_a_message_deleted_elsewhere_goes_from_what_was_written_down(
    svc: MuseService,
) -> None:
    thread, llm = chat(svc)
    agent = thread.agent
    await look(svc, thread)
    first = summary.last(agent.messages)
    assert first is not None
    agent.messages += [m for n in range(40, 80) for m in turn(n, words=f"{n}: {WORDS}")]
    await look(svc, thread)
    second = summary.last(agent.messages)
    assert second is not None and second > first

    # after the first summary: only the second can hold it
    gone = next(i for i in range(first + 1, second) if agent.messages[i].role == Role.USER)
    agent.messages[gone].meta["mid"] = "m1"
    agent.forget_words(Role.USER, "", "m1", 0)
    assert summary.last(agent.messages) == first
    assert agent.messages[gone].content == prompts.DELETED
    assert agent.messages[gone].meta["turn_start"], "what the turn did stays a turn"
    saved = agent.session_file.read_text("utf-8") if agent.session_file else ""
    assert prompts.DELETED in saved

    agent.forget_words(Role.ASSISTANT, "not here any more", "m2", 0)
    assert summary.last(agent.messages) is None, "it may be in any of them"


async def test_it_is_not_written_down_while_it_is_deleted(svc: MuseService) -> None:
    thread, llm = chat(svc)
    llm.gate.clear()
    svc.summaries.look(thread)
    await asyncio.sleep(0)
    thread.agent.forget_words(Role.ASSISTANT, "answer 20", "m", 0)
    llm.gate.set()
    await asyncio.gather(*svc.summaries.tasks.values())
    assert summary.last(thread.agent.messages) is None
    asked = len(llm.asked)
    await look(svc, thread)
    again = "\n".join(llm.asked[asked:])
    assert "answer 20\n" not in again and "answer 21\n" in again


def test_of_two_messages_with_the_same_words_the_right_one_goes(svc: MuseService) -> None:
    agent = svc.threads["main"].agent
    asked = turn(0, words="again")[0]
    asked.content = "again\n\n[Attached files]\n- a.txt"
    agent.messages = [
        asked,
        Message.assistant("Yes."),
        *turn(1),
        Message.assistant("Yes."),
        *turn(2, words="again"),
    ]
    agent.forget_words(Role.ASSISTANT, "Yes.", "", 1)
    agent.forget_words(Role.USER, "again", "", 1)
    said = [m.content for m in agent.messages]
    assert said[:2] == [prompts.DELETED] * 2 and said[4:6] == ["Yes.", "again"]


def test_an_answer_that_stands_in_the_last_call_goes_as_well(svc: MuseService) -> None:
    agent = svc.threads["main"].agent
    end = Function(name="terminate", arguments='{"summary": "At noon."}')
    call = ToolCall(id="c", function=end)
    agent.messages = [
        turn(0)[0],
        Message.assistant("", tool_calls=[call]),
        Message.tool("At noon.", "c", "terminate"),
    ]
    agent.forget_words(Role.ASSISTANT, "At noon.", "m", 0)
    assert "noon" not in json.dumps([m.model_dump(mode="json") for m in agent.messages])

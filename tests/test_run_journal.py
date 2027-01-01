"""The process ends in the middle of a run: what it had done by then is not forgotten."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import time
from pathlib import Path
from typing import Any, ClassVar

import pytest
from test_late_reminders import Gated, idle, said, service
from test_run_gaps import step
from test_scheduler import make_due, until

from nanomuse.agent.journal import Journal, journal_of, read_steps
from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.permissions import Kind
from nanomuse.schema import LLMResponse, Message, RiskLevel, Role, ToolResult
from nanomuse.server.service import MAIN_THREAD
from nanomuse.tools.base import BaseTool, CallAssessment
from nanomuse.ui import ApprovalDecision


class Post(BaseTool):
    """Something that leaves the house."""

    name: str = "post_letter"
    description: str = "test"
    parameters: dict[str, Any] = {"type": "object", "properties": {"to": {"type": "string"}}}
    sent: ClassVar[list[str]] = []
    hang: ClassVar[str] = ""

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(
            risk=RiskLevel.SENSITIVE, summary=f"letter to {args.get('to')}", kind=Kind.SEND
        )

    async def execute(self, to: str = "", **_: Any) -> ToolResult:
        self.sent.append(to)
        if to == self.hang:
            await asyncio.Future()
        return ToolResult(output="sent")


@pytest.fixture(autouse=True)
def letters() -> None:
    Post.sent.clear()
    Post.hang = ""


def make(settings: Settings, llm: MockLLM, monkeypatch: Any) -> tuple[Any, list[Any]]:
    settings.sentinel.mode = "auto"
    svc = service(settings, llm, monkeypatch)
    svc.app.tools.add(Post())
    # the chats were loaded before the tool was there; a real one is there from the start
    svc.threads[MAIN_THREAD].agent._remember_outcomes()
    asked: list[Any] = []

    async def answer(request: Any) -> Any:
        """Sending is asked about every time. This person says no when there is a warning."""
        if request.warnings:
            asked.append(request)
        return ApprovalDecision(approved=not request.warnings)

    monkeypatch.setattr(svc.ui, "ask_approval", answer)
    return svc, asked


def crash(svc: Any) -> None:
    """Nothing is wound down: the files stay as they are at this moment."""
    agent = svc.threads[MAIN_THREAD].agent
    agent.session_file = None
    svc.threads[MAIN_THREAD].timeline.flush_sync()


def valid(messages: list[Message]) -> bool:
    calls = [c.id for m in messages for c in m.tool_calls or []]
    results = [m.tool_call_id for m in messages if m.role == Role.TOOL]
    return calls == results


async def test_finished_steps_survive(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated()
    llm.script = [step("post_letter", to="Ada"), LLMResponse(content="nie")]
    svc, _ = make(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Schreib Ada")
    assert await until(lambda: llm.asked)
    session = svc.threads[MAIN_THREAD].agent.session_file
    llm.gate.set()
    llm.gate.clear()
    assert await until(lambda: llm.asked == 2)
    crash(svc)
    again, _ = make(settings, MockLLM([LLMResponse(content="Ja, er ist weg.")]), monkeypatch)
    history = again.threads[MAIN_THREAD].agent.messages
    assert [m.role.value for m in history] == ["user", "assistant", "tool"]
    assert history[-1].content.endswith("sent") and valid(history)
    assert not journal_of(session).exists(), "taken over into the conversation"
    again.send(MAIN_THREAD, "Hast du?")
    assert await until(lambda: said(again) and idle(again))
    assert len(again.threads[MAIN_THREAD].agent.messages) == 5
    await again.stop()


@pytest.mark.parametrize("ending", ["crash", "shutdown"])
async def test_an_unknown_outcome_is_not_repeated_in_silence(
    settings: Settings, monkeypatch: Any, ending: str
) -> None:
    """Two letters, and the process ends during the second. Before either is sent once more the
    question says why it is asked; a new one goes out as before."""
    Post.hang = "Bo"
    first = [step("post_letter", to="Ada"), step("post_letter", to="Bo")]
    svc, _ = make(settings, MockLLM(first), monkeypatch)
    svc.send(MAIN_THREAD, "Verschick die Post")
    assert await until(lambda: Post.sent == ["Ada", "Bo"])
    if ending == "crash":
        crash(svc)
    else:
        await svc.stop()
    Post.hang = ""
    later = [
        step("post_letter", to="Bo"),
        step("post_letter", to="Ada"),
        step("post_letter", to="Cem"),
        LLMResponse(content="Fertig."),
    ]
    llm = MockLLM(later)
    again, asked = make(settings, llm, monkeypatch)
    history = list(again.threads[MAIN_THREAD].agent.messages)
    assert valid(history)
    again.send(MAIN_THREAD, "Mach weiter")
    assert await until(lambda: said(again) and idle(again))
    assert Post.sent == ["Ada", "Bo", "Cem"]
    assert "outcome is unknown" in asked[0].warnings[0]
    assert "already ran" in asked[1].warnings[0] and len(asked) == 2
    if ending == "crash":
        seen = [m.content or "" for m in llm.calls[0]["messages"]]
        assert any("may have taken effect" in text for text in seen)
    await again.stop()
    # and after one more restart it still knows
    third, asked = make(settings, MockLLM([step("post_letter", to="Bo")]), monkeypatch)
    third.send(MAIN_THREAD, "Und Bo?")
    assert await until(lambda: asked)
    assert Post.sent == ["Ada", "Bo", "Cem"]
    await third.stop()


async def test_a_call_whose_turn_never_came(settings: Settings, monkeypatch: Any) -> None:
    Post.hang = "Ada"
    both = LLMResponse(
        tool_calls=[
            *(step("post_letter", to="Ada").tool_calls or []),
            *(step("post_letter", to="Bo").tool_calls or []),
        ]
    )
    both.tool_calls[1].id = "c_2"
    svc, _ = make(settings, MockLLM([both]), monkeypatch)
    svc.send(MAIN_THREAD, "Zwei Briefe")
    assert await until(lambda: Post.sent == ["Ada"])
    crash(svc)
    again, asked = make(settings, MockLLM([step("post_letter", to="Bo")]), monkeypatch)
    history = again.threads[MAIN_THREAD].agent.messages
    assert valid(history)
    assert "may have" in history[-2].content and "not run" in history[-1].content
    again.send(MAIN_THREAD, "Weiter")
    assert await until(lambda: Post.sent == ["Ada", "Bo"])
    assert not asked, "this one was never begun"
    await again.stop()


def base(path: Path, *texts: str) -> tuple[Journal, list[Message]]:
    journal, messages = Journal(), [Message.user(t) for t in texts]
    journal.saved(path, "b1", len(messages))
    return journal, messages


def test_a_line_cut_off_and_lines_of_an_older_save(tmp_path: Path) -> None:
    path = tmp_path / "main.session.json"
    journal, messages = base(path, "eins")
    messages += [Message.user("zwei"), Message.assistant("drei")]
    assert journal.add(path, messages, 7)
    messages.append(Message.user("vier"))
    assert journal.add(path, messages, 7)
    steps = journal_of(path)
    if sys.platform != "win32":
        assert stat.S_IMODE(steps.stat().st_mode) == 0o600
    found, turns, private = read_steps(path, "b1", 1)
    assert [m.content for m in found] == ["zwei", "drei", "vier"]
    assert turns == 7 and not private
    text = steps.read_text("utf-8")
    steps.write_text(text[:-20], "utf-8")
    assert [m.content for m in read_steps(path, "b1", 1)[0]] == ["zwei", "drei"]
    assert read_steps(path, "b2", 1) == read_steps(path, "", 1) == ([], 0, False)
    assert read_steps(tmp_path / "none.json", "b1", 1) == ([], 0, False)
    # a history that got shorter needs a save of everything
    assert not journal.add(path, messages[:1], 7)


@pytest.mark.parametrize("mark", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\r", "\r\n"])
def test_other_characters_that_end_a_line(tmp_path: Path, mark: str) -> None:
    path = tmp_path / "main.session.json"
    journal, messages = base(path)
    texts = [f"vor{mark}nach", "zwei", f"drei{mark}"]
    for text in texts:
        messages.append(Message.user(text))
        assert journal.add(path, messages, 1)
    assert [m.content for m in read_steps(path, "b1", 0)[0]] == texts


@pytest.mark.parametrize("left", ['{"base": "', "", '{"base": "b0", "at": 0}\n{"ba'])
async def test_nothing_is_added_to_half_a_line(
    settings: Settings, monkeypatch: Any, left: str
) -> None:
    """The process ends within the very first line, and once more in the run after it."""
    svc, _ = make(settings, MockLLM([LLMResponse(content="Hallo.")]), monkeypatch)
    svc.send(MAIN_THREAD, "Hallo")
    assert await until(lambda: said(svc) and idle(svc))
    session = svc.threads[MAIN_THREAD].agent.session_file
    await svc.stop()
    journal_of(session).write_text(left, "utf-8")
    llm = Gated()
    llm.script = [step("nope"), LLMResponse(content="nie")]
    again, _ = make(settings, llm, monkeypatch)
    again.send(MAIN_THREAD, "Weiter")
    assert await until(lambda: llm.asked)
    llm.gate.set()
    llm.gate.clear()
    assert await until(lambda: llm.asked == 2)
    crash(again)
    third, _ = make(settings, MockLLM([]), monkeypatch)
    history = third.threads[MAIN_THREAD].agent.messages
    assert [m.role.value for m in history] == ["user", "assistant", "user", "assistant", "tool"]
    await third.stop()


async def test_a_write_that_fails_half_way(settings: Settings, monkeypatch: Any) -> None:
    """The disk is full for a moment: the next step saves everything, not behind the rest."""
    svc, _ = make(settings, MockLLM([]), monkeypatch)
    agent = svc.threads[MAIN_THREAD].agent
    agent.messages.append(Message.user("eins"))
    agent._save_session()
    agent.messages.append(Message.user("zwei"))
    agent._save_step()
    steps = journal_of(agent.session_file)

    class Full:
        def __init__(self, handle: int, *_a: Any, **_k: Any) -> None:
            self.handle = handle

        def __enter__(self) -> Full:
            return self

        def write(self, text: str) -> None:
            os.write(self.handle, text.encode()[:15])
            raise OSError("no space left on device")

        def __exit__(self, *_: Any) -> None:
            os.close(self.handle)

    agent.messages.append(Message.user("drei"))
    with monkeypatch.context() as patch:
        patch.setattr("nanomuse.agent.journal.os.fdopen", Full)
        agent._save_step()
    assert not steps.read_text("utf-8").endswith("\n")
    agent.messages.append(Message.user("vier"))
    agent._save_step()
    agent.messages.append(Message.user("fünf"))
    agent._save_step()
    crash(svc)
    again, _ = make(settings, MockLLM([]), monkeypatch)
    history = [m.content for m in again.threads[MAIN_THREAD].agent.messages]
    assert history == ["eins", "zwei", "drei", "vier", "fünf"]
    await again.stop()


def test_a_step_costs_what_it_adds(tmp_path: Path) -> None:
    """In a conversation of 20 MB a step writes its own lines and nothing else."""
    path = tmp_path / "main.session.json"
    journal, messages = base(path, *(["x" * 10_000] * 2000))
    began = time.perf_counter()
    for n in range(20):
        messages.append(Message.user(f"Schritt {n}"))
        assert journal.add(path, messages, 1)
    assert time.perf_counter() - began < 0.5
    assert journal_of(path).stat().st_size < 20 * 1000


async def test_a_deleted_chat_leaves_nothing(settings: Settings, monkeypatch: Any) -> None:
    llm = Gated("nie")
    svc, _ = make(settings, llm, monkeypatch)
    side = svc.create_thread("Seite")
    svc.send(side.id, "Geheim")
    assert await until(lambda: llm.asked)
    session = side.agent.session_file
    worker = side.worker
    svc.delete_thread(side.id)
    await asyncio.gather(worker, return_exceptions=True)
    assert not session.exists() and not journal_of(session).exists()
    await svc.stop()


async def test_an_old_session_without_a_name_for_its_save(
    settings: Settings, monkeypatch: Any
) -> None:
    svc, _ = make(settings, MockLLM([LLMResponse(content="Hallo.")]), monkeypatch)
    svc.send(MAIN_THREAD, "Hallo")
    assert await until(lambda: said(svc) and idle(svc))
    session = svc.threads[MAIN_THREAD].agent.session_file
    await svc.stop()
    data = json.loads(session.read_text("utf-8"))
    del data["save"]
    session.write_text(json.dumps(data), "utf-8")
    llm = Gated("nie")
    again, _ = make(settings, llm, monkeypatch)
    again.send(MAIN_THREAD, "Weiter")
    assert await until(lambda: llm.asked)
    crash(again)
    third, _ = make(settings, MockLLM([]), monkeypatch)
    history = [m.content for m in third.threads[MAIN_THREAD].agent.messages]
    assert history == ["Hallo", "Hallo.", "Weiter"]
    await third.stop()


async def test_a_routine_begun_again_knows_what_it_did(
    settings: Settings, monkeypatch: Any
) -> None:
    llm = Gated()
    llm.script = [step("nope"), LLMResponse(content="nie")]
    svc, _ = make(settings, llm, monkeypatch)
    make_due(svc, "Post holen", kind="task")
    svc._run_due_reminders()
    assert await until(lambda: llm.asked)
    llm.gate.set()
    llm.gate.clear()
    assert await until(lambda: llm.asked == 2)
    crash(svc)
    monkeypatch.setattr("nanomuse.server.service._is_shadow_host_alive", lambda _host: False)
    last = MockLLM([LLMResponse(content="Fertig.")])
    again, _ = make(settings, last, monkeypatch)
    again._recover_deliveries()
    assert await until(lambda: said(again) == ["Fertig."] and idle(again))
    seen = [m for m in last.calls[0]["messages"] if m.role != Role.SYSTEM]
    assert [m.role.value for m in seen] == ["user", "assistant", "tool", "user"]
    assert not again.deliveries.pending()
    await again.stop()


async def test_half_a_character_does_not_end_the_run(settings: Settings, monkeypatch: Any) -> None:
    """A model can cut an emoji in two. UTF-8 has no form for the half of it."""
    svc, _ = make(settings, MockLLM([]), monkeypatch)
    agent = svc.threads[MAIN_THREAD].agent
    agent.messages.append(Message.user("Los"))
    agent._save_session()
    agent.messages.append(Message.assistant("halb \ud83d"))
    agent._save_step()
    session = agent.session_file
    base = json.loads(session.read_text("utf-8"))["save"]
    assert len(read_steps(session, base, 1)[0]) == 1
    agent._save_session()
    assert len(json.loads(session.read_text("utf-8"))["messages"]) == 2
    agent.messages.clear()
    assert agent.load_session(session) == 2
    await svc.stop()


# ------------------------------------------------------------------ private data
class Diary(BaseTool):
    name: str = "diary"
    description: str = "test"
    reads_private_data: bool = True

    async def execute(self, **_: Any) -> ToolResult:
        return ToolResult(output="Dear diary")


def diary(settings: Settings, llm: Any, monkeypatch: Any) -> Any:
    svc = service(settings, llm, monkeypatch)
    svc.app.tools.add(Diary())
    return svc


@pytest.mark.parametrize("ending", ["crash", "shutdown"])
async def test_what_was_private_still_is_after_a_restart(
    settings: Settings, monkeypatch: Any, ending: str
) -> None:
    llm = Gated() if ending == "crash" else MockLLM([])
    llm.script = [step("diary"), LLMResponse(content="Gelesen.")]
    svc = diary(settings, llm, monkeypatch)
    side = svc.create_thread("Neben").id
    svc.send(MAIN_THREAD, "Lies mein Tagebuch")
    if ending == "crash":
        assert await until(lambda: llm.asked == 1)
        llm.gate.set()
        llm.gate.clear()
        assert await until(lambda: llm.asked == 2)  # read, and the process ends in that run
        crash(svc)
    else:
        assert await until(lambda: said(svc) and idle(svc))
        await svc.stop()
    again = service(settings, MockLLM([]), monkeypatch)
    gate = again.app.sentinel
    assert gate.tainted_for(MAIN_THREAD) and not gate.tainted_for(side)
    assert again.clear_thread(MAIN_THREAD)
    await again.stop()
    last = service(settings, MockLLM([]), monkeypatch)
    assert not last.app.sentinel.tainted_for(MAIN_THREAD), "the chat is empty now"
    await last.stop()


@pytest.mark.parametrize(
    ("tool", "private"), [("diary__read", True), ("recall", True), ("web_search", False)]
)
async def test_a_chat_from_before_is_judged_by_the_tools_it_used(
    settings: Settings, monkeypatch: Any, tool: str, private: bool
) -> None:
    """A tool that is not there yet belongs to a service, and may have read anything."""
    svc = service(settings, MockLLM([LLMResponse(content="Ja.")]), monkeypatch)
    svc.send(MAIN_THREAD, "Hallo")
    assert await until(lambda: said(svc) and idle(svc))
    file = svc.threads[MAIN_THREAD].agent.session_file
    await svc.stop()
    data = json.loads(file.read_text("utf-8"))
    assert data.pop("private") is False
    call = step(tool, query="x").to_message()
    answer = Message.tool("found", call.tool_calls[0].id, tool)
    data["messages"] += [m.model_dump(mode="json") for m in (call, answer)]
    file.write_text(json.dumps(data), "utf-8")
    again = service(settings, MockLLM([]), monkeypatch)
    assert again.app.sentinel.tainted_for(MAIN_THREAD) is private
    await again.stop()


async def test_private_from_a_webhook_outlives_a_server_that_does_not_know_the_mark(
    settings: Settings, monkeypatch: Any
) -> None:
    """1.2.0 saves a conversation without ``private``. No tool in this one tells it either."""
    svc = service(settings, MockLLM([LLMResponse(content="Notiert.")]), monkeypatch)
    side = svc.create_thread("Neben").id
    hook = svc.app.triggers.create("hook", "Merk dir das", match="post", thread=side)
    note = json.dumps({"text": "Der Befund ist da", "private": True})
    svc.deliver_hook(hook.id, hook.secret, note, "application/json")
    assert await until(lambda: said(svc, side) and idle(svc, side))
    file = svc.threads[side].agent.session_file
    await svc.stop()
    data = json.loads(file.read_text("utf-8"))
    assert data.pop("private") is True
    assert sum("connected_context" in m["meta"] for m in data["messages"]) == 1
    data["messages"].append(Message.user("Weiter").model_dump(mode="json"))  # it went on there
    file.write_text(json.dumps(data), "utf-8")

    again = service(settings, MockLLM([]), monkeypatch)
    gate = again.app.sentinel
    assert gate.tainted_for(side) and not gate.tainted_for(MAIN_THREAD)
    # the message it stands with is deleted on a phone: the next save puts it with another
    agent = again.threads[side].agent
    agent.messages[:] = [m for m in agent.messages if "connected_context" not in m.meta]
    agent._save_session()
    assert agent.messages[-1].meta["connected_context"]
    assert again.clear_thread(side)
    await again.stop()
    last = service(settings, MockLLM([]), monkeypatch)
    assert not last.app.sentinel.tainted_for(side), "the chat is empty now"
    await last.stop()


async def test_the_steps_of_a_run_that_ends_carry_the_mark(
    settings: Settings, monkeypatch: Any
) -> None:
    llm = Gated()
    llm.script = [step("diary"), LLMResponse(content="Gelesen.")]
    svc = diary(settings, llm, monkeypatch)
    svc.send(MAIN_THREAD, "Lies mein Tagebuch")
    assert await until(lambda: llm.asked == 1)
    llm.gate.set()
    llm.gate.clear()
    assert await until(lambda: llm.asked == 2)
    file = svc.threads[MAIN_THREAD].agent.session_file
    crash(svc)
    rows = [json.loads(line) for line in journal_of(file).read_text("utf-8").splitlines()]
    assert sum("connected_context" in row["message"]["meta"] for row in rows) == 1

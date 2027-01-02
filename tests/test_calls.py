"""A call with Puck, tried with text and no sound: what was heard is what was said, work goes on
beside it under the same rights, and nothing hangs or is lost (nanomuse/server/calls.py)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

import pytest

from nanomuse import prompts
from nanomuse.config import Settings
from nanomuse.confirm import ConfirmNeeded
from nanomuse.llm.mock import MockLLM
from nanomuse.permissions import Kind
from nanomuse.schema import Function, LLMResponse, RiskLevel, Role, ToolCall, ToolResult, Whole
from nanomuse.sentinel import gate
from nanomuse.server import calls as calls_module
from nanomuse.server.calls import Call
from nanomuse.server.events import MAIN_THREAD
from nanomuse.server.service import MuseService
from nanomuse.tools.base import BaseTool, CallAssessment
from tests.test_confirm import opened, seal

MAIL = Whole(
    what="mail", to=["anna@example.com"], subject="Freitag", text="Hallo Anna, bis Freitag."
)


class Model(MockLLM):
    """Writes in pieces, and waits where a test wants it to: a list is a reply in pieces, an
    event in it a pause."""

    async def ask(self, messages: Any, tools: Any = None, **more: Any) -> LLMResponse:
        if not (self.script and isinstance(self.script[0], list)):
            return await super().ask(messages, tools, **more)
        self.calls.append({"messages": list(messages), "tools": tools})
        said = ""
        for piece in self.script.pop(0):  # type: ignore[union-attr]
            if isinstance(piece, asyncio.Event):
                await piece.wait()
                continue
            said += piece
            if on_delta := more.get("on_delta"):
                on_delta(piece)
            await asyncio.sleep(0)
        return LLMResponse(content=said)


class Step(BaseTool):
    """A step of a kind, that notes when it was really done."""

    name: str = "step"
    description: str = "does it"
    parameters: dict[str, Any] = {"type": "object", "properties": {}}
    kind: Kind = Kind.SEND
    loses: bool = True
    whole: Whole | None = MAIL
    done: int = 0
    go: Any = None

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(
            risk=RiskLevel.SENSITIVE,
            kind=self.kind,
            loses=self.kind == Kind.DESTROY and self.loses,
            summary=f"{self.name} now",
            whole=self.whole,
        )

    async def execute(self, **_: Any) -> ToolResult:
        if self.go is not None:
            await self.go.wait()
        self.done += 1
        return ToolResult(output=f"{self.name} is done")


def use(name: str, **args: Any) -> LLMResponse:
    call = ToolCall(function=Function(name=name, arguments=json.dumps(args)))
    return LLMResponse(content=None, tool_calls=[call])


@pytest.fixture()
async def svc(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[MuseService]:
    settings.agent.language = "de"
    service = MuseService(settings, llm=Model([]))
    monkeypatch.setattr(service, "ideas_due", lambda: False)
    service.pushed = []  # type: ignore[attr-defined]
    monkeypatch.setattr(
        service,
        "answer_ready",
        lambda thread, text, failed=False: service.pushed.append((thread, text, failed)),
    )
    yield service
    await service.stop()


async def until(what: Callable[[], Any], seconds: float = 5) -> Any:
    async with asyncio.timeout(seconds):
        while not (found := what()):
            await asyncio.sleep(0.005)
    return found


def llm(svc: MuseService) -> Any:
    return svc.app.llm


def main(svc: MuseService) -> Any:
    return svc.threads[MAIN_THREAD]


async def settled(svc: MuseService, thread: Any = None) -> None:
    thread = thread or main(svc)
    await until(lambda: not svc.has_run(thread) and not thread.stopping)
    await asyncio.sleep(0.02)


class Voice:
    """Stands for the voice service: takes what is to be said, and plays it when told to."""

    def __init__(self, call: Call):
        self.call = call
        self.waits: list[dict[str, Any]] = []
        self.played: list[str] = []
        self.other: list[dict[str, Any]] = []

    def take(self) -> None:
        while not self.call.out.empty():
            msg = self.call.out.get_nowait()
            if msg["kind"] == "say":
                self.waits.append(msg)
                continue
            if msg["kind"] == "hush":
                self.waits.clear()
            self.other.append(msg)

    def play(self, most: int = 99) -> list[str]:
        """Play up to so many sentences, and those that come of it."""
        now: list[str] = []
        self.take()
        while self.waits and len(now) < most:
            msg = self.waits.pop(0)
            now.append(msg["text"])
            self.call.said(msg["n"])
            self.take()
        self.played += now
        return now

    def part(self, share: float) -> None:
        self.take()
        self.call.said(self.waits[0]["n"], share)

    async def hears(self, words: str) -> str:
        def found() -> bool:
            self.play()
            return words in " ".join(self.played)

        await until(found)
        return " ".join(self.played)

    def got(self, kind: str) -> list[dict[str, Any]]:
        self.take()
        return [m for m in self.other if m["kind"] == kind]


FREE, ASKING = "auto", "ask"


def dial(svc: MuseService, mode: str = FREE, **more: Any) -> tuple[Call, Voice]:
    svc.settings.sentinel.mode = mode  # type: ignore[assignment]
    call = svc.calls.start(MAIN_THREAD, "de", **more)
    return call, Voice(call)


def replies(svc: MuseService, thread: str = MAIN_THREAD) -> list[dict[str, Any]]:
    return [e for e in svc.threads[thread].timeline.events if e["type"] == "assistant"]


def history(svc: MuseService) -> list[str]:
    return [m.content or "" for m in main(svc).agent.messages if m.role == Role.ASSISTANT]


# ---------------------------------------------------------------------- talking
async def test_a_reply_is_spoken_while_it_is_written(svc: MuseService) -> None:
    wait = asyncio.Event()
    llm(svc).script = [["Morgen um neun. Dann ", wait, "um elf [im Büro](https://example.com/x)."]]
    call, voice = dial(svc)
    call.heard("Was ist morgen?")
    await voice.hears("Morgen um neun.")
    assert main(svc).busy, "the first sentence sounds before the reply is finished"
    wait.set()
    assert "https" not in await voice.hears("um elf im Büro.")
    await settled(svc)
    [said], [asked] = (
        replies(svc),
        [e for e in main(svc).timeline.events if e["type"] == "user"],
    )
    assert said["text"].endswith("(https://example.com/x).") and said["via"] == "call"
    assert asked["text"] == "Was ist morgen?" and asked["via"] == "call"


async def test_a_running_reply_is_cut_to_what_was_heard(svc: MuseService) -> None:
    wait = asyncio.Event()
    llm(svc).script = [
        [
            "Eins ist da. Zwei Birnen und drei Äpfel liegen noch hier bei mir unten im Korb. Und ",
            wait,
            "mehr.",
        ],
        ["Gut."],
    ]
    call, voice = dial(svc)
    call.heard("Zähl auf.")
    await until(lambda: (voice.take(), len(voice.waits) == 2)[1])
    voice.play(1)
    call.interrupt()
    assert voice.got("hush") and not voice.waits
    await settled(svc)
    [cut] = replies(svc)
    assert cut["text"] == "Eins ist da." and cut["interrupted"]
    assert history(svc) == ["Eins ist da."]
    call.heard("Nur das Erste.")
    await voice.hears("Gut.")
    await settled(svc)
    sent = llm(svc).calls[-1]["messages"]
    assert "Birnen" not in " ".join(str(m.content) for m in sent)
    assert "interrupted" in str(sent[-1].content)
    assert not [e for e in main(svc).timeline.events if e["type"] == "notice"], "no stop notice"


async def test_a_finished_reply_is_cut_with_part_of_a_sentence(svc: MuseService) -> None:
    llm(svc).script = [["Eins ist da. Zwei Birnen liegen noch hier im Korb. Drei ist da."]]
    call, voice = dial(svc)
    call.heard("Zähl auf.")
    await settled(svc)
    voice.play(1)
    voice.part(0.3)
    event = replies(svc)[0]
    assert svc.calls.holds(event["id"])
    call.interrupt()
    assert replies(svc)[0]["text"] == "Eins ist da. Zwei Birnen"
    assert history(svc) == ["Eins ist da. Zwei Birnen"]
    assert not svc.calls.holds(event["id"])


async def test_a_reply_nobody_heard_was_not_said(svc: MuseService) -> None:
    llm(svc).script = [["Eins ist da."]]
    call, _voice = dial(svc)
    call.heard("Zähl auf.")
    await settled(svc)
    call.interrupt()
    assert not replies(svc) and not history(svc)


async def test_what_a_turn_did_stays_whole_when_its_reply_is_cut(svc: MuseService) -> None:
    look = Step(name="look", kind=Kind.READ, whole=None)
    svc.app.tools.add(look)
    with_words = use("look")
    with_words.content = "Ich sehe nach. Das dauert kurz."
    llm(svc).script = [with_words, use("terminate", status="success", summary="Alles gut. Ende.")]
    call, voice = dial(svc)
    call.heard("Sieh nach.")
    await settled(svc)
    assert look.done == 1
    voice.play(1)
    call.interrupt()
    messages = main(svc).agent.messages
    assert any(m.role == Role.TOOL and "look is done" in str(m.content) for m in messages)
    assert "Alles gut" not in json.dumps([m.model_dump(mode="json") for m in messages])
    assert [e["text"] for e in replies(svc)] == ["Ich sehe nach."]
    # every call still has its result, or a model server would refuse the history
    ids = {c.id for m in messages for c in m.tool_calls or []}
    assert ids == {m.tool_call_id for m in messages if m.role == Role.TOOL}


async def test_words_while_it_thinks_are_answered_together(svc: MuseService) -> None:
    llm(svc).script = [[asyncio.Event(), "Nie."], ["Beides."]]
    call, voice = dial(svc)
    call.heard("Wie wird das Wetter")
    await until(lambda: llm(svc).calls)
    call.heard("in Kiel?")
    await voice.hears("Beides.")
    asked = " ".join(str(m.content) for m in llm(svc).calls[-1]["messages"])
    assert "Wie wird das Wetter" in asked and "in Kiel?" in asked and len(replies(svc)) == 1


async def test_words_while_a_tool_works_do_not_break_it_off(svc: MuseService) -> None:
    go = asyncio.Event()
    look = Step(name="look", kind=Kind.READ, whole=None, go=go)
    svc.app.tools.add(look)
    llm(svc).script = [use("look"), ["Fertig."], ["Halt."]]
    call, voice = dial(svc)
    call.heard("Sieh nach.")
    await until(lambda: call._tools)
    call.heard("Und danach bitte kurz.")
    await asyncio.sleep(0.05)
    assert main(svc).busy and not main(svc).stopping
    go.set()
    await voice.hears("Fertig.")
    assert look.done == 1
    assert "danach bitte kurz" in str(llm(svc).calls[-1]["messages"])


async def test_stop_ends_even_a_tool(svc: MuseService) -> None:
    look = Step(name="look", kind=Kind.READ, whole=None, go=asyncio.Event())
    svc.app.tools.add(look)
    llm(svc).script = [use("look"), ["Gut, ich lasse es."]]
    call, voice = dial(svc)
    call.heard("Sieh nach.")
    await until(lambda: call._tools)
    call.heard("Stopp!")
    await voice.hears("ich lasse es")
    assert not look.done


async def test_a_question_of_puck_is_heard_and_answered(svc: MuseService) -> None:
    llm(svc).script = [use("ask_user", question="Welche Anna?"), ["Danke."]]
    call, voice = dial(svc)
    call.heard("Ruf Anna an.")
    await voice.hears("Welche Anna?")
    call.heard("Anna Berg.")
    await voice.hears("Danke.")
    assert "Anna Berg" in str(llm(svc).calls[-1]["messages"])


async def test_the_answers_are_read_and_the_spoken_one_counts(svc: MuseService) -> None:
    given = {"question": "Welche Anna?", "options": ["Anna Berg", "Anna Tal"]}
    llm(svc).script = [use("ask_user", **given), ["Danke."]]
    call, voice = dial(svc)
    call.heard("Ruf Anna an.")
    await voice.hears("Welche Anna?")
    await voice.hears("Anna Berg")
    await voice.hears("Anna Tal")
    call.heard("Anna Tal.")
    await voice.hears("Danke.")
    assert "It answers your question" in str(llm(svc).calls[-1]["messages"])
    assert svc.questions.open("main") is None


async def test_work_beside_a_call_asks_through_the_call(svc: MuseService) -> None:
    """Nobody answers in the chat it works in: the question is told here, and answered here."""
    call, voice = dial(svc)
    llm(svc).script = [use("ask_user", question="Welcher Laden?", options=["Nord", "Süd"])]
    svc.create_reminder("Blumen kaufen", at="2099-01-01T08:00:00+00:00", kind="task")
    svc.fire_reminder(svc.app.reminders.list("active")[0].id)
    await voice.hears("Welcher Laden?")
    assert svc.questions.count() == 0 and svc.questions.open("main") is None
    llm(svc).script = [["Gut, Nord."]]
    call.heard("Nord.")
    await voice.hears("Gut, Nord.")
    assert "Welcher Laden?" in str(llm(svc).calls[-1]["messages"])


async def test_a_table_alone_and_a_failure_are_not_silent(svc: MuseService) -> None:
    def broken(_: Any) -> LLMResponse:
        raise RuntimeError("no model")

    llm(svc).script = [["```\nx = 1\n```"], broken]
    call, voice = dial(svc)
    call.heard("Schreib Code.")
    await voice.hears("Die Antwort steht im Chat.")
    await settled(svc)
    call.heard("Noch einmal.")
    await voice.hears("Das hat nicht geklappt.")


# ---------------------------------------------------------------------- held back, and let go
async def test_a_reply_goes_to_other_devices_once_it_is_spoken(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm(svc).script = [["Eins. Zwei."]]
    call, voice = dial(svc)
    call.heard("Zähl.")
    await settled(svc)
    [event] = replies(svc)

    def goes_out() -> list[str]:
        return [str(row) for row in svc.sync._unsynced(main(svc), "c") if event["id"] in str(row)]

    assert svc.calls.holds(event["id"]) and not goes_out()
    voice.play()
    assert not svc.calls.holds(event["id"])
    assert goes_out()


async def test_hanging_up_cuts_nothing_and_tells_of_what_was_not_heard(svc: MuseService) -> None:
    llm(svc).script = [["Eins ist da. Zwei ist da."], ["Drei ist da."]]
    call, voice = dial(svc)
    call.heard("Zähl.")
    await settled(svc)
    voice.play(1)
    call.hang_up()
    assert replies(svc)[0]["text"] == "Eins ist da. Zwei ist da." and not svc.pushed
    assert voice.got("end") == [{"kind": "end", "reason": "hung_up"}]
    call.heard("Noch da?")
    assert len(llm(svc).calls) == 1, "nothing is taken after the end"
    call, voice = dial(svc)
    call.heard("Weiter.")
    await settled(svc)
    call.hang_up()
    assert svc.pushed == [(MAIN_THREAD, "Drei ist da.", False)]


async def test_a_run_that_ends_after_hanging_up_notifies(svc: MuseService) -> None:
    wait = asyncio.Event()
    llm(svc).script = [["Eins ist da. ", wait, "Zwei ist da."]]
    call, voice = dial(svc)
    call.heard("Zähl.")
    await voice.hears("Eins")
    call.hang_up()
    wait.set()
    await until(lambda: svc.pushed)
    assert svc.pushed == [(MAIN_THREAD, "Eins ist da. Zwei ist da.", False)]
    assert history(svc) == ["Eins ist da. Zwei ist da."]


async def test_a_call_ends_without_a_sign_of_the_voice(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is said and nothing is owed: what waits must not wait for ever."""
    monkeypatch.setattr(calls_module, "SILENT_S", 0.1)
    llm(svc).script = [["Der Wetterbericht."]]
    call, _voice = dial(svc)
    for _ in range(6):
        await asyncio.sleep(0.05)
        call.alive()
    assert not call.ended
    call.speaking(True)
    svc.send(MAIN_THREAD, "Wetterbericht", source="reminder", label="Routine: Wetter")
    await until(lambda: call.ended)
    assert call.ended == "lost" and svc.calls.call is None
    assert [text for _, text, _ in svc.pushed] == ["Der Wetterbericht."]


async def test_a_voice_that_is_there_and_plays_nothing_ends_the_call_too(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(calls_module, "STUCK_S", 0.1)
    llm(svc).script = [["Eins ist da."]]
    call, _voice = dial(svc)
    await asyncio.sleep(0.2)
    assert not call.ended, "nothing is owed"
    call.heard("Zähl.")
    await until(lambda: (call.alive(), call.ended)[1])
    assert call.ended == "lost"
    assert svc.pushed and not svc.calls.holds(replies(svc)[0]["id"])


async def test_a_call_ends_with_its_chat_and_with_the_next_call(svc: MuseService) -> None:
    other = svc.create_thread("Anderes")
    first = svc.calls.start(other.id)
    second, _ = dial(svc)
    assert first.ended == "replaced" and not second.ended
    third = svc.calls.start(other.id)
    svc.delete_thread(other.id)
    assert third.ended == "gone" and svc.calls.call is None and not svc.bus.listeners
    with pytest.raises(KeyError):
        svc.calls.start("t_nope")


# ---------------------------------------------------------------------- questions
async def ask_for(
    svc: MuseService, step: Step, words: str = "Sie wartet.", mode: str = FREE
) -> tuple[Call, Voice]:
    svc.app.tools.add(step)
    llm(svc).script = [use(step.name), [words]]
    call, voice = dial(svc, mode)
    call.heard("Mach das bitte.")
    await until(lambda: call.cards)
    return call, voice


async def test_a_mail_goes_only_with_the_button_after_all_of_it(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail, mode=ASKING)
    [card] = call.cards
    assert not call.yes(card, call._seen.get(card, "")), "nothing was read yet"
    await voice.hears("Hallo Anna, bis Freitag.")
    assert "anna@example.com" in " ".join(voice.played)
    [ready] = voice.got("ready")
    assert ready["card"] == card
    assert not call.yes(card, "0" * 64) and not mail.done
    llm(svc).script = [["Sie ist weg."]]
    assert call.yes(card, ready["seen"])
    await voice.hears("Sie ist weg.")
    assert mail.done == 1


async def test_a_no_by_the_button_is_said_and_the_model_knows(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail, mode=ASKING)
    await voice.hears("Hallo Anna, bis Freitag.")
    [ready] = voice.got("ready")
    assert ready["about"] and ready["about"] in " ".join(voice.played)
    assert not call.no("another") and call.no(ready["card"])
    await voice.hears(calls_module._LINES["refused"]["de"])
    assert not mail.done and not call.cards and not call.no(ready["card"])
    assert any("They said no" in told for told in call._told_model)


async def test_a_question_that_was_interrupted_gets_no_button(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail, "Gleich.", mode=ASKING)
    await until(lambda: (voice.play(1), any(w.get("card") for w in voice.waits))[1])
    [card] = call.cards
    call.interrupt()
    assert not voice.got("ready") and card not in call._seen
    # it is read again when they ask for it, and then there is one
    llm(svc).script = [use("waiting_step", action="read"), ["Gern."]]
    call.heard("Lies noch einmal vor.")
    await voice.hears("bis Freitag.")
    assert voice.got("ready") and not mail.done


async def test_on_the_other_levels_a_spoken_yes_sends_nothing(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail, mode=ASKING)
    await voice.hears("bis Freitag.")
    llm(svc).script = [["Dafür ist der Knopf da."]]
    call.heard("Ja, schick ab.")
    await voice.hears("Knopf")
    await settled(svc)
    assert not mail.done and call.cards
    llm(svc).script = [use("waiting_step", action="read"), ["Gern."], ["Gut, dann nicht."]]
    call.heard("Wie war die noch?")
    await until(lambda: (voice.play(), len(voice.got("ready")) == 2)[1])
    call.heard("Nein.")
    await voice.hears("dann nicht")
    assert not mail.done and not call.cards
    assert "They said no" in str(llm(svc).calls[-1]["messages"][-1].content)


@pytest.mark.parametrize("kind", [Kind.BUY, Kind.DESTROY])
async def test_buying_and_deleting_have_no_button(svc: MuseService, kind: Kind) -> None:
    step = Step(kind=kind, whole=None)
    call, voice = await ask_for(svc, step)
    await voice.hears("wartet in der App")
    [card] = call.cards
    assert not voice.got("ready")
    for seen in ("", "0" * 64):
        assert not call.yes(card, seen)
    llm(svc).script = [["Dafür musst du in die App."]]
    call.heard("Ja.")
    await voice.hears("in die App")
    assert not step.done
    llm(svc).script = [["Erledigt."]]
    assert svc.decide(card, True, on="iPhone"), "the app's own yes counts during a call too"
    await voice.hears("Erledigt.")
    assert "Das Ja ist angekommen." in " ".join(voice.played) and step.done == 1
    assert voice.got("card_over")[0]["status"] == "approved"


async def test_a_secret_is_never_read_out(svc: MuseService) -> None:
    whole = MAIL.model_copy(update={"text": "Dein Code lautet 482913."})
    call, voice = await ask_for(svc, Step(whole=whole))
    await voice.hears("wartet in der App")
    assert "482913" not in " ".join(voice.played) and not voice.got("ready")


async def test_a_no_from_elsewhere_silences_the_question(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail, "Gleich.")
    await until(lambda: (voice.play(1), any(w.get("card") for w in voice.waits))[1])
    [card] = call.cards
    svc.decide(card, False)
    assert "mit Nein beantwortet" in " ".join(voice.play()) and not mail.done


async def test_hanging_up_leaves_the_question_in_the_app(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    [card] = call.cards
    await settled(svc)
    call.hang_up()
    llm(svc).script = [["Sie ist weg."]]
    assert svc.decide(card, True)
    await until(lambda: any(e["text"] == "Sie ist weg." for e in replies(svc)))
    assert mail.done == 1


async def test_puck_withdraws_what_they_want_different(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    await voice.hears("senden?")
    llm(svc).script = [use("waiting_step", action="withdraw"), ["Was soll anders sein?"]]
    call.heard("Schreib lieber Samstag.")
    await voice.hears("anders sein?")
    assert not call.cards and not mail.done
    assert "mit Nein beantwortet" not in " ".join(voice.played), "they know, they said so"


async def test_nothing_new_begins_while_the_person_speaks(svc: MuseService) -> None:
    call, voice = await ask_for(svc, Step())
    call.speaking(True)
    await settled(svc)
    voice.play()
    assert call.cards and not any("anna" in said for said in voice.played)
    call.speaking(False)
    await voice.hears("senden?")


async def test_the_stop_button_silences_and_stops(svc: MuseService) -> None:
    llm(svc).script = [["Eins ist da. ", asyncio.Event()], ["Hier."]]
    call, voice = dial(svc)
    call.heard("Zähl.")
    await voice.hears("Eins ist da.")
    assert svc.stop_thread(MAIN_THREAD)
    await settled(svc)
    assert [e["text"] for e in replies(svc)] == ["Eins ist da."]
    # what is typed during a call is answered aloud too
    svc.send(MAIN_THREAD, "Bist du noch da?")
    await voice.hears("Hier.")


async def test_a_clear_yes_to_the_question_is_a_yes(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    said = await voice.hears("Mail an anna@example.com senden?")
    assert "Freitag" in said and "bis Freitag." not in said, "the text only when they want it"
    llm(svc).script = [["Sie ist weg."]]
    call.heard("Ja, bitte.")
    await voice.hears("Sie ist weg.")
    assert mail.done == 1 and len(llm(svc).calls) == 3, "the yes itself is no work for the model"
    shown = [e["text"] for e in main(svc).timeline.events if e["type"] == "user"]
    assert shown[-1] == "Ja, bitte."


async def test_a_yes_that_needs_a_proof_leaves_the_question_in_the_app_and_the_call_on(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    await voice.hears("senden?")

    def decide(*_: Any, **__: Any) -> bool:
        raise ValueError("this step needs a proof")

    monkeypatch.setattr(svc, "decide", decide)
    call.heard("Ja, bitte.")
    await voice.hears("Die Frage wartet in der App.")
    assert not call.ended and mail.done == 0 and svc.ui.pending_approvals
    monkeypatch.undo()
    llm(svc).script = [["Ja, ich höre dich."]]
    call.heard("Bist du noch da?")
    await voice.hears("Ja, ich höre dich.")


@pytest.mark.parametrize("words", ["Ja, aber schreib Samstag.", "Nein.", "Ja nicht!", "Wie bitte?"])
async def test_what_is_no_clear_yes_sends_nothing(svc: MuseService, words: str) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    await voice.hears("senden?")
    llm(svc).script = [["Gut."]]
    call.heard(words)
    await voice.hears("Gut.")
    assert not mail.done


async def test_a_yes_counts_only_right_after_its_question(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    await voice.hears("senden?")
    llm(svc).script = [["Soll ich auch das Licht ausmachen?"], ["Ist aus."]]
    call.heard("Moment, was war noch?")
    await voice.hears("Licht ausmachen?")
    await settled(svc)
    voice.play()
    call.heard("Ja.")
    await voice.hears("Ist aus.")
    assert not mail.done and call.cards, "that yes was for the light"


async def test_a_yes_while_the_last_words_are_spoken_counts(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    await until(lambda: (voice.play(1), any(w.get("card") for w in voice.waits))[1])
    while len(voice.waits) > 1:
        voice.play(1)
    voice.part(0.6)
    llm(svc).script = [["Sie ist weg."]]
    call.interrupt()
    call.heard("Ja.")
    await voice.hears("Sie ist weg.")
    assert mail.done == 1


async def test_all_of_a_mail_is_read_when_they_want_it(svc: MuseService) -> None:
    mail = Step()
    call, voice = await ask_for(svc, mail)
    await voice.hears("senden?")
    llm(svc).script = [use("waiting_step", action="read"), ["Gern."], ["Sie ist weg."]]
    call.heard("Lies sie mir ganz vor.")
    await voice.hears("bis Freitag.")
    await until(lambda: (voice.play(), call._just_read)[1])
    voice.play()
    call.heard("Ja.")
    await voice.hears("Sie ist weg.")
    assert mail.done == 1


async def test_what_has_no_words_of_its_own_can_be_allowed_too(svc: MuseService) -> None:
    step = Step(whole=None)
    call, voice = await ask_for(svc, step)
    await voice.hears("?")
    await until(lambda: (voice.play(), voice.got("ready"))[1])
    llm(svc).script = [["Erledigt."]]
    call.heard("Ja.")
    await voice.hears("Erledigt.")
    assert step.done == 1


# ---------------------------------------------------------------------- work beside
async def begin_beside(svc: MuseService, work: list[Any], **more: Any) -> tuple[Call, Voice, str]:
    call, voice = dial(svc, **more)
    llm(svc).script = [use("in_background", title="Zug", task="Finde einen Zug."), *work]
    call.heard("Such mir einen Zug.")
    await until(lambda: call.beside)
    return call, voice, next(iter(call.beside))


async def test_work_beside_returns_at_once_and_is_told(svc: MuseService) -> None:
    wait = asyncio.Event()
    both = [["Ich suche."], ["Ich suche."]]
    call, voice, child = await begin_beside(svc, both)
    llm(svc).script = [["Ich suche."], [wait, "Um acht fährt einer."]]
    await until(lambda: len(llm(svc).calls) == 3)
    await settled(svc)
    # whichever of the two asked first, the call is free while the other one waits
    assert not main(svc).busy
    await voice.hears("Ich suche.")
    asked = [c for c in llm(svc).calls if prompts.BESIDE_CALL in str(c["messages"][-1].content)]
    assert len(asked) == 1
    wait.set()
    await settled(svc, svc.threads[child])
    await voice.hears("Fertig: Zug.")
    assert not svc.pushed and history(svc)[-1].startswith("Fertig: Zug.")


async def test_work_that_ends_after_the_call_notifies(svc: MuseService) -> None:
    call, _voice, child = await begin_beside(svc, [["Um acht."], ["Um acht."]])
    call.hang_up()
    await settled(svc, svc.threads[child])
    await until(lambda: any(p[0] == child for p in svc.pushed))
    assert not any("Fertig" in text for text in history(svc))


async def test_work_that_fails_is_told_too(svc: MuseService) -> None:
    def broken(messages: Any) -> LLMResponse:
        if prompts.BESIDE_CALL in str(messages[-1].content):
            raise RuntimeError("no model")
        return LLMResponse(content="Ich suche.")

    _call, voice, _child = await begin_beside(svc, [broken, broken])
    await voice.hears("Nicht fertig geworden: Zug.")


async def test_work_beside_has_no_more_rights_than_the_call(svc: MuseService) -> None:
    mail = Step()
    svc.app.tools.add(mail)
    sentinel = svc.app.sentinel
    sentinel._tainted.add(MAIN_THREAD)
    call, voice = dial(svc)

    def answer(messages: Any) -> LLMResponse:
        text = " ".join(str(m.content) for m in messages)
        if prompts.BESIDE_CALL in text:
            return (
                LLMResponse(content="Geschickt.") if "step" in text and mail.done else use("step")
            )
        if len(messages) > 2 and messages[-1].role == Role.TOOL:
            return LLMResponse(content="Läuft.")
        return use("in_background", title="Mail", task="Schick die Mail.")

    llm(svc).script = [answer] * 4
    call.heard("Schick Anna die Mail nebenher.")
    child = await until(lambda: next(iter(call.beside), ""))
    assert child in sentinel._tainted
    await until(lambda: call.cards)
    await voice.hears("senden?")
    assert not mail.done
    [ready] = voice.got("ready")
    assert call.yes(ready["card"], ready["seen"])
    await voice.hears("Fertig: Mail.")
    assert mail.done == 1


async def test_only_so_much_goes_on_beside(svc: MuseService) -> None:
    wait = asyncio.Event()

    async def ask(messages: Any, tools: Any = None, **more: Any) -> LLMResponse:
        if prompts.BESIDE_CALL in str(messages[1].content):
            await wait.wait()
            return LLMResponse(content="Da.")
        if messages[-1].role == Role.TOOL:
            return LLMResponse(content=str(messages[-1].content))
        return use("in_background", title="Eins", task="Tu es.")

    llm(svc).ask = ask
    call, voice = dial(svc)
    for _ in range(calls_module.MOST_BESIDE + 1):
        call.heard("Noch eins.")
        await settled(svc)
        voice.play()
    assert len(call.beside) == calls_module.MOST_BESIDE
    assert "enough is under way" in " ".join(voice.played)
    wait.set()


def answer(words: dict[str, Any], otherwise: str = "Ja.") -> Callable[[Any], LLMResponse]:
    """Whoever asks first: a run is told by what stands in its messages."""

    def reply(messages: Any) -> LLMResponse:
        text = " ".join(str(m.content) for m in messages[1:])
        said = next((w for key, w in words.items() if key in text), otherwise)
        return said if isinstance(said, LLMResponse) else LLMResponse(content=said)

    return reply


async def test_a_routine_goes_on_beside_the_call_and_is_told(svc: MuseService) -> None:
    llm(svc).script = [answer({"Wetterbericht": "Morgen scheint die Sonne."})] * 2
    call, voice = dial(svc)
    svc.send(MAIN_THREAD, "Wetterbericht", source="reminder", label="Routine: Wetter")
    call.heard("Bist du da?")
    await voice.hears("Ja.")
    await voice.hears("Wetter: Morgen scheint die Sonne.")
    assert "Fertig" not in " ".join(voice.played) and not svc.pushed
    assert any("Sonne" in e["text"] for e in replies(svc)), "it stands in this chat too"


async def test_a_routine_with_nothing_to_say_says_nothing(svc: MuseService) -> None:
    llm(svc).script = [answer({"Wetterbericht": "[quiet] nichts Neues"})]
    call, voice = dial(svc)
    svc.send(MAIN_THREAD, "Wetterbericht", source="goal", label="Working on your goal: Wetter")
    [child] = call.beside
    await until(lambda: llm(svc).calls)
    await settled(svc, svc.threads[child])
    assert not voice.play() and not svc.pushed


@pytest.mark.parametrize("heard", [True, False])
async def test_a_reminder_is_told_in_the_next_pause_or_notified(
    svc: MuseService, heard: bool
) -> None:
    llm(svc).script = [use("terminate", status="success", summary="Die Tonne muss raus.")]
    call, voice = dial(svc)
    call.speaking(True)
    item = svc.app.reminders.create(
        "Tonne rausstellen", (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    )
    svc.fire_reminder(item.id)
    await until(lambda: call._later)
    assert not voice.play(), "not into their words"
    call.speaking(False)
    if heard:
        assert "Die Tonne muss raus." in await voice.hears("raus.")
    call.interrupt()
    assert bool(svc.pushed) is not heard
    assert replies(svc)[0]["text"] == "Die Tonne muss raus.", "it stays in the chat"


# ---------------------------------------------------------------------- very personal
def personal(svc: MuseService, words: str) -> Callable[[Any], LLMResponse]:
    """A reply after a tool whose results stay in the chat."""

    def reply(_: Any) -> LLMResponse:
        svc.ui.stays_here(MAIN_THREAD)
        return LLMResponse(content=words)

    return reply


@pytest.mark.parametrize(
    ("answer", "aloud", "asks_model"),
    [("Ja, bitte.", True, False), ("Nein.", False, False), ("bitte nicht", False, False),
     ("mach das nicht", False, True), ("Wie spät ist es?", False, True)],
)  # fmt: skip
async def test_a_very_personal_answer_asks_first(
    svc: MuseService, answer: str, aloud: bool, asks_model: bool
) -> None:
    llm(svc).script = [personal(svc, "Der Befund ist gut. Mehr nicht."), ["Nur so."]]
    call, voice = dial(svc, ASKING)
    call.heard("Was sagt der Arzt?")
    await voice.hears("Soll ich sie laut sagen?")
    await settled(svc)
    assert "Befund" not in " ".join(voice.played)
    call.heard(answer)
    await asyncio.sleep(0.05)
    await settled(svc)
    voice.play()
    assert ("Der Befund ist gut." in voice.played) is aloud
    assert (len(llm(svc).calls) == 2) is asks_model
    assert replies(svc)[0]["text"].startswith("Der Befund"), "it is in the chat in any case"


@pytest.mark.parametrize("how", [{"mode": ASKING, "private": True}, {"mode": FREE}])
async def test_with_headphones_or_on_the_free_level_nothing_is_asked(
    svc: MuseService, how: dict[str, Any]
) -> None:
    llm(svc).script = [personal(svc, "Der Befund ist gut.")]
    call, voice = dial(svc, **how)
    call.heard("Was sagt der Arzt?")
    assert "laut" not in await voice.hears("Der Befund ist gut.")


# ---------------------------------------------------------------------- what the model gets
async def test_a_call_keeps_the_beginning_of_every_request(svc: MuseService) -> None:
    llm(svc).script = [["Eins."], ["Zwei."], ["Drei."]]
    call, voice = dial(svc)
    for words in ("Hallo", "Und weiter?", "Noch etwas?"):
        call.heard(words)
        await settled(svc)
        voice.play()
    made = llm(svc).calls
    first, last = made[0], made[-1]
    assert first["tools"] == last["tools"]
    before = [m.model_dump() for m in first["messages"]]
    assert [m.model_dump() for m in last["messages"]][: len(before)] == before
    assert "said on the call" in str(last["messages"][-1].content)


async def test_a_call_and_the_chat_after_it_begin_alike(svc: MuseService) -> None:
    """A provider keeps what it has read from one to the other, a routine in between too."""
    llm(svc).script = [["Ja."], ["Erledigt."], ["Gern."]]
    call, _voice = dial(svc)
    call.heard("Hallo")
    await settled(svc)
    call.hang_up()
    svc.send(MAIN_THREAD, "Schreib die Nachrichten", source="routine", label="Nachrichten")
    await settled(svc)
    svc.send(MAIN_THREAD, "Danke")
    await settled(svc)
    made = llm(svc).calls
    assert len(made) == 3 and made[0]["tools"] == made[1]["tools"] == made[2]["tools"]
    for one, two in pairwise(made):
        before = [m.model_dump() for m in one["messages"]]
        assert [m.model_dump() for m in two["messages"]][: len(before)] == before
    assert ["said on the call" in str(m["messages"][-1].content) for m in made] == [
        True,
        False,
        False,
    ]
    assert "via" not in replies(svc)[-1]


@pytest.mark.parametrize("source", ["user", "routine", "goal", "feed", "device"])
async def test_what_is_for_calls_is_refused_elsewhere(svc: MuseService, source: str) -> None:
    llm(svc).script = [use("in_background", title="Zug", task="Finde einen Zug."), ["Fertig."]]
    before = set(svc.threads)
    svc.send(MAIN_THREAD, "Such mir einen Zug", source=source, label="Zug")
    await settled(svc)
    asked, told = llm(svc).calls
    assert "in_background" in {t["function"]["name"] for t in asked["tools"]}
    assert "nobody is on the phone here" in str(told["messages"][-1].content)
    assert set(svc.threads) == before


async def test_what_would_stop_the_talk_is_refused_on_a_call(svc: MuseService) -> None:
    step = Step(name="screen", kind=Kind.READ, on_call="never")
    svc.app.tools.add(step)
    llm(svc).script = [use("screen"), ["Das geht gerade nicht."], use("screen"), ["Ist auf."]]
    call, _voice = dial(svc)
    call.heard("Mach das auf.")
    await settled(svc)
    asked, told = llm(svc).calls
    assert "screen" in {t["function"]["name"] for t in asked["tools"]}
    assert "`in_background`" in str(told["messages"][-1].content) and step.done == 0
    call.hang_up()
    svc.send(MAIN_THREAD, "Und jetzt?")
    await settled(svc)
    assert step.done == 1


@pytest.mark.parametrize(
    ("words", "yes"),
    [("Ja.", True), ("Ja, bitte!", True), ("ja mach das", True), ("Ja, schick sie ab.", True),
     ("Yes, send it.", True), ("好的。", True), ("はい、お願いします。", True), ("Okay", True),
     ("Ja, aber morgen", False), ("Ja?", False), ("Bitte?", False), ("Ja nicht", False),
     ("mach das nicht", False), ("Ja und ruf Ben an", False), ("", False),
     ("Und hier die Nachrichten: ja", False)],
)  # fmt: skip
def test_only_a_yes_and_nothing_else_is_one(words: str, yes: bool) -> None:
    assert calls_module._yes(words) is yes


# ------------------------------------------------------------ questions that take a proof
PIN = "482-harbour"


async def tell(svc: MuseService, call: str, **body: Any) -> dict[str, Any]:
    """What a device says to the confirmation, sealed as it does it."""
    confirm = svc.ui.confirm
    assert confirm is not None
    sealed, back = seal(confirm.public()["key"], {"call": call, **body})
    return opened(await confirm.person(sealed), back)


async def prove(svc: MuseService, card: str) -> dict[str, Any]:
    shown = await tell(svc, "step", id=card)
    proof = {"kind": "pin", "pin": PIN}
    return await tell(svc, "confirm", id=card, nonce=shown["nonce"], proof=proof)


async def ask_with_pin(
    svc: MuseService, kind: Kind = Kind.BUY, mode: str = FREE
) -> tuple[Call, Voice, Step, str]:
    begun = await tell(svc, "begin", what="pin")
    assert (await tell(svc, "change", what="pin", pin=PIN, nonce=begun["nonce"]))["active"]
    step = Step(kind=kind, whole=None)
    call, voice = await ask_for(svc, step, mode=mode)
    [card] = call.cards
    return call, voice, step, card


@pytest.mark.parametrize("kind", [Kind.BUY, Kind.DESTROY])
@pytest.mark.parametrize("mode", [FREE, ASKING])
async def test_a_step_is_confirmed_in_the_app_while_the_call_goes_on(
    svc: MuseService, kind: Kind, mode: str
) -> None:
    call, voice, step, card = await ask_with_pin(svc, kind, mode)
    await voice.hears("Bestätige das bitte in der App, mit Face ID, Passkey oder PIN.")
    [shown] = voice.got("proof")
    assert (shown["card"], shown["yes"]) == (card, False) and shown["about"]
    assert not voice.got("ready")
    # the word alone brings up what confirms it, and does nothing
    call.heard("Ja, bitte.")
    await settled(svc)
    assert voice.got("proof")[-1]["yes"] is True and not step.done
    assert voice.play() == [
        "Bestätige das bitte in der App, mit Face ID, Passkey oder PIN.",
        "Ich bleibe dran.",
    ]
    with pytest.raises(ConfirmNeeded):
        call.yes(card, "")
    llm(svc).script = [["Erledigt."]]
    assert "error" not in await prove(svc, card)
    said = await voice.hears("Erledigt.")
    assert "Es ist bestätigt." in said and step.done == 1 and not call.ended
    assert voice.got("card_over")[0]["status"] == "approved"


async def test_what_is_refused_or_runs_out_is_said_and_the_talk_goes_on(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    call, voice, step, card = await ask_with_pin(svc)
    await voice.hears("Ich bleibe dran.")
    assert svc.decide(card, False, on="iPhone")
    await voice.hears("Es wurde mit Nein beantwortet.")
    monkeypatch.setattr(gate, "BACKGROUND_WAIT_S", 0.3)
    llm(svc).script = [use("step"), ["Sie wartet."]]
    call.heard("Kauf es doch.")
    await voice.hears("die Frage ist nicht mehr offen. Es ist nichts passiert.")
    assert voice.got("card_over")[-1]["status"] == "expired"
    llm(svc).script = [["Gern."]]
    call.heard("Dann erzähl mir etwas.")
    await voice.hears("Gern.")
    assert "It was not confirmed in time" in str(llm(svc).calls[-1]["messages"][-1].content)
    assert not step.done and not call.ended


async def test_a_yes_before_the_question_is_over_brings_it_up_too(svc: MuseService) -> None:
    call, voice, step, card = await ask_with_pin(svc)
    await until(lambda: (voice.play(1), any(w.get("card") for w in voice.waits))[1])
    call.heard("Ja.")
    [shown] = voice.got("proof")
    assert shown["card"] == card and shown["yes"] and not step.done
    llm(svc).script = [["Gut, dann nicht."]]
    call.heard("Nein.")
    await voice.hears("dann nicht")
    assert not call.cards and not step.done


async def test_a_locked_device_is_told_to_unlock_once(svc: MuseService) -> None:
    call, voice, _step, card = await ask_with_pin(svc)
    await voice.hears("Ich bleibe dran.")
    for _ in range(2):
        call.output(True, away=True)
        voice.play()
    assert " ".join(voice.played).count("Gerät entsperren") == 1
    call.output(True)
    svc.decide(card, False)


async def test_nothing_new_is_said_while_it_is_confirmed(svc: MuseService) -> None:
    call, voice, _step, card = await ask_with_pin(svc)
    await voice.hears("Ich bleibe dran.")
    call.output(False, confirming=True)
    assert call.confirming
    call.beside["t_other"] = "\0Wetter"
    call.done("t_other", "Es regnet.", False)
    assert not voice.play()
    call.output(False)
    await voice.hears("Es regnet.")
    # and it does not outlast the question, whatever the app says
    call.output(False, confirming=True)
    svc.decide(card, False)
    assert not call.confirming
    await voice.hears("mit Nein beantwortet")


async def test_a_damaged_setup_is_said_and_nothing_comes_up(svc: MuseService) -> None:
    confirm = svc.ui.confirm
    assert confirm is not None
    confirm.damaged = True
    call, voice = await ask_for(svc, Step(kind=Kind.BUY, whole=None))
    await voice.hears("ist beschädigt")
    assert not voice.got("proof") and not voice.got("ready") and not call.ended


@pytest.mark.parametrize("fails", [False, True])
async def test_a_slow_reminder_on_a_call_comes_once(
    svc: MuseService, monkeypatch: Any, fails: bool
) -> None:
    """The call has its own way of telling it; the clock for late ones stays out of that."""
    monkeypatch.setattr("nanomuse.server.service.REMINDER_WAIT_S", 0.02)
    monkeypatch.setattr("nanomuse.server.service.REMINDER_RUN_S", 0.02)
    gate, real = asyncio.Event(), llm(svc).ask

    async def slow(*args: Any, **kwargs: Any) -> LLMResponse:
        await gate.wait()
        if fails:
            raise RuntimeError("model down")
        return await real(*args, **kwargs)

    monkeypatch.setattr(llm(svc), "ask", slow)
    llm(svc).script = [use("terminate", status="success", summary="Die Tonne muss raus.")]
    call, voice = dial(svc)
    item = svc.app.reminders.create(
        "Tonne rausstellen", (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    )
    svc.fire_reminder(item.id)
    await asyncio.sleep(0.2)
    assert not replies(svc) and not svc.pushed
    gate.set()
    words = "Tonne rausstellen" if fails else "Die Tonne muss raus."
    assert words in await voice.hears(words.rsplit(" ", 1)[-1])
    await asyncio.sleep(0.1)
    assert [r["text"] for r in replies(svc)] == [words] and not svc.pushed
    assert svc.app.reminders.get(item.id).fired == 1

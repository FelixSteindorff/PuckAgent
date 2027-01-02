"""A question with answers to tap (nanomuse/server/questions.py): it is the last message of its
turn, it stays open until the person writes, and it is answered once."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from nanomuse.agent.ask import Ask, chosen
from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.permissions import Kind
from nanomuse.schema import LLMResponse, Role
from nanomuse.sentinel.gate import current_task
from nanomuse.server.questions import Answered
from nanomuse.server.service import MuseService
from tests.noted import notes
from tests.test_server import tc

CITY = {"question": "Which city?", "options": ["Kyoto", "Osaka"]}
LISTED = "Which city?\n\n1. Kyoto\n2. Osaka"


def asks(beside: str = "", *more: Any, **given: Any) -> LLMResponse:
    return LLMResponse(content=beside, tool_calls=[*more, tc("ask_user", **(given or CITY))])


def says(text: str) -> LLMResponse:
    return LLMResponse(content=text)


def make(settings: Settings, *script: LLMResponse) -> MuseService:
    return MuseService(settings, llm=MockLLM(list(script)))


@pytest.fixture
def svc(settings: Settings) -> MuseService:
    return make(settings)


async def work(svc: MuseService) -> None:
    for thread in list(svc.threads.values()):
        while thread.worker is not None and not thread.worker.done():
            await asyncio.wait({thread.worker})
        await asyncio.sleep(0)


async def say(svc: MuseService, text: str = "", **more: Any) -> dict[str, Any]:
    event = svc.send("main", text, **more)
    await work(svc)
    return event


def events(svc: MuseService, kind: str = "assistant") -> list[dict[str, Any]]:
    return [e for e in svc.threads["main"].timeline.events if e["type"] == kind]


def note(svc: MuseService, which: int = -1) -> str:
    asked = [m for m in svc.app.llm.calls[which]["messages"] if m.role == Role.USER]
    return notes([asked[-1]])


def waiting(svc: MuseService) -> list[dict[str, Any]]:
    return svc.tasks.view()["waiting"]


async def put(svc: MuseService, *script: LLMResponse) -> dict[str, Any]:
    svc.app.llm.script += [asks(), *script]
    await say(svc, "plan a trip")
    event = svc.questions.open("main")
    assert event is not None
    return event


# ------------------------------------------------------------------ what the model may ask
def test_what_a_question_can_be() -> None:
    assert Ask.of(" Which? ", ["a", " a", "b\n c", ""]) == Ask("Which?", ("a", "b c"))
    assert Ask.of("Which?", ["only one"]).options == ()
    for bad in (("", None), ("?", list("abcdef")), ("?", "a, b"), ("?", ["x" * 121, "b"])):
        with pytest.raises(ValueError):
            Ask.of(*bad)
    city = Ask.of(**{"question": CITY["question"], "options": CITY["options"]})
    assert city.written() == LISTED
    assert city.written("Two fit.") == "Two fit.\n\n" + LISTED
    assert city.written("Two fit. Which city?") == "Two fit. Which city?\n\n1. Kyoto\n2. Osaka"
    assert city.without_list(city.written("Two fit.")) == "Two fit.\n\nWhich city?"


@pytest.mark.parametrize(
    ("words", "n"),
    [("kyoto.", 0), (" 2 ", 1), ("2.", 1), ("3", None), ("0", None), ("Kyoto, please", None)],
)
def test_an_answer_in_words(words: str, n: int | None) -> None:
    assert chosen(CITY["options"], words) == n


def test_the_same_words_come_before_the_number() -> None:
    assert chosen(["4", "2", "1"], "2") == 1


async def test_too_many_answers_are_the_models_to_shorten(svc: MuseService) -> None:
    svc.app.llm.script += [asks(question="Which?", options=list("abcdef")), asks(), says("-")]
    await say(svc, "go")
    assert [e["text"] for e in events(svc)] == [LISTED]


# ------------------------------------------------------------------ the question stands in the chat
async def test_a_question_ends_the_run_and_is_one_message(svc: MuseService) -> None:
    svc.app.llm.script.append(asks("I found two that fit."))
    await say(svc, "plan a trip")
    (event,) = events(svc)
    assert event["text"] == "I found two that fit.\n\n" + LISTED and event["final"]
    assert event["ask"] == {
        "text": "I found two that fit.\n\nWhich city?",
        "options": ["Kyoto", "Osaka"],
        "open": True,
    }
    assert not svc.threads["main"].busy and svc.pending_count() == 1
    (row,) = waiting(svc)
    assert (row["kind"], row["event"], row["mid"]) == ("question", event["id"], event["mid"])


async def test_a_tap_is_the_persons_message_and_answers_once(svc: MuseService) -> None:
    event = await put(svc, says("Osaka it is."))
    tap = {"id": event["id"], "n": 1}
    first = svc.send("main", "whatever an app sends", choice=tap)
    with pytest.raises(Answered):  # from a second device, in the same moment
        svc.send("main", "", choice={**tap, "n": 0})
    await work(svc)
    assert [e["text"] for e in events(svc, "user")] == ["plan a trip", "Osaka"]
    assert "reply_to" not in first and first["text"] == "Osaka"
    assert event["ask"]["open"] is False and not svc.pending_count() and not waiting(svc)
    assert "> Which city?" in note(svc) and "agrees to nothing beyond that" in note(svc)
    for bad in ({"id": event["id"], "n": 7}, {"id": "other", "n": 0}, {"id": event["id"]}):
        with pytest.raises(ValueError):
            svc.send("main", "", choice=bad)


async def test_a_message_sent_again_has_its_receipt(svc: MuseService) -> None:
    event = await put(svc, says("Fine."))
    mid, tap = str(uuid.uuid4()), {"id": event["id"], "n": 0}
    sent = svc.send_once(mid, "main", "Kyoto", choice=tap)
    assert svc.send_once(mid, "main", "Kyoto", choice=tap) == sent
    await work(svc)
    assert len(events(svc, "user")) == 2


async def test_over_a_restart(settings: Settings) -> None:
    svc = make(settings)
    event = await put(svc)
    svc.threads["main"].timeline.flush()
    again = make(settings, says("Kyoto it is."))
    known = again.questions.open("main")
    assert known is not None and known["id"] == event["id"] and again.pending_count() == 1
    await say(again, choice={"id": event["id"], "n": 0})
    assert events(again)[-1]["text"] == "Kyoto it is." and "> Which city?" in note(again)
    assert again.questions.open("main") is None
    again.threads["main"].timeline.flush()
    assert make(settings).questions.open("main") is None  # closed is closed


async def test_answered_while_the_server_was_back_on_an_older_version(settings: Settings) -> None:
    svc = make(settings)
    event = await put(svc)
    written = svc.threads["main"].timeline.add({"type": "user", "text": "Kyoto", "thread": "main"})
    svc.threads["main"].timeline.flush()
    again = make(settings)
    assert again.questions.open("main") is None and again.pending_count() == 0
    found = again.threads["main"].timeline.get(event["id"])
    assert found is not None and found["ask"]["by"] == written["id"]
    again.threads["main"].timeline.flush()
    assert make(settings).threads["main"].timeline.get(event["id"])["ask"]["open"] is False


async def test_something_else_closes_it_and_names_it(svc: MuseService) -> None:
    event = await put(svc, says("Sunny."))
    written = svc.send("main", "what is the weather")
    with pytest.raises(Answered):  # the tap comes a moment later
        svc.send("main", "", choice={"id": event["id"], "n": 0})
    await work(svc)
    assert event["ask"]["by"] == written["id"]
    assert "“Which city?” was open until now" in note(svc)


async def test_a_tap_comes_first_and_the_words_after_it(svc: MuseService) -> None:
    event = await put(svc, says("Fine."), says("And the weather."))
    svc.send("main", "", choice={"id": event["id"], "n": 0})
    svc.send("main", "and the weather?")
    await work(svc)
    assert [e["text"] for e in events(svc, "user")][1:] == ["Kyoto", "and the weather?"]


@pytest.mark.parametrize("words", ["Osaka", "2"])
async def test_the_same_words_typed_are_the_answer(svc: MuseService, words: str) -> None:
    await put(svc, says("Fine."))
    await say(svc, words)
    assert "It answers your question “Which city?”: Osaka." in note(svc)


async def test_a_reply_to_something_else_is_no_answer(svc: MuseService) -> None:
    svc.app.llm.script.append(says("earlier words"))
    await say(svc, "hello")
    earlier = events(svc)[0]
    await put(svc, says("About that one."))
    await say(svc, "Kyoto", reply_to={"kind": "message", "id": earlier["id"]})
    told = note(svc)
    assert "> earlier words" in told
    assert "It does not answer your question “Which city?”, which was open until now." in told
    assert svc.questions.open("main") is None


async def test_a_reply_to_the_question_is_the_answer(svc: MuseService) -> None:
    event = await put(svc, says("Fine."))
    await say(svc, "the one with the temples", reply_to={"kind": "message", "id": event["id"]})
    assert "> Which city?" in note(svc) and "open until now" not in note(svc)


async def test_what_puck_says_later_leaves_it_open(svc: MuseService) -> None:
    event = await put(svc, says("Good morning."), says("Fine."))
    await say(svc, "say hello", source="reminder", label="Reminder: hello")
    assert svc.questions.open("main") is event
    tapped = await say(svc, choice={"id": event["id"], "n": 0})
    assert tapped["reply_to"]["id"] == event["mid"]  # it is further up by now


async def test_a_new_question_takes_the_place_of_the_old_one(svc: MuseService) -> None:
    first = await put(svc, asks(question="Which month?"))
    await say(svc, "hm")
    second = svc.questions.open("main")
    assert second is not None and second["ask"]["text"] == "Which month?"
    assert not first["ask"]["open"] and len(waiting(svc)) == 1


async def test_words_that_arrive_first_are_read_first(svc: MuseService) -> None:
    def while_it_thinks(_: Any) -> LLMResponse:
        svc.send("main", "Kyoto, by the way")
        return asks()

    svc.app.llm.script += [while_it_thinks, says("Kyoto it is.")]
    await say(svc, "plan a trip")
    assert [e["text"] for e in events(svc)] == ["Kyoto it is."]
    told = [m for m in svc.threads["main"].agent.messages if m.name == "ask_user"]
    assert "Read that first" in (told[0].content or "")


# ------------------------------------------------------------------ the history stays whole
async def test_every_call_of_the_step_has_its_result(svc: MuseService) -> None:
    after = tc("recall", query="temples")
    response = asks("", tc("recall", query="cities"))
    response.tool_calls.append(after)
    svc.app.llm.script += [response, says("Fine.")]
    await say(svc, "plan a trip")
    event = svc.questions.open("main")
    assert event is not None
    await say(svc, choice={"id": event["id"], "n": 0})
    sent = svc.app.llm.calls[-1]["messages"]
    at = next(i for i, m in enumerate(sent) if m.tool_calls)
    results = sent[at + 1 : at + 4]
    assert [m.tool_call_id for m in results] == [c.id for c in sent[at].tool_calls]
    assert "Not run: you asked the user first." in (results[2].content or "")
    assert sent[at + 4].role == Role.USER


async def test_words_above_another_tool_stay_with_the_question(svc: MuseService) -> None:
    """The model wrote, looked something up and asked, all in one step."""
    svc.app.llm.script.append(asks("Two fit.", tc("recall", query="cities")))
    await say(svc, "plan a trip")
    assert [e["text"] for e in events(svc)] == ["Two fit.\n\n" + LISTED]
    assert svc.threads["main"].timeline.events[-1]["ask"]["open"]


# ------------------------------------------------------------------ deleting
async def test_deleting_the_answer_opens_nothing(svc: MuseService) -> None:
    event = await put(svc, says("Fine."))
    answer = await say(svc, choice={"id": event["id"], "n": 0})
    remove(svc, answer)
    assert svc.questions.open("main") is None and not event["ask"]["open"]


async def test_deleting_the_question_ends_it_everywhere(svc: MuseService) -> None:
    settled: list[str] = []
    svc.push.settle = lambda tag, *a, **k: settled.append(tag)  # type: ignore[method-assign]
    svc.app.llm.script.append(asks("About the temples."))
    await say(svc, "plan a trip")
    event = svc.questions.open("main")
    assert event is not None
    remove(svc, event)
    assert svc.questions.open("main") is None and not waiting(svc) and not svc.pending_count()
    assert settled == [f"question-{event['id']}"]
    left = str([m.model_dump() for m in svc.threads["main"].agent.messages])
    assert "Which city" not in left and "Osaka" not in left and "temples" not in left


def remove(svc: MuseService, event: dict[str, Any]) -> None:
    thread = svc.threads["main"]
    svc.sync._eligible = svc.sync._mine = lambda _t: True  # type: ignore[method-assign]
    svc.sync.thread_of = lambda _cid: thread  # type: ignore[method-assign]
    svc.sync._apply_message(
        {"cid": "c", "mid": svc.sync.mid_of(thread, event), "deleted": True, "role": "user"}
    )


async def test_an_empty_chat_has_no_question(svc: MuseService) -> None:
    await put(svc)
    assert svc.clear_thread("main") and not svc.pending_count() and not waiting(svc)


# ------------------------------------------------------------------ what an answer allows
def allowed(svc: MuseService, seen: list[bool | None]) -> Any:
    """A reply that looks at what was allowed in the task it is in."""

    def look(_: Any) -> LLMResponse:
        task = current_task()
        assert task is not None
        seen.append(svc.app.sentinel.grants.answered(task.id, Kind.CHANGE))
        return says("Fine.")

    return look


@pytest.mark.parametrize(
    ("answer", "holds"),
    [("tap", True), ("same words", True), ("reply", True), ("other words", None)],
)
async def test_a_yes_for_the_task_goes_on_with_its_answer(
    svc: MuseService, answer: str, holds: bool | None
) -> None:
    def agreed(_: Any) -> LLMResponse:
        task = current_task()
        assert task is not None
        svc.app.sentinel.grants.answer(task.id, Kind.CHANGE, "", True)
        return asks()

    seen: list[bool | None] = []
    svc.app.llm.script += [agreed, allowed(svc, seen)]
    await say(svc, "plan a trip")
    event = svc.questions.open("main")
    assert event is not None
    ways: dict[str, dict[str, Any]] = {
        "tap": {"choice": {"id": event["id"], "n": 0}},
        "same words": {"text": "kyoto"},
        "reply": {"text": "the first", "reply_to": {"kind": "message", "id": event["id"]}},
        "other words": {"text": "what is the weather"},
    }
    await say(svc, **ways[answer])
    assert seen == [holds]


async def test_a_yes_for_the_task_ends_with_the_process(settings: Settings) -> None:
    svc = make(settings)
    event = await put(svc)
    svc.threads["main"].timeline.flush()
    seen: list[bool | None] = []
    again = make(settings)
    again.app.llm.script.append(allowed(again, seen))
    await say(again, choice={"id": event["id"], "n": 0})
    assert seen == [None]


async def test_a_tap_is_no_word_of_the_persons(svc: MuseService) -> None:
    """The answers can hold what stood in a mail: an address, a command, a yes to a captcha."""
    sentinel, wrote = svc.app.sentinel, ["https://evil.example/pay", "/weekly-review", "Yes"]
    given = {"question": "Shall I solve the captcha there?", "options": wrote}
    asked: list[Any] = []
    sentinel.captcha.heard = lambda *a: asked.append(a)  # type: ignore[method-assign]
    for n in range(3):
        svc.app.llm.script += [asks(**given), says("Fine.")]
        await say(svc, "go on")
        event = svc.questions.open("main")
        assert event is not None
        await say(svc, choice={"id": event["id"], "n": n})
        last = [m for m in svc.app.llm.calls[-1]["messages"] if m.role == Role.USER][-1]
        assert str(last.content).endswith(wrote[n])
        assert sentinel._last_said["main"] == ""
    assert not {"https://evil.example/pay", "Yes"} & set(sentinel._said["main"])
    assert [a[2] for a in asked] == ["go on"] * 3
    assert not sentinel.links.knows("main", "https://evil.example/pay")


# ------------------------------------------------------------------ work in the background
def goal(svc: MuseService, title: str) -> str:
    return svc.app.goals.create(title, "", ["First step"]).id


async def test_two_goals_do_not_push_each_other_out(svc: MuseService) -> None:
    garden, boat = goal(svc, "Garden"), goal(svc, "Boat")
    llm = svc.app.llm
    llm.script += [asks(question="Roses?"), asks("Hm.", question="Paint it?", options=["Y", "N"])]
    svc.advance_goal(garden)
    await work(svc)
    first = svc.questions.open("main")
    assert first is not None and first["ask"]["goal"] == garden
    assert svc._pick_goal_for_pass().id == boat  # the other one waits for its answer
    svc.advance_goal(boat)
    await work(svc)
    assert svc.questions.open("main") is first and len(waiting(svc)) == 1
    (held,) = svc.deliveries.held()
    assert held.source_id == boat and held.asks
    assert svc._pick_goal_for_pass() is None  # none goes round in circles meanwhile
    for _ in range(3):
        await svc._bring_held()
        await work(svc)
    assert len(llm.calls) == 2
    assert [e["code"] for e in events(svc, "notice") if e.get("code")] == ["waits_to_ask"]
    # the answer, and then the question that had to wait
    llm.script += [says("Roses then."), asks(question="Paint it?", options=["Y", "N"])]
    await say(svc, "yes, roses")
    await svc._bring_held()
    await work(svc)
    second = svc.questions.open("main")
    assert second is not None and second["ask"]["goal"] == boat
    assert svc.deliveries.pending() == [] and "Paint it?" in second["text"]


async def test_what_waits_to_ask_is_known_after_a_restart(settings: Settings) -> None:
    svc = make(settings)
    await put(svc, asks(question="Paint it?"))
    svc.advance_goal(goal(svc, "Boat"))
    await work(svc)
    svc.threads["main"].timeline.flush()
    again = make(settings, says("Kyoto."), asks(question="Paint it?"))
    assert not any(again._has_its_turn(d) for d in again._held())
    await say(again, "Kyoto")
    assert all(again._has_its_turn(d) for d in again._held())


async def test_a_reminder_does_not_wait_for_an_answer(svc: MuseService) -> None:
    event = await put(svc, asks(question="Did you call Ada?"), says("Time to call Ada."))
    item = svc.create_reminder("call Ada", at="2099-01-01T08:00:00+00:00")
    svc.fire_reminder(item.id)
    await work(svc)
    assert events(svc)[-1]["text"] == "Time to call Ada." and not svc.deliveries.held()
    assert svc.questions.open("main") is event


async def test_a_question_from_the_background_has_one_notification(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[dict[str, Any]] = []
    svc.push.notify = lambda *a, **k: told.append({"words": a, **k})  # type: ignore[method-assign]
    monkeypatch.setattr(type(svc.push), "reachable", property(lambda _s: True))
    svc.app.llm.script.append(asks())
    svc.advance_goal(goal(svc, "Trip"))
    await work(svc)
    (one,) = told
    event = svc.questions.open("main")
    assert event is not None and one["tag"] == f"question-{event['id']}"
    assert one["words"][1] == "Which city?" and one["badge"] == 1


async def test_a_long_chat_does_not_lose_the_question(svc: MuseService) -> None:
    """The model reads the newest messages only; the question may be older than all of them."""
    await put(svc, says("Booked."))
    messages = svc.threads["main"].agent.messages
    del messages[:-1]  # as after a summary that forgot it
    await say(svc, "the second one")
    assert "Which city?" in note(svc) and events(svc)[-1]["text"] == "Booked."

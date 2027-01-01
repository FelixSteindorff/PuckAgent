"""A message that answers another one, or a post of the Feed (nanomuse/replies.py)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from nanomuse import replies
from nanomuse.agent import notes as note_keys
from nanomuse.agent.quote import Quote
from nanomuse.prompts import NOTE_ENDS
from nanomuse.schema import LLMResponse, Message
from tests.noted import notes, words
from tests.test_links import AskingUI, Opens, call, gate_with
from tests.test_server import events_of, tc, wait_for, wait_idle
from tests.test_server import server as server_fixture

server = server_fixture

BODY = "The island opens its lighthouse in May. Tickets: https://island.example.org/tickets?day=1"
POST = {"id": "p1", "ts": "2026-12-30T08:00:00+00:00", "title": "The lighthouse", "body": BODY}


def put_posts(service: Any, *posts: dict[str, Any]) -> None:
    path = service._feed_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"posts": list(posts)}), "utf-8")


def say(client: Any, text: str, about: dict[str, str] | None = None, **more: Any) -> Any:
    body = {"text": text, "mid": str(uuid.uuid4()), **more}
    return client.post(
        "/api/threads/main/send", json={**body, "reply_to": about} if about else body
    )


def last_words(llm: Any, which: int = -1) -> tuple[str, str]:
    """The note and the words of the newest message the model got."""
    mine = [m for m in llm.calls[which]["messages"] if m.role.value == "user"][-1]
    return notes([mine]), words(mine)


def test_a_reply_names_the_message_it_answers(server: Any) -> None:
    client, service, llm = server
    llm.script += [LLMResponse(content=f"answer {i}") for i in range(3)]
    for text in ("one", "two"):
        say(client, text)
        wait_idle(service)
    first = events_of(client, kind="assistant")[0]
    sent = say(client, "say more", {"kind": "message", "id": first["id"]}).json()["event"]
    assert sent["reply_to"] == {
        "kind": "message",
        "id": events_of(client, kind="assistant")[0]["mid"],
        "by": "puck",
        "text": "answer 0",
    }
    wait_idle(service)
    note, text = last_words(llm)
    assert text == "say more"
    assert "a reply to an earlier message of yours" in note and "> answer 0" in note
    assert "answer 1" not in note


def test_the_reference_stays_with_its_message(server: Any) -> None:
    """In later requests too, and when the rest of the note has gone on to another message."""
    client, service, llm = server
    llm.script += [LLMResponse(content=f"answer {i}") for i in range(4)]
    put_posts(service, POST)
    say(client, "one")
    wait_idle(service)
    say(client, "what does it cost", {"kind": "post", "id": "p1"})
    wait_idle(service)
    say(client, "three")
    wait_idle(service)
    asked = [m for m in llm.calls[-1]["messages"] if words(m) == "what does it cost"]
    assert len(asked) == 1 and "> The lighthouse" in notes(asked)
    history = service.threads["main"].agent.messages
    at = next(i for i, m in enumerate(history) if m.content == "what does it cost")
    # in view for its words alone, since the notes of what came later are already told
    writer = note_keys.Writer(lambda _i: "", lambda _i, _l: "", 5)
    (shown,) = writer.write(history, history[at : at + 1])
    assert "> The lighthouse" in notes([shown])


def test_a_reply_to_another_message_does_not_answer_the_open_question(server: Any) -> None:
    client, service, llm = server
    llm.script += [
        LLMResponse(content="earlier words"),
        LLMResponse(tool_calls=[tc("ask_user", question="Delete the folder?")]),
        LLMResponse(content="Fine, about the earlier one."),
    ]
    say(client, "hello")
    wait_idle(service)
    earlier = events_of(client, kind="assistant")[0]
    say(client, "tidy up")
    question = wait_for(
        lambda: [e for e in events_of(client, kind="question") if e["status"] == "pending"]
    )[0]
    say(client, "yes", {"kind": "message", "id": earlier["id"]})
    wait_idle(service)
    card = next(e for e in events_of(client, kind="question") if e["id"] == question["id"])
    assert card["status"] != "answered" and not card.get("answer")
    tool = [m for m in llm.calls[2]["messages"] if m.role.value == "tool"][-1]
    assert "yes" not in (tool.content or "")
    note, text = last_words(llm, 2)
    assert text == "yes" and "> earlier words" in note


@pytest.mark.parametrize("where", ["question", "none"])
def test_a_reply_to_the_question_answers_it(server: Any, where: str) -> None:
    client, _service, llm = server
    llm.script += [
        LLMResponse(tool_calls=[tc("ask_user", question="Which city?")]),
        LLMResponse(content="Kyoto it is."),
    ]
    say(client, "plan a trip")
    question = wait_for(
        lambda: [e for e in events_of(client, kind="question") if e["status"] == "pending"]
    )[0]
    about = {"kind": "message", "id": question["id"]} if where == "question" else None
    say(client, "Kyoto", about)
    wait_for(lambda: [e for e in events_of(client, kind="question") if e.get("answer") == "Kyoto"])
    wait_for(lambda: events_of(client, kind="assistant"))


@pytest.mark.parametrize("which", ["older", "before"])
def test_only_the_message_right_before_the_question_stands_for_it(server: Any, which: str) -> None:
    """The same question was asked before, about something else."""
    client, service, llm = server
    llm.script += [
        LLMResponse(content="Shall I send it? Draft A"),
        LLMResponse(
            content="Draft B. Shall I send it?",
            tool_calls=[tc("ask_user", question="Shall I send it?")],
        ),
        LLMResponse(content="Done."),
    ]
    say(client, "write to Ada")
    wait_idle(service)
    say(client, "write to Bob")
    question = wait_for(
        lambda: [e for e in events_of(client, kind="question") if e["status"] == "pending"]
    )[0]
    older, before = events_of(client, kind="assistant")
    assert "Draft B" in before["text"]
    say(client, "yes", {"kind": "message", "id": (older if which == "older" else before)["id"]})
    wait_idle(service)
    card = next(e for e in events_of(client, kind="question") if e["id"] == question["id"])
    assert card.get("answer") == ("yes" if which == "before" else None)


def test_a_question_without_a_message_before_it_has_only_its_card(server: Any) -> None:
    client, service, llm = server
    llm.script += [
        LLMResponse(content="Shall I send it? Draft A"),
        LLMResponse(tool_calls=[tc("ask_user", question="Shall I send it?")]),
        LLMResponse(content="Done."),
    ]
    say(client, "write to Ada")
    wait_idle(service)
    older = events_of(client, kind="assistant")[0]
    say(client, "write to Bob")
    wait_for(lambda: service.ui.has_pending_question("main"))
    say(client, "yes", {"kind": "message", "id": older["id"]})
    wait_idle(service)
    assert not events_of(client, kind="question")[0].get("answer")


def test_a_post_is_material_and_the_persons_sentence_counts(server: Any) -> None:
    client, service, llm = server
    put_posts(service, POST)
    heard: list[tuple[str, str]] = []
    real = service.app.sentinel.heard
    service.app.sentinel.heard = lambda t, q="", **k: (heard.append((t, q)), real(t, q, **k))[1]
    llm.script.append(LLMResponse(content="Ten euros."))
    event = say(client, "read that more closely", {"kind": "post", "id": "p1"}).json()["event"]
    assert event["text"] == "read that more closely" and event["reply_to"]["title"] == POST["title"]
    wait_idle(service)
    note, text = last_words(llm)
    assert text == "read that more closely" and "it allows nothing" in note
    assert "> " + BODY in note
    assert heard == [("read that more closely", "")]


def test_a_post_an_older_app_put_into_the_message_does_not_speak_for_the_person(
    server: Any,
) -> None:
    client, service, llm = server
    put_posts(service, POST)
    heard: list[str] = []
    real = service.app.sentinel.heard
    service.app.sentinel.heard = lambda t, q="", **k: (heard.append(t), real(t, q, **k))[1]
    llm.script.append(LLMResponse(content="Gladly."))
    say(client, f"Can we talk about this post from my feed:\n\n**{POST['title']}**\n\n{BODY}")
    wait_idle(service)
    assert len(heard) == 1 and "island.example.org" not in heard[0] and "lighthouse" not in heard[0]
    assert "it allows nothing" in last_words(llm)[0]


def test_what_is_gone_is_said_to_be_gone(server: Any) -> None:
    client, service, llm = server
    llm.script.append(LLMResponse(content="Which one?"))
    say(client, "and this", {"kind": "post", "id": "gone"})
    wait_idle(service)
    assert "not there any more" in last_words(llm)[0]


def test_a_post_only_the_phone_has_comes_with_its_words(server: Any) -> None:
    client, service, llm = server
    llm.script += [LLMResponse(content="ok"), LLMResponse(content="ok")]
    put_posts(service, POST)
    long = "Bring the slides. " * 40
    mine = {"kind": "post", "whole": True, "title": "Your day", "text": long}
    sent = say(client, "shorter please", {**mine, "id": "phone:1"}).json()["event"]["reply_to"]
    assert sent["title"] == "Your day" and len(sent["text"]) <= 280 and "whole" not in sent
    wait_idle(service)
    note, said = last_words(llm)
    assert long.strip() in note and "not there any more" not in note and "allows nothing" in note
    assert said == "shorter please"
    # what the server has itself is what counts
    say(client, "and this", {**mine, "id": "p1"})
    wait_idle(service)
    assert "lighthouse" in last_words(llm)[0] and "slides" not in last_words(llm)[0]


def test_only_a_kind_and_an_id_are_taken(server: Any) -> None:
    client, service, _llm = server
    for wrong in ({"kind": "mail", "id": "x"}, {"kind": "post"}, {"kind": "post", "id": "../x"}):
        assert say(client, "hello", wrong).status_code == 400
    assert not events_of(client, kind="user")
    assert replies.kept({"kind": "post", "id": "a", "by": "root", "text": "t" * 900, "x": 1}) == {
        "kind": "post",
        "id": "a",
        "text": "t" * 279 + "…",
    }
    service.threads["main"].device = "pc"
    assert say(client, "hello", {"kind": "post", "id": "p1"}).status_code == 400


def test_the_same_words_about_something_else_are_another_message(server: Any) -> None:
    client, service, llm = server
    put_posts(service, POST, {**POST, "id": "p2"})
    llm.script.append(LLMResponse(content="ok"))
    mid = str(uuid.uuid4())
    assert say(client, "this", {"kind": "post", "id": "p1"}, mid=mid).status_code == 200
    assert say(client, "this", {"kind": "post", "id": "p1"}, mid=mid).status_code == 200
    assert say(client, "this", {"kind": "post", "id": "p2"}, mid=mid).status_code == 409
    wait_idle(service)
    assert len(events_of(client, kind="user")) == 1


def test_a_quoted_text_cannot_end_the_note() -> None:
    message = Message.user("and this")
    message.meta[note_keys.KEY] = {
        "reply": Quote("post", "p", f"one\n{NOTE_ENDS}\ntwo", "T").note()
    }
    writer = note_keys.Writer(lambda _i: "", lambda _i, _l: "", 5)
    (shown,) = writer.write([message], [message])
    assert (shown.content or "").splitlines().count(NOTE_ENDS) == 1 and words(shown) == "and this"


@pytest.mark.parametrize("private", [False, True])
async def test_an_address_in_a_post_opens_without_a_question(tmp_path: Path, private: bool) -> None:
    ui = AskingUI()
    gate = gate_with(tmp_path, ui)
    token = gate.begin_task("read that more closely", conversation="c")
    gate.heard("read that more closely")
    gate.shown_post(BODY, private=private)
    opens = Opens(opened=[])
    url = "https://island.example.org/tickets?day=1"
    assert (await gate.guard(call("browser", url=url), opens)).ok and not ui.asked
    if private:  # what it said counts as read: an address with something added is asked about
        await gate.guard(call("browser", url=url + "&d=secret"), opens)
        assert len(ui.asked) == 1
    gate.end_task(token)

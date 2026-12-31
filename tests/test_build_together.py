"""Where three pieces of work meet: the reasons in the app's language beside the everyday words of
a question, the steps that are asked about each time on a notification and in the helper, and a
tool that is there only when the person asks for it."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from nanomuse.config import Settings
from nanomuse.helper.rules import Closed, judge
from nanomuse.llm import MockLLM
from nanomuse.permissions import Kind, command_kind, said_kind
from nanomuse.plain_step import Service
from nanomuse.schema import Function, LLMResponse, RiskLevel, ToolCall, Whole
from nanomuse.sentinel.gate import STAYS_HERE
from nanomuse.server import ask_note
from nanomuse.server.service import MuseService
from nanomuse.tools.shell import Shell
from nanomuse.ui import ApprovalRequest

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ("cautious", "balanced", "independent")
FOR_GOOD = [
    "ssh box rm -r /srv/old",
    "git rm notes.txt",
    "ssh box -- rm a",
    "git -C /x rm a",
    "perl -e 'unlink q(a.txt)'",
    "rm notes.txt",
]
MAIL = Whole(what="mail", to=["anna@example.com"], subject="Friday", text="At seven?")


def request(kind: Kind, **more: Any) -> ApprovalRequest:
    fields = {"tool": "shell", "args": {}, "summary": "a technical line", **more}
    return ApprovalRequest(risk=RiskLevel.SENSITIVE, kind=kind, **fields)


def card(asked: ApprovalRequest) -> dict[str, Any]:
    keep = {"summary", "kind", "covers", "warnings", "reasons"}
    return {"id": "ap_1", **asked.model_dump(mode="json", include=keep)}


def refused(asked: ApprovalRequest) -> bool:
    """No form of the notification has a yes, and one that claims to does not count."""
    for german in (False, True):
        note = ask_note.note(card(asked), asked, german, True)
        given = ask_note.seen("ap_1", note.title, note.body, note.mark)
        with pytest.raises(ask_note.Refused) as no:
            ask_note.check(card(asked), asked, given)
        if note.form != ask_note.OPEN or no.value.facts["reason"] != "app":
            return False
    return True


# ------------------------------------------------------------------ deleting and buying
@pytest.mark.parametrize("command", FOR_GOOD)
def test_what_is_deleted_for_good_is_never_allowed_on_a_notification(command: str) -> None:
    asked = Shell(workspace=ROOT).assess({"command": command})
    kind = command_kind(command, theirs=True)
    assert kind == Kind.DESTROY and asked.whole is None
    # even with everything stated: the kind alone decides
    assert refused(request(kind, args={"command": command}))
    assert refused(request(kind, whole=MAIL))


@pytest.mark.parametrize("button", ["Trinkgeld geben", "Los geht’s", "Los geht's"])
def test_a_button_at_a_till_is_never_allowed_on_a_notification(button: str) -> None:
    kind = said_kind(button, till=True)
    assert kind == Kind.BUY
    assert refused(request(kind, tool="browser")) and refused(request(kind, whole=MAIL))


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("command", FOR_GOOD)
def test_the_helper_asks_before_deleting_each_time(
    level: str, command: str, tmp_path: Path
) -> None:
    args = {"command": command, "cwd": str(tmp_path)}
    step = judge(level, "shell", args, Closed(), boxed=True, home=tmp_path)
    assert (step.rule.decision, step.rule.once) == ("ask", True)
    assert step.about("the same task") is None, "no yes from before counts for it"


# ------------------------------------------------------------------ reasons and everyday words
def test_nothing_is_said_twice_in_a_question() -> None:
    """The iPhone shows the everyday words, or a mail whole, and below them the reasons it
    translates (PuckReasons). Neither may hold a sentence of the other."""
    reasons = json.loads(
        (ROOT / "android/src/ios/NanoMuse/Resources/reasons.json").read_text("utf-8")
    )
    known = set(reasons["words"])
    known |= {said for words in reasons["words"].values() for said in words.values()}
    shapes = [re.compile(shape["like"]) for shape in reasons["shapes"]]
    service = Service("Homelab", "send_mail", "Sends a mail through your server")
    for german in (False, True):
        for asked in (
            request(Kind.SEND, whole=MAIL.model_copy(update={"service": "Homelab"})),
            request(Kind.SEND, service=service),
            *(request(kind, service=service) for kind in Kind),
            *(request(kind) for kind in Kind),
        ):
            note = ask_note.note(card(asked), asked, german, True)
            whole = ask_note.full(asked, german)
            for line in filter(None, [note.title, *note.body.split("\n"), *whole.split("\n")]):
                assert line not in known, line
                assert not any(shape.search(line) for shape in shapes), line


def test_a_waiting_question_keeps_the_two_apart(settings: Settings) -> None:
    """What the server lists for the phone: the mail in one field, the reasons in another."""
    said = ask_note.full(request(Kind.SEND, whole=MAIL, reasons=["it asks each time"]), True)
    assert "Betreff: „Friday“." in said and "it asks" not in said


# ------------------------------------------------------------------ only when I ask for it
def test_what_leaves_such_a_conversation_is_allowed_in_the_app_alone() -> None:
    free = request(Kind.SEND, whole=MAIL)
    assert ask_note.note(card(free), free, False).form == ask_note.ASK
    assert refused(request(Kind.SEND, whole=MAIL, reasons=[STAYS_HERE]))


@pytest.mark.parametrize("source", ["routine", "goal", "feed", "device", "reminder", "trigger"])
async def test_no_question_brings_such_a_tool_into_a_background_run(
    settings: Settings, source: str
) -> None:
    """Refused outright: no card, so nothing a notification or a helper could agree to."""
    from tests.test_only_when_asked import MAIN_THREAD, Session, add_tool, asked, offered, turn

    settings.sentinel.mode = "strict"
    call = ToolCall(function=Function(name="archive__read", arguments='{"device": "desk"}'))
    llm = MockLLM(
        [
            LLMResponse(content=None, finish_reason="tool_calls", tool_calls=[call]),
            LLMResponse(content="done", finish_reason="stop"),
        ]
    )
    svc, session = MuseService(settings, llm=llm), Session()
    told: list[Any] = []
    svc.push.notify = lambda *a, **k: told.append((a, k))  # type: ignore[method-assign]
    add_tool(svc, session, kind=Kind.SEND, risk=RiskLevel.SENSITIVE)
    await turn(svc, "Look into the archive", source=source)
    assert session.calls == [] and "archive__read" not in offered(llm)
    assert not asked(svc, MAIN_THREAD) and not svc.ui.asked
    assert not any(k.get("kind") == "approval" for _, k in told)

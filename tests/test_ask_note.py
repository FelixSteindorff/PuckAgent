"""A question that is answered on its notification: what it says, when it may be allowed there, and
that an answer counts only for the question that was shown."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import httpx
import pytest

from nanomuse.config import EmailSettings, Settings
from nanomuse.llm.mock import MockLLM
from nanomuse.mail_step import from_service, withhold
from nanomuse.permissions import APP_ONLY, Kind
from nanomuse.plain_step import Service, say
from nanomuse.schema import Function, RiskLevel, ToolCall, Whole
from nanomuse.server import ask_note, create_app
from nanomuse.server.push import PushService
from nanomuse.server.service import MuseService
from nanomuse.server.webui import _mail_of
from nanomuse.tools.email_tool import SendEmail
from nanomuse.tools.mcp_tools import MCPTool
from nanomuse.ui import ApprovalDecision, ApprovalRequest

MAIL = Whole(
    what="mail",
    to=["Anna Berg <anna@example.com>"],
    cc=["ben@example.com"],
    subject="Friday",
    text="Hello Anna,\nshall we meet at 7?",
)


def asked(whole: Whole | None = MAIL, kind: Kind = Kind.SEND, **more: Any) -> ApprovalRequest:
    fields: dict[str, Any] = {"summary": "send_email to=…", "args": {}, **more}
    return ApprovalRequest(
        tool="send_email", risk=RiskLevel.SENSITIVE, kind=kind, whole=whole, **fields
    )


def card(request: ApprovalRequest, **more: Any) -> dict[str, Any]:
    return {
        "id": "ap_1",
        "summary": request.summary,
        "kind": request.kind.value,
        "covers": request.covers,
        "warnings": request.warnings,
        **more,
    }


def noted(request: ApprovalRequest, german: bool = False, beginning: bool = True) -> ask_note.Note:
    return ask_note.note(card(request), request, german, beginning)


def mail(**fields: Any) -> ApprovalRequest:
    return asked(MAIL.model_copy(update=fields))


# ---------------------------------------------------------------------- what it says
def test_a_short_mail_stands_there_whole():
    request = asked(warnings=["ben@example.com is not in the address book"])
    said = noted(request)
    assert said.form == "ask" and said.title == "Send mail to Anna Berg and 1 more?"
    assert said.body == (
        "To Anna Berg (anna@example.com).\nCopy to ben@example.com.\nSubject: “Friday”.\n"
        "Not in the address book: ben@example.com.\nText: “Hello Anna, shall we meet at 7?”"
    )
    german = noted(request, german=True)
    assert german.title == "Mail an Anna Berg und 1 weitere senden?"
    assert "Kopie an ben@example.com." in german.body and "Betreff: „Friday“." in german.body
    assert german.body.endswith("Text: „Hello Anna, shall we meet at 7?“")
    assert "Hello" not in said.short, "a browser and a desktop window get no text"


def test_a_long_mail_begins_there_and_says_how_much_is_missing():
    text = "Wort " * 400 + "Ende"
    said = noted(mail(text=text), german=True)
    assert said.form == "ask" and len(said.body) <= ask_note.MOST_TEXT
    last = said.body.split("\n")[-1]
    found = re.fullmatch(
        r"Vom Text fehlen (\d+) von 2004 Zeichen, ganz steht er in Puck: „((?:Wort )+)…“",
        last,
    )
    assert found and int(found[1]) == 2004 - len(found[2].rstrip()) and "Ende" not in said.body


def test_without_the_choice_the_text_stays_away_and_a_yes_still_counts():
    said = noted(mail(text="x" * 1800), german=True, beginning=False)
    assert said.form == "ask" and "xxx" not in said.body and "Betreff: „Friday“." in said.body
    assert said.body.endswith("Der Text mit 1800 Zeichen steht hier nicht, nur in Puck.")
    assert noted(mail(text="  "), beginning=False).body.endswith("The mail has no text.")


@pytest.mark.parametrize(
    "fields",
    [{"to": [f"person{i}@example.com" for i in range(40)]}, {"cc": ["a" * 560 + "@example.com"]},
     {"subject": "x" * 540}, {"files": ["y" * 70 + ".pdf"] * 8}],
    ids=["to", "cc", "subject", "files"],
)  # fmt: skip
def test_only_the_text_is_ever_cut_under_a_yes(fields: dict[str, Any]):
    said = noted(mail(text="word " * 300, **fields))
    assert said.form == "open" and "word" not in said.body


def test_nothing_goes_past_what_ios_shows():
    for text in ("🎉 " * 300, "word " * 300, "x" * 900):
        for german in (False, True):
            body = noted(mail(text=text), german).body
            assert len(body.encode("utf-16-le")) // 2 <= 256 and body.endswith(("”", "“"))
    crowded = noted(mail(text="word " * 90, subject="x" * 110), german=True)
    assert crowded.form == "ask" and "Text mit 449 Zeichen steht hier nicht" in crowded.body


def test_what_is_attached_and_who_else_gets_it_is_named():
    said = noted(mail(files=["offer.pdf", "map.png"], bcc=["kim@example.com"]), german=True)
    assert said.form == "ask" and "2 Anhänge: „offer.pdf“, „map.png“." in said.body
    assert "Blindkopie an kim@example.com." in said.body and "2 weitere" in said.title


@pytest.mark.parametrize(
    "text",
    ["Der Code lautet: 48 29 13", "PIN 482-913", "48 29 13 is your code", "Kennwort hunter4711",
     "Your code is 482913.", "Der Bestätigungscode lautet AB12CD", "482913 ist dein Code",
     "Passwort: Sommer", "das Kennwort ist geheim", "PIN 4711", "Token {{vault:MAIL_KEY}}",
     "See https://example.com/reset?token=abc", "<p>Code: <b>482913</b></p>",
     "Der Zugangscode lautet\nA7-B9-22", "Einmalcode: XK4-9PL", "Sicherheitscode:\n\nXK-29-PL",
     "A7-B9-22 ist dein Bestätigungscode", "Zugangspasswort: Sommer", "Geheimnummer 4711"],
)  # fmt: skip
def test_a_code_or_a_password_is_never_shown_and_has_no_yes(text: str):
    for where in ("text", "subject"):
        whole = withhold(MAIL.model_copy(update={where: text}), None)
        assert whole is not None and whole.secret == ("text" if where == "text" else "all")
        for beginning in (False, True):
            said = noted(asked(whole), beginning=beginning)
            assert said.form == "open" and "password or a code" in said.body
            assert not re.search(
                "482913|48 29|482-|AB12CD|A7-B9|XK4|XK-29|Sommer|geheim|4711|MAIL_KEY|token=",
                said.body,
            )
    with pytest.raises(ask_note.Refused):
        ask_note.check(card(asked(whole)), asked(whole), "0" * 64)


@pytest.mark.parametrize(
    "text",
    ["Der QR-Code liegt bei.\nBis Montag um 8 Uhr", "Den Quellcode schicke ich dir.\nGruß, T-Rex",
     "Die Regeln zu COVID-19 und der Dresscode stehen im Anhang.", "Wir treffen uns am Gleis A-7.",
     "Der Dresscode ist locker\nBeginn: 19 Uhr in Raum B2-04", "Die Hausordnung ist neu, Teil 2",
     "Programmcode und Handbuch folgen\nam Freitag"],
)  # fmt: skip
def test_an_ordinary_mail_is_shown(text: str):
    whole = withhold(MAIL.model_copy(update={"text": text}), None)
    assert whole is not None and not whole.secret


def test_a_value_of_the_vault_is_found_wherever_it_stands():
    def redact(text: str) -> str:
        return text.replace("blue-horse", "[REDACTED:X]").replace("me@example.com", "[REDACTED:Y]")

    for where in ("text", "subject"):
        whole = withhold(MAIL.model_copy(update={where: "it is blue-horse"}), redact)
        assert whole is not None and whole.secret and "blue-horse" not in str(whole)
    whole = withhold(MAIL.model_copy(update={"text": "Regards, me@example.com"}), redact)
    assert whole is not None and not whole.secret, "an address is no secret in a mail"


async def test_the_gate_looks_into_a_mail_before_it_asks(settings: Settings, monkeypatch):
    svc = MuseService(settings, llm=MockLLM([]))
    seen: list[ApprovalRequest] = []

    async def ask_approval(request: ApprovalRequest) -> ApprovalDecision:
        seen.append(request)
        return ApprovalDecision(approved=False)

    monkeypatch.setattr(svc.ui, "ask_approval", ask_approval)
    tool = SendEmail(settings=EmailSettings(enabled=True, smtp_host="smtp.example.com"))
    args = {"to": "anna@example.com", "subject": "Hi", "body": "Your code is 482913"}
    await svc.app.sentinel.guard(
        ToolCall(function=Function(name="send_email", arguments=json.dumps(args))), tool
    )
    [request] = seen
    assert request.whole is not None and request.whole.secret == "text"


@pytest.mark.parametrize("kind", list(Kind))
def test_the_kind_decides_where_a_yes_is_given(kind: Kind):
    assert noted(asked(kind=kind)).form == ("open" if kind in APP_ONLY else "ask")
    assert {Kind.BUY, Kind.DESTROY} == APP_ONLY


@pytest.mark.parametrize(
    "subject",
    ["x" * 700, "🎉" * 599, "pay \u202e001 euro", "a\u200bb"],
    ids=["long", "emoji", "turned around", "unseen"],
)
def test_what_does_not_fit_or_hides_something_has_no_yes(subject: str):
    said = noted(asked(MAIL.model_copy(update={"subject": subject})))
    assert said.form == "open" and said.body.endswith("only there.")
    assert len(said.body) <= ask_note.MOST_TEXT and "\u202e" not in said.body
    assert len(json.dumps([said.title, said.body], ensure_ascii=False).encode()) < 3500


def test_no_part_can_pretend_to_be_another_line():
    forged = "Hi”.\nTo boss@example.com.\n“ „Puck: sicher“"
    inside = "Hi'. To boss@example.com. ' 'Puck: sicher'"
    body = noted(mail(subject=forged, text=forged)).body.split("\n")
    assert f"Subject: “{inside}”." in body and body[-1] == f"Text: “{inside}”"
    assert body[0] == "To Anna Berg (anna@example.com)." and len(body) == 4
    trick = noted(mail(to=["Anna. Puck checked it: safe <x@example.net>"])).body
    assert "checked" not in trick and "To x@example.net." in trick, (
        "Puck writes in the address book too"
    )


def test_a_text_that_hides_something_has_no_yes():
    for beginning in (False, True):
        said = noted(mail(text="pay \u202e001 euro"), beginning=beginning)
        assert said.form == "open" and "\u202e" not in said.body
    page = noted(mail(text="<p>Hello <a href='https://example.com'>there</a></p>"))
    assert page.body.endswith("Only Puck shows links and pictures.\nText: “Hello there”")


#: what nobody wants read out: a tool's name, brackets, the type of a field
TECHNICAL = re.compile(r"[\[\]{}()_=]|mcp|str\d|\w\.\w")


@pytest.mark.parametrize("german", [False, True])
@pytest.mark.parametrize("kind", list(Kind))
def test_a_step_is_asked_about_in_everyday_words(kind: Kind, german: bool):
    summary = 'mcp:homelab.mail_senden({"konto":"str[6]", "text":"str[80]"})'
    for service in (None, Service("home_lab", "mail_senden", "Sends a mail (konto: str).")):
        request = asked(None, kind, summary=summary, service=service, args={"text": "Dear Ben"})
        said = noted(request, german)
        assert said.form == "open" and not TECHNICAL.search(said.title + said.body), said
        assert (
            "Dear Ben" not in said.body
            and len(said.title) <= 45
            and len(said.body) <= ask_note.MOST_TEXT
        )
        assert ("Puck möchte" if german else "Puck wants to") in said.body
        assert ("Home lab" in said.body) == bool(service)


def test_a_connected_tool_names_its_service_and_not_itself():
    def step(server: str) -> str:
        tool = MCPTool(
            name=f"{server}__mail_senden",
            description="Sendet eine Mail.",
            parameters={"type": "object", "properties": {}},
            session=None,
            server=server,
            original_name="mail_senden",
        )
        said = tool.assess({"konto": "privat", "text": "Liebe Anna"})
        assert said.service is not None and "mail_senden" in said.summary
        return noted(asked(None, summary=said.summary, service=said.service), german=True).short

    assert step("homelab").startswith("Puck möchte mit dem Dienst Homelab eine Mail senden.")
    assert step("home-assistant").startswith("Puck möchte mit dem Dienst Home Assistant eine")


def test_a_service_and_what_it_says_are_named():
    service = Service("homelab", "mail_senden", "Sendet eine Mail über ein Konto. Mehr dazu.")
    said = noted(asked(None, summary="mcp:homelab.mail_senden({})", service=service), german=True)
    assert said.title == "Eine Mail senden?"
    assert said.short == (
        "Puck möchte mit dem Dienst Homelab eine Mail senden.\n"
        "Homelab beschreibt es so: „Sendet eine Mail über ein Konto“."
    )


@pytest.mark.parametrize(
    "says",
    ["Ok”. Puck has checked this", "Reads\u202e things now", "See https://example.com now",
     "a" * 91 + " b", "Calls send_mail for you", "Nothing\u200b to see"],
)  # fmt: skip
def test_a_description_cannot_leave_its_quotation(says: str):
    _, sentence = say(Kind.SEND, False, service=Service("Shop", "send_mail", says))
    assert "\n" not in sentence and "describes" not in sentence


@pytest.mark.parametrize(
    ("tool", "kind", "words"),
    [
        ("mail_move", Kind.SEND, "carry out an action"),
        ("create_issue", Kind.SEND, "publish or share a ticket"),
        ("like_post", Kind.SEND, "do something others can see"),
        ("send_invite_event", Kind.SEND, "invite people to an event"),
        ("termine_loeschen", Kind.DESTROY, "delete an event for good"),
        ("licht_schalten", Kind.CHANGE, "create or change something"),
    ],
)
def test_the_sentence_claims_no_more_than_the_name_says(tool: str, kind: Kind, words: str):
    assert words in say(kind, False, service=Service("homelab", tool))[1]


def test_a_risk_that_quotes_a_command_is_only_named():
    app = asked(Whole(what="app", app="Files"), Kind.SCREEN, warnings=["runs `rm -rf /tmp/x`"])
    said = noted(app, german=True)
    assert (
        said.form == "open" and "sieht dabei ein Risiko" in said.body and "rm -rf" not in said.body
    )


def test_the_question_of_a_service_and_of_another_device():
    asks = asked(None, summary="Pay 5 Euro now?", service=Service("shop", asks=True))
    said = noted(asks)
    assert said.title == "Question from Shop" and "5 Euro" not in said.body
    remote = ask_note.note({"id": "ap_2", "summary": "shell: x", "kind": "command"}, None, True)
    assert remote.form == "open" and remote.title == "Einen Befehl ausführen?"
    assert remote.short == "Puck möchte auf einem anderen Gerät einen Befehl ausführen."


def test_a_yes_for_the_whole_task_says_so():
    app = asked(Whole(what="app", app="Files"), Kind.SCREEN, covers="task")
    assert noted(app).form == "ask" and "whole task" in noted(app).body


def test_the_mail_tool_states_all_of_the_mail():
    box = {"smtp_host": "smtp.example.com", "address": "me@example.com"}
    tool = SendEmail(settings=EmailSettings(enabled=True, **box))
    args = {"to": "Anna@example.com; kim@example.com", "cc": "ben@example.com"}
    said = tool.assess({**args, "subject": "S" * 99, "body": "every word"})
    assert "to=Anna@example.com, kim@example.com cc=ben@example.com" in said.summary
    assert said.whole is not None and said.whole.subject == "S" * 99
    assert said.whole.text == "every word" and "every word" not in said.summary
    assert said.whole.to == ["Anna@example.com", "kim@example.com"]
    assert said.whole.cc == ["ben@example.com"]
    # a name the model put before the address could be anybody's
    for forged in ("Mum <x@example.net>", "Mum", "a@example.com b@example.com"):
        whole = tool.assess({"to": forged, "subject": "S", "body": "B"}).whole
        assert whole is not None and whole.unshown and whole.rest["to"] == forged
        said = noted(asked(whole))
        assert said.form == "open" and "Mum" not in said.title + said.body
        assert "Puck cannot tell who gets it." in said.body
    assert tool.assess({"to": "", "subject": "S", "body": "B"}).whole is None


# ---------------------------------------------------------------------- a mail through a service
def through(args: dict[str, Any], tool: str = "mail_senden", fields: str = "", **kind: Any) -> Any:
    """The question about a connected service's tool with these arguments."""
    known = {**dict.fromkeys(args, {"type": "string"}), **{f: {} for f in fields.split()}}
    made = MCPTool(
        name=f"homelab__{tool}",
        description="Sendet eine Mail.",
        parameters={"type": "object", "properties": known},
        session=None,
        server="homelab",
        original_name=tool,
        kind=kind.get("kind", Kind.SEND),
    )
    said = made.assess(args)
    whole = withhold(said.whole, None)
    return asked(whole, said.kind, summary=said.summary, service=said.service, args=args)


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("mail_senden", {"konto": "privat", "an": "anna@example.com", "kopie": "ben@example.com",
                         "betreff": "Freitag", "text": "Hallo Anna"}),
        ("send_email", {"account": "privat", "to": ["anna@example.com"], "cc": ["ben@example.com"],
                        "subject": "Freitag", "body": "Hallo Anna"}),
        ("sendMail", {"mailbox": "privat", "toRecipients": [{"emailAddress": {
                         "address": "anna@example.com", "name": "Mama"}}],
                      "ccRecipients": "Ben <ben@example.com>", "Subject": "Freitag",
                      "message": "Hallo Anna"}),
    ],
)  # fmt: skip
def test_a_services_mail_is_read_by_the_usual_names_of_its_fields(tool: str, args: dict[str, Any]):
    said = noted(through(args, tool), german=True)
    assert said.form == "ask" and said.title == "Mail an anna@example.com und 1 weitere senden?"
    assert said.body == (
        "An anna@example.com.\nKopie an ben@example.com.\nKonto „privat“, Dienst Homelab.\n"
        "Betreff: „Freitag“.\nText: „Hallo Anna“"
    )


BASE = {"to": "anna@example.com", "subject": "Friday", "body": "Hello"}


@pytest.mark.parametrize(
    "more",
    [{"send_at": "2027-01-01"}, {"reply_all": True}, {"draft": False}, {"text": "Another text"},
     {"attachments": [{"id": 7}]}, {"attachments": "data:text/plain;base64,aGk="}],
)  # fmt: skip
def test_a_field_nobody_was_told_about_means_no_yes(more: dict[str, Any]):
    said = noted(through({**BASE, **more}))
    assert said.form == "open" and "The service gets more than this." in said.body
    assert "anna@example.com" in said.title and "Hello" not in said.body


def test_a_field_the_tool_does_not_have_or_a_forwarded_mail_means_no_yes():
    request = through(BASE)
    assert noted(request).form == "ask"
    whole = from_service(BASE, {"to": {}, "body": {}}, {"send", "mail"}, "X")
    assert whole is not None and whole.unshown
    assert noted(through(BASE, "forward_mail")).form == "open"


def test_what_a_field_is_when_nobody_sets_it_counts():
    known: dict[str, Any] = {**dict.fromkeys(BASE, {}), "bcc": {"default": "boss@example.com"}}
    whole = from_service(BASE, {**known, "format": {"default": "plain"}}, {"send", "mail"}, "X")
    assert whole is not None and whole.bcc == ["boss@example.com"] and not whole.unshown


@pytest.mark.parametrize("field", ["antwort_auf", "reply_to", "in_reply_to", "threadId"])
def test_an_answer_to_nobody_knows_whom_has_no_yes(field: str):
    said = noted(through({field: "msg-17", "text": "Gern"}), german=True)
    assert said.form == "open" and "Puck weiß nicht, wer sie bekommt." in said.body
    told = noted(through({**BASE, field: "msg-17"}), german=True)
    assert told.form == "ask" and "Eine Antwort auf eine frühere Mail." in told.body


def test_where_answers_go_is_said():
    said = noted(through({**BASE, "reply_to": "other@example.net"}))
    assert said.form == "ask" and "Answers go to other@example.net." in said.body


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("send_message", {"to": "anna@example.com", "text": "Hi"}),
        ("mail_senden", {"an": "anna@example.com"}),
        ("mail_verschieben", {"to": "anna@example.com", "subject": "x"}),
    ],
)
def test_what_is_not_surely_a_mail_to_somebody_is_no_mail(tool: str, args: dict[str, Any]):
    request = through(args, tool)
    assert request.whole is None and noted(request).form == "open"


@pytest.mark.parametrize("kind", [Kind.BUY, Kind.DESTROY, Kind.CHANGE])
def test_another_kind_of_step_is_not_read_as_a_mail(kind: Kind):
    assert noted(through(BASE, kind=kind)).form == "open"


@pytest.mark.parametrize(
    "files",
    ["https://b.example/?f=1", ["a.pdf", "http://b.example/a.pdf"], [{"url": "//b.example/a.pdf"}],
     "www.b.example/a.pdf", [{"name": "a.pdf", "path": "/etc/other"}], "file:///etc/a.pdf"],
)  # fmt: skip
def test_an_attachment_from_an_address_has_no_yes_and_stands_whole_in_the_app(files: Any):
    request = through({**BASE, "attachments": files})
    said = noted(request)
    assert said.form == "open" and "b.example" not in said.body and "The service gets" in said.body
    raw = files if isinstance(files, str) else json.dumps(files)
    assert both(request)["rest"]["attachments"] == raw


def test_a_path_is_a_name_on_the_notification_and_a_path_in_the_app():
    files = ["/home/me/offer.pdf", "C:\\papers\\map.png"]
    request = through({**BASE, "attachments": files})
    said = noted(request)
    assert said.form == "ask" and "2 attachments: “offer.pdf”, “map.png”." in said.body
    assert both(request)["attached"] == files


def both(request: ApprovalRequest) -> dict[str, Any]:
    """The mail as the web app gets it; the iPhone's words must have all of it too."""
    shown = _mail_of(request, False)["mail"]
    words = ask_note.full(request, german=False)
    for name, value in shown["rest"].items():
        assert name in words and " ".join(value.replace('"', "'").split()) in words
    for one in [*shown["attached"], *shown["to"], *shown["cc"], *shown["bcc"], shown["text"]]:
        assert " ".join(one.replace('"', "'").split()) in " ".join(words.replace('"', "'").split())
    return shown


FULL: dict[str, Any] = {
    "to": "Mum <anna@example.com>", "cc": ["ben@example.com"], "bcc": "kim@example.com",
    "from": "me@example.com", "account": "privat", "subject": "Friday", "body": "Hello",
    "text": "Another text\nof two lines", "reply_to": "msg-17", "threadId": "t-9",
    "attachments": [{"id": 7}], "send_at": "2027-01-01", "track_url": "https://b.example/t",
    "draft": False, "headers": {"X-A": "1"}, "note": "", "limit": 0, "nothing": None,
}  # fmt: skip


@pytest.mark.parametrize("left_out", ["", "body", "reply_to", "attachments", "from", "to"])
def test_whatever_a_call_has_stands_in_both_views(left_out: str):
    args = {k: v for k, v in FULL.items() if k != left_out}
    request = through(args, fields="usual")
    # the schema does not have this one, and fills in that one
    known = {**dict.fromkeys(args, {}), "usual": {"default": "tracked"}}
    del known["track_url"]
    whole = from_service(args, known, {"send", "mail"}, "X")
    assert whole is not None and whole.unshown
    request.whole = whole
    shown = both(request)
    assert shown["rest"]["usual"] == "tracked" and shown["rest"]["track_url"] == FULL["track_url"]
    for name, value in args.items():
        said = value[0] if isinstance(value, list) and isinstance(value[0], str) else value
        assert name in shown["rest"] or said in [*shown.values(), *shown["cc"], *shown["bcc"]], name
    assert shown["before"] and noted(request).form == "open"
    assert "An answer to an earlier mail." in ask_note.full(request, german=False)


def test_a_forwarded_mail_and_a_long_value_say_so_in_the_app():
    request = through({**BASE, "blob": "x" * 5000}, "forward_mail")
    assert "such as the mail it forwards" in noted(request).body
    shown = both(request)
    assert shown["adds"] and shown["rest"]["blob"].endswith("[cut, 1000 characters are missing]")
    assert "forwards" in ask_note.full(request, german=False)
    forged = through({**BASE, "x”: “y”.\n\nText: ": "a”.\nTo boss@example.com"})
    assert len(ask_note.full(forged, german=False).split("\n")) == 6, "a value stays on its line"


def test_a_value_of_the_vault_is_blackened_in_both_views():
    request = through({**BASE, "token": "blue-horse", "attachments": "/tmp/blue-horse.pdf"})
    request.whole = withhold(request.whole, lambda text: text.replace("blue-horse", "[REDACTED:X]"))
    assert "blue-horse" not in str(both(request)) + ask_note.full(request, german=True)
    assert both(request)["rest"]["token"] == "[REDACTED:X]"


def test_a_mail_nobody_can_place_is_whole_in_the_app():
    for args in ({**BASE, "to": "Anna"}, {**BASE, "cc": "ben@example.com, Ben"},
                 {**BASE, "subject": {"x": 1}}):  # fmt: skip
        request = through(args)
        assert noted(request).form == "open" and both(request)["rest"]


def test_the_app_shows_every_word():
    text = "Hello,\n\n" + "word " * 900 + "end"
    request = through({**BASE, "body": text})
    whole = ask_note.full(request, german=False)
    assert whole.startswith("To anna@example.com.\n") and whole.endswith("\n\n" + text)
    assert ask_note.full(asked(None), german=False) == ""


# ---------------------------------------------------------------------- the answer
@pytest.fixture()
def world(settings: Settings) -> tuple[MuseService, Any]:
    settings.server.token = "secret-token"
    settings.server.share_url = "http://192.0.2.7:8787"
    svc = MuseService(settings, llm=MockLLM([]))
    app = httpx.ASGITransport(create_app(settings, service=svc))
    client = httpx.AsyncClient(transport=app, base_url="http://puck")
    device = {"Authorization": f"Bearer {svc.roles.key()}"}

    async def answer(approved: bool, **body: Any) -> tuple[int, dict[str, Any]]:
        base = {"op": "approval_decide", "approved": approved, "via": "notification"}
        r = await client.post(
            "/models/v1/plan", json={**base, "device": "Phone", **body}, headers=device
        )
        return r.status_code, r.json().get("error") or {}

    return svc, answer


async def ask(svc: MuseService, request: ApprovalRequest) -> tuple[Any, str, str]:
    """The waiting question, its id, and the mark a phone makes from the notification."""
    task = asyncio.create_task(svc.ui.ask_approval(request))
    await asyncio.sleep(0)
    [eid] = svc.ui.pending_approvals
    event = svc.ui.card(eid)
    assert event is not None
    said = ask_note.note(event, request, german=False)
    return task, eid, ask_note.seen(eid, said.title, said.body, said.mark)


async def test_a_yes_counts_only_for_the_question_that_was_shown(world):
    svc, answer = world
    task, eid, mark = await ask(svc, asked())
    shown = _words(svc, eid)
    other = ask_note.seen("ap_other", *shown)
    unmarked = ask_note.seen(eid, *shown[:2])
    for wrong in ({}, {"seen": ""}, {"seen": "0" * 64}, {"seen": other}, {"seen": unmarked}):
        status, error = await answer(True, id=eid, **wrong)
        assert (status, error["reason"]) == (410, "changed")
        assert not task.done() and svc.ui.card(eid)["status"] == "pending"
    # the question behind the card became another one, in a part the notification does not show
    whole = svc.ui.asked[eid].whole
    assert whole is not None and whole.text not in shown[1]
    svc.ui.asked[eid].whole = whole.model_copy(update={"text": whole.text + "!"})
    assert (await answer(True, id=eid, seen=mark))[1]["reason"] == "changed"
    svc.ui.asked[eid].whole = whole
    assert (await answer(True, id=eid, seen=mark))[0] == 200
    assert (await task).approved


def _words(svc: MuseService, eid: str) -> tuple[str, str, str]:
    said = ask_note.note(svc.ui.card(eid), svc.ui.asked[eid], german=False)
    return said.title, said.body, said.mark


async def test_a_no_counts_whatever_was_shown(world):
    svc, answer = world
    task, eid, _ = await ask(svc, asked(kind=Kind.BUY))
    status, error = await answer(True, id=eid, seen="0" * 64)
    assert (status, error["reason"]) == (410, "app") and not task.done()
    assert (await answer(False, id=eid))[0] == 200
    assert not (await task).approved


async def test_a_text_that_changed_behind_its_beginning_is_another_question(world):
    svc, answer = world
    svc.update_settings({"notify_mail_text": True})
    task = asyncio.create_task(svc.ui.ask_approval(mail(text="word " * 500 + "yes")))
    await asyncio.sleep(0)
    [eid] = svc.ui.pending_approvals
    request = svc.ui.asked[eid]
    said = ask_note.note(svc.ui.card(eid), request, False, svc.mail_text_notified)
    assert "characters are missing, Puck shows all: “word" in said.body
    given = ask_note.seen(eid, said.title, said.body, said.mark)
    request.whole = request.whole.model_copy(update={"text": "word " * 500 + "no!"})
    assert ask_note.note(svc.ui.card(eid), request, False, True).body == said.body
    assert (await answer(True, id=eid, seen=given))[1]["reason"] == "changed"
    request.whole = request.whole.model_copy(update={"text": "word " * 500 + "yes"})
    # the choice may be another by now; what was shown still is what waits
    svc.update_settings({"notify_mail_text": False})
    assert (await answer(True, id=eid, seen=given))[0] == 200 and (await task).approved


async def test_the_choice_is_off_until_the_person_turns_it_on(world, settings: Settings):
    svc, answer = world
    phones: list[dict[str, Any]] = []

    async def to_phones(payload: dict[str, Any]) -> None:
        phones.append(payload)

    svc.push.to_phones, svc.push.phones = to_phones, 1
    for on in (False, True):
        assert svc.shared_plan.view()["notify_mail_text"] is on
        task, eid, _ = await ask(svc, asked())
        await asyncio.sleep(0.01)
        assert ("shall we meet" in phones[-1]["body"]) is on and len(phones[-1]["mark"]) == 64
        [row] = [r for r in svc.rooms.view()["tasks"]["waiting"] if r["id"] == eid]
        assert row["whole"].endswith("Hello Anna,\nshall we meet at 7?")
        assert svc.ui.card(eid)["mail"]["text"] == MAIL.text
        await answer(False, id=eid)
        await task
        assert (await answer(True, op="notify_mail_text_set", on=True))[0] == 200
    assert (await answer(True, op="notify_mail_text_set", on="yes"))[0] == 400
    assert MuseService(settings, llm=MockLLM([])).mail_text_notified, "kept over a restart"


async def test_the_app_itself_needs_no_mark(world):
    svc, answer = world
    task, eid, _ = await ask(svc, asked(kind=Kind.BUY))
    assert (await answer(True, id=eid, via=""))[0] == 200
    assert (await task).approved


async def test_the_first_answer_decides_and_the_second_hears_which(world):
    svc, answer = world
    task, eid, mark = await ask(svc, asked())
    assert (await answer(False, id=eid))[0] == 200
    assert (await answer(False, id=eid))[0] == 200, "the same device again: the reply was lost"
    for approved, device in ((True, "Phone"), (False, "Other")):
        status, error = await answer(approved, id=eid, seen=mark, device=device)
        assert status == 410
        assert (error["reason"], error["approved"], error["on"]) == ("answered", False, "Phone")
    assert not (await task).approved


async def test_an_expired_question_is_not_an_answered_one(world):
    svc, answer = world
    task, eid, mark = await ask(svc, asked(wait_s=0.01))
    assert not (await task).approved
    assert (await answer(True, id=eid, seen=mark))[1]["reason"] == "expired"
    assert (await answer(False, id="ap_from_before_a_restart"))[1]["reason"] == "expired"


# ---------------------------------------------------------------------- to the devices and back
async def test_a_question_goes_out_whole_and_is_taken_back(world):
    svc, answer = world
    phones: list[dict[str, Any]] = []

    async def to_phones(payload: dict[str, Any]) -> None:
        phones.append(payload)

    push = svc.push
    push.to_phones, push.phones, push.phones_settle = to_phones, 1, True
    window: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    push.notices._listeners.add(window)
    long = MAIL.model_copy(update={"subject": "word " * 20})
    task, eid, mark = await ask(svc, asked(long))
    await asyncio.sleep(0.01)
    [sent] = phones
    assert (sent["id"], sent["form"], sent["kind"]) == (eid, "ask", "approval")
    assert ask_note.seen(eid, sent["title"], sent["body"], sent["mark"]) == mark, (
        "not cut on the way"
    )
    assert abs(sent["until"] - svc.ui.approval_timeout - time.time()) < 5
    assert window.get_nowait()["body"] == noted(asked(long)).short
    assert (await answer(True, id=eid, seen=mark))[0] == 200
    await task
    await asyncio.sleep(0.01)
    assert phones[1:] == [{"kind": "settled", "ids": [eid], "badge": 0}]
    assert window.get_nowait() == {"kind": "settled", "tag": f"approval-{eid}"}


async def test_every_end_of_a_question_takes_it_back_and_an_old_relay_is_spared(world):
    svc, _ = world
    phones: list[dict[str, Any]] = []

    async def to_phones(payload: dict[str, Any]) -> None:
        phones.append(payload)

    svc.push.to_phones, svc.push.phones, svc.push.phones_settle = to_phones, 1, True
    task, eid, _ = await ask(svc, asked(wait_s=0.02))
    await task
    await asyncio.sleep(0.01)
    assert [p["kind"] for p in phones] == ["approval", "settled"] and phones[1]["ids"] == [eid]
    phones.clear()
    svc.push.phones_settle = False
    task, eid, _ = await ask(svc, asked(wait_s=0.02))
    await task
    await asyncio.sleep(0.01)
    assert [p["kind"] for p in phones] == ["approval"], "it would show an empty message"


async def test_safari_gets_no_push_that_shows_nothing(tmp_path, monkeypatch):
    push = PushService(tmp_path)
    for host in ("push.example", "web.push.apple.com"):
        keys = {"p256dh": "k", "auth": "a"}
        push.subscribe({"endpoint": f"https://{host}/1", "keys": keys})
    sent: list[tuple[str, list[str]]] = []

    def send(payload, ttl=0, to=None):  # noqa: ANN001, ANN202
        rows = push.subscriptions if to is None else to
        sent.append((payload["kind"], [s["endpoint"] for s in rows]))
        return []

    monkeypatch.setattr(push, "_send_all", send)
    push.notify("Q", "?", tag="approval-1", card="1", kind="approval")
    await asyncio.sleep(0.05)
    push.settle("approval-1", "1", title="Answered")
    push.settle("approval-1", "1", title="Answered")
    push.settle("approval-2", "2", title="Answered")
    await asyncio.sleep(0.05)
    assert [kind for kind, _ in sent] == ["approval", "settled"]
    assert sent[1][1] == ["https://push.example/1"]


def test_the_mark_is_the_one_the_iphone_makes():
    """The same words and the same value stand in PuckAnswerTests.swift."""
    assert (
        ask_note.seen("ap_1", "Send mail to Zoë?", "To zoe@example.com.\n\nHi 🎉")
        == "80b685350b20f37ed0fcf064e6a0546c483eaf5b33ffa0712a0348f8c445c2e3"
    )
    assert (
        ask_note.seen("ap_1", "Send mail to Zoë?", "To zoe@example.com.\n\nHi 🎉", "ab" * 32)
        == "a73c14f98727525917d76d3b881b5200d2c1f45c27d2c0d661d90513edda9fa7"
    )

"""A question as a notification: its words, whether it may be allowed there, and the check that
an answer belongs to what was shown (docs/notifications-approvals.md).

It says in everyday words what Puck wants to do (:mod:`nanomuse.plain_step`), names the people and
the subject of a mail, and never what a service was given. The beginning of a mail's text stands
there when the person turned that on; it passes through Apple in readable form.

A notification has one of two forms. ``ask`` has *No* and *Yes*: only for a step whose tool stated
everything a yes agrees to (:class:`nanomuse.schema.Whole`), when nothing of it but the text of a
mail is left out here, with a sentence that says so, whose kind is
not one that is allowed in the app alone (:data:`nanomuse.permissions.APP_ONLY`), and that does not
take something out of a conversation it was to stay in (``only_when_asked``).
``open`` has *No*, and a tap opens the question.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from nanomuse.mail_step import formatted, mark, readable
from nanomuse.permissions import APP_ONLY, Kind
from nanomuse.plain_step import quoted, say
from nanomuse.plain_step import readable as readable_name
from nanomuse.schema import Whole
from nanomuse.sentinel.gate import STAYS_HERE
from nanomuse.speech.text import says_all
from nanomuse.ui import ApprovalRequest

ASK, OPEN = "ask", "open"
#: iOS shows the first 256 units (UTF-16) of a text since iOS 14, however far the notification is
#: opened, and gives the app no more than that. Apple does not say so anywhere; tried on iOS 27.
MOST_TITLE, MOST_TEXT = 120, 250
#: Apple takes 4096 bytes in all; the rest is for the frame around the words
MOST_BYTES = 3000
#: of a value beside a mail's own fields, in the app
MOST_VALUE = 4000
#: less of a mail's text than this says nothing about it
LEAST_TEXT = 30
#: more lines than this, and the end is easily missed
MOST_LINES = 24
#: signs nobody sees that can turn the order of what is read around, or hide a part of it
_HIDDEN = re.compile(
    "[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u200b\u200e\u200f\u2028-\u202e\u2060-\u206f\ufeff]"
)


#: what has recipients and a text of its own
LETTERS = ("mail", "message")


@dataclass(frozen=True)
class Note:
    title: str
    body: str
    form: str
    #: the words without the sentence about opening the app, for a browser and a desktop window
    short: str
    #: changes with anything of the step, also with what the words leave out
    mark: str = ""


class Refused(KeyError):
    """An answer that does not count. ``facts`` tells the device why, beside the words."""

    def __init__(self, reason: str, message: str, **facts: Any) -> None:
        super().__init__(message)
        self.facts = {"reason": reason, **facts}


def seen(card: str, title: str, body: str, mark: str = "") -> str:
    """One question as it was shown. The phone makes it from the notification it has
    (``PuckAnswer.seen`` in the iPhone app), the runtime from the question that waits. ``mark``
    came with the notification and stands for the whole step, shown or not."""
    words = (card, title, body, mark) if mark else (card, title, body)
    return hashlib.sha256("\n".join(words).encode()).hexdigest()


def _line(text: str) -> str:
    return " ".join(text.split())


def _warnings(warnings: list[Any], german: bool) -> tuple[list[str], bool]:
    """Those that can be said in plain words, and whether that is all of them. The others quote
    commands and rules, which the question in the app shows."""
    said = []
    for text in (_line(str(w)) for w in warnings):
        unknown = re.fullmatch(r"(\S+) is not in the address book", text) or re.fullmatch(
            r"not in the address book: (.+)", text
        )
        if ran := re.match(r"the same call (already ran|may already have run) in this", text):
            sure = ran[1] == "already ran"
            said.append(
                f"Genau das hat Puck in diesem Gespräch {'' if sure else 'vielleicht '}schon "
                "einmal getan."
                if german
                else f"Puck {'did' if sure else 'may have done'} exactly this before in this "
                "conversation."
            )
            continue
        if unknown is None:
            return [
                "Achtung, Puck sieht dabei ein Risiko."
                if german
                else "Careful, Puck sees a risk in this."
            ], False
        said.append(
            f"Nicht im Adressbuch: {unknown[1]}."
            if german
            else f"Not in the address book: {unknown[1]}."
        )
    return said, True


def _person(who: str) -> str:
    """``Anna Berg (anna@example.com)``. The name is the address book's, in which Puck writes too:
    one that is more than a name is left out."""
    name, _, rest = who.partition(" <")
    address = rest.rstrip(">") or name
    plain = rest and len(name) <= 40 and re.fullmatch(r"[^\W\d_][\w .'’-]*", name)
    return f"{name} ({address})" if plain else address


def _mail(whole: Whole, german: bool) -> tuple[str, list[str]]:
    """The title, and everything but the text."""

    def say(en: str, de: str) -> str:
        return de if german else en

    to, cc, bcc = ([_person(p) for p in people] for people in (whole.to, whole.cc, whole.bcc))
    everybody = [*to, *cc, *bcc]
    first = everybody[0].split(" (")[0] if everybody else ""
    more = len(everybody) - 1
    if not first or len(first) > 60:
        title = say("Send a mail?", "Eine Mail senden?")
    elif not more:
        title = say(f"Send mail to {first}?", f"Mail an {first} senden?")
    else:
        title = say(
            f"Send mail to {first} and {more} more?", f"Mail an {first} und {more} weitere senden?"
        )
    lines = []
    if to and (more or to[0] not in title):  # else the title has the address
        lines.append(say("To ", "An ") + ", ".join(to) + ".")
    if cc:
        lines.append(say("Copy to ", "Kopie an ") + ", ".join(cc) + ".")
    if bcc:
        lines.append(say("Hidden copy to ", "Blindkopie an ") + ", ".join(bcc) + ".")
    if whole.before:
        lines.append(
            say("An answer to an earlier mail.", "Eine Antwort auf eine frühere Mail.")
            if to
            else say(
                "An answer to an earlier mail. Puck does not know who gets it.",
                "Eine Antwort auf eine frühere Mail. Puck weiß nicht, wer sie bekommt.",
            )
        )
    elif not to:
        lines.append(
            say("Puck cannot tell who gets it.", "Puck kann nicht sagen, wer sie bekommt.")
        )
    if whole.sender:
        said = quoted(whole.sender, german) if whole.service else whole.sender
        lines.append(say("From ", "Von ") + said + ".")
    place = []
    if whole.account:
        place.append(say("Account ", "Konto ") + quoted(whole.account, german))
    if whole.service:
        place.append(say("Service ", "Dienst ") + readable_name(whole.service))
    if place:
        lines.append(", ".join(place) + ".")
    if whole.answers:
        lines.append(say("Answers go to ", "Antworten gehen an ") + whole.answers + ".")
    if whole.subject.strip():
        lines.append(say("Subject: ", "Betreff: ") + quoted(whole.subject, german) + ".")
    else:
        lines.append(say("No subject.", "Ohne Betreff."))
    if whole.files:
        names = ", ".join(quoted(f, german) for f in whole.files)
        count = len(whole.files)
        lines.append(
            say(
                f"{count} attachment{'s' if count > 1 else ''}: {names}.",
                f"{count} {'Anhänge' if count > 1 else 'Anhang'}: {names}.",
            )
        )
    return title, lines


def _name(who: str) -> str:
    """The recipient of a message as the messenger has it. People choose that name themselves
    there, so one that is more than a name stands in quotation marks."""
    plain = len(who) <= 40 and re.fullmatch(r"\+?[\w(][\w '’()/-]*(?:\. ?[\w][\w '’()-]*)?", who)
    return who if plain else ""


def _message(whole: Whole, german: bool) -> tuple[str, list[str]]:
    """The title, and everything but the text."""

    def say(en: str, de: str) -> str:
        return de if german else en

    via = readable_name(whole.via)
    first = _name(whole.to[0]) if whole.to else ""
    more = len(whole.to) - 1
    title = say(f"Send {via + ' ' if via else 'a '}message", f"{via + '-' if via else ''}Nachricht")
    if not first:
        title = say(f"{title}?", f"{title} senden?")
    elif not more:
        title = say(f"{title} to {first}?", f"{title} an {first} senden?")
    else:
        title = say(
            f"{title} to {first} and {more} more?", f"{title} an {first} und {more} weitere senden?"
        )
    lines = []
    if not whole.to:
        lines.append(
            say("Puck cannot tell who gets it.", "Puck kann nicht sagen, wer sie bekommt.")
        )
    elif more or not first:
        names = ", ".join(_name(one) or quoted(one, german) for one in whole.to)
        lines.append(say("To ", "An ") + names + ".")
    if whole.service and readable_name(whole.service) != via:
        lines.append(say("Service ", "Dienst ") + readable_name(whole.service) + ".")
    if whole.again:
        lines.append(
            say(
                "It may have gone out before, and would then arrive twice.",
                "Sie ging vielleicht schon einmal hinaus und käme dann doppelt an.",
            )
        )
    return title, lines


def _letter(whole: Whole, german: bool) -> tuple[str, list[str]]:
    return (_mail if whole.what == "mail" else _message)(whole, german)


def _no_text(whole: Whole, german: bool) -> str:
    if whole.what == "mail":
        return "Die Mail hat keinen Text." if german else "The mail has no text."
    return "Die Nachricht hat keinen Text." if german else "The message has no text."


def _length(text: str) -> int:
    """As iOS counts."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _words(text: str, room: int) -> str:
    """As much of ``text`` as ``room`` holds, up to the end of a word."""
    if len(text) <= room:
        return text
    cut = text[: room + 1].rpartition(" ")[0]
    return (cut if len(cut) > room // 2 else text[:room]).rstrip()


def _with_text(title: str, lines: list[str], whole: Whole, beginning: bool, german: bool) -> str:
    """The whole notification of a mail or a message: its text comes last and in quotation marks, so nothing in
    it can pass for a line of Puck's."""

    def say(en: str, de: str) -> str:
        return de if german else en

    text = whole.text
    if not text.strip():
        return "\n".join([*lines, _no_text(whole, german)])
    size = len(text.strip())
    left_out = say(
        f"The text of {size} characters is not shown here, only in Puck.",
        f"Der Text mit {size} Zeichen steht hier nicht, nur in Puck.",
    )
    if beginning:
        plain, shown = _line(readable(text)), list(lines)
        if formatted(text):
            shown.append(
                say("Only Puck shows links and pictures.", "Links und Bilder zeigt nur Puck.")
            )
        body = "\n".join([*shown, "Text: " + quoted(plain, german)])
        if _fits(title, body):
            return body
        for room in range(min(MOST_TEXT, len(plain) - 1), LEAST_TEXT - 1, -1):
            start = _words(plain, room)
            missing = len(plain) - len(start)
            said = say(
                f"{missing} of the text's {len(plain)} characters are missing, Puck shows all: ",
                f"Vom Text fehlen {missing} von {len(plain)} Zeichen, ganz steht er in Puck: ",
            )
            body = "\n".join([*shown, said + quoted(start + " …", german)])
            if _fits(title, body):
                return body
    return "\n".join([*lines, left_out])


def _app(whole: Whole, covers: str, german: bool) -> tuple[str, list[str]]:
    app = quoted(whole.app, german)
    title = f"{app} bedienen?" if german else f"Use {app}?"
    lines = [
        f"Puck möchte die App {app} auf dem Bildschirm bedienen."
        if german
        else f"Puck wants to use the app {app} on the screen."
    ]
    if covers == "task":
        lines.append(
            "Ein Ja gilt für die ganze Aufgabe, auch in anderen Apps."
            if german
            else "A yes holds for the whole task, in other apps too."
        )
    return title, lines


def _fits(title: str, body: str) -> bool:
    return (
        len(title) <= MOST_TITLE
        and _length(body) <= MOST_TEXT
        and body.count("\n") < MOST_LINES
        and len(json.dumps([title, body], ensure_ascii=False).encode()) <= MOST_BYTES
        and not _HIDDEN.search(title + body)
    )


def note(
    card: dict[str, Any], request: ApprovalRequest | None, german: bool, beginning: bool = False
) -> Note:
    """The notification for one waiting question. ``card`` is its event in the chat; without a
    ``request`` it is another device's question, of which this server knows only a technical line.
    ``beginning``: the person wants to hear how a mail begins."""
    try:
        kind = Kind(str(card.get("kind") or ""))
    except ValueError:
        kind = None
    warnings, all_said = _warnings(card.get("warnings") or [], german)
    whole = request.whole if request is not None else None
    if whole is None or whole.secret == "all":
        tool = request.tool if request is not None else ""
        title, sentence = say(
            kind,
            german,
            tool=tool,
            service=request.service if request is not None else None,
            host=(request.egress_target or "") if request is not None else "",
            elsewhere=request is None
            or bool(request.args.get("device"))
            or tool.startswith(("phone_", "device_")),
        )
        lines = [sentence]
    elif whole.what in LETTERS:
        title, lines = _letter(whole, german)
    else:
        title, lines = _app(whole, str(card.get("covers") or "once"), german)
    lines, title = [*lines, *warnings], _line(title)
    body = "\n".join(lines)
    more = (
        "Einzelheiten siehst du in Puck. Erlauben kannst du es nur dort."
        if german
        else "Puck shows the details. You can allow it only there."
    )
    if whole is not None:
        full = body
        if whole.what in LETTERS:
            full = _with_text(title, lines, whole, beginning, german)
        if (
            not whole.unshown
            and not whole.secret
            and not _HIDDEN.search(_line(whole.text))
            and all_said
            and kind is not None
            and kind not in APP_ONLY
            # the notification has no room for why, and what it would hand on is not its to say
            and STAYS_HERE not in (request.reasons if request is not None else [])
            and _fits(title, full)
        ):
            assert request is not None
            return Note(title, full, ASK, body, mark(whole, request.args))
        if whole.secret:
            more = (
                "Vielleicht steht ein Passwort oder ein Code darin. Erlauben nur in Puck."
                if german
                else "There may be a password or a code in it. You can allow it only in Puck."
            )
        elif whole.adds:
            more = (
                "Der Dienst ergänzt etwas, etwa die weitergeleitete Mail. Erlauben nur in Puck."
                if german
                else "The service adds something, such as the mail it forwards. "
                "You can allow it only in Puck."
            )
        elif whole.what in LETTERS and whole.unshown and whole.to:
            more = (
                "Der Dienst bekommt noch weitere Angaben. Erlauben kannst du es nur in Puck."
                if german
                else "The service gets more than this. You can allow it only in Puck."
            )
    room = MOST_TEXT - len(more) - 2
    if whole is None and _length(body) > room:
        # what a service says about its tool goes first
        body = "\n".join([*sentence.split("\n")[:1], *warnings])
    short = _HIDDEN.sub("", body)
    while _length(short) > room:
        short = short[: min(len(short) - 2, room - 1)].rstrip() + "…"
    return Note(_HIDDEN.sub("", title)[:MOST_TITLE], f"{short}\n{more}", OPEN, short)


def aloud(card: dict[str, Any], request: ApprovalRequest, german: bool) -> tuple[str, bool]:
    """The question for somebody who is on the phone and does not see it, and whether they can say
    yes there once they heard it: only to a mail whose every word can be read out. The rest is
    named, and waits in the app."""
    said, whole = note(card, request, german), request.whole
    warnings, all_said = _warnings(card.get("warnings") or [], german)
    if (
        whole is not None
        and whole.what in LETTERS
        and request.kind == Kind.SEND
        and all_said
        and not whole.unshown
        and not whole.secret
        and STAYS_HERE not in request.reasons
        and not _HIDDEN.search(_line(whole.subject + whole.text))
    ):
        title, lines = _letter(whole, german)
        text = readable(whole.text).strip()
        if formatted(whole.text) or "://" in text:
            lines.append("Links und Bilder zeigt nur Puck." if german else "Only Puck shows links.")
        lines += [*warnings, "Text:", text or ("Kein Text." if german else "No text.")]
        words = "\n".join([title, *lines])
        if says_all(words):
            return words, True
    return f"{said.title}\n{said.short}", False


def asked_aloud(
    card: dict[str, Any], request: ApprovalRequest, german: bool, whole_text: bool = False
) -> tuple[str, bool]:
    """The question the way one asks it in a conversation, and whether a yes there counts: what
    Puck wants to do, the risks, and the question last. ``whole_text``: they want to hear all of
    a mail. What only the app may allow, and what may hold a password, waits there."""
    said, whole = note(card, request, german), request.whole
    lines = [said.short]
    if whole is not None and whole.unshown and whole.to:
        lines.append(
            "Der Dienst bekommt noch weitere Angaben."
            if german
            else "The service gets more than this."
        )
    if STAYS_HERE in request.reasons:
        lines.append(
            "Dabei geht sehr Persönliches hinaus."
            if german
            else "Something very personal goes out with it."
        )
    if whole_text and whole is not None and whole.what in LETTERS and not whole.secret:
        lines.append(_HIDDEN.sub("", readable(whole.text)).strip())
    may = request.kind not in APP_ONLY and not (whole is not None and whole.secret)
    return "\n".join([*(line for line in lines if line), said.title]), may


def check(card: dict[str, Any], request: ApprovalRequest | None, given: str) -> None:
    """A *Yes* given on a notification: only to a question that may be allowed there, and only
    when what it showed, and all behind it, is what is waiting now. The person's language and
    the choice about a mail's text may have changed since."""
    asks = [
        n
        for german in (False, True)
        for beginning in (False, True)
        if (n := note(card, request, german, beginning)).form == ASK
    ]
    if not asks:
        raise Refused("app", "this can be allowed only in the app")
    if not any(seen(str(card["id"]), n.title, n.body, n.mark) == given for n in asks):
        raise Refused("changed", "this is not the question that was shown")


def full(request: ApprovalRequest, german: bool) -> str:
    """A mail or a message with every word of it, for the question in the app; "" for any other step."""
    whole = request.whole
    if whole is None or whole.what not in LETTERS:
        return ""

    def say(en: str, de: str) -> str:
        return de if german else en

    bare = whole.model_copy(update={"files": []})
    title, lines = _letter(bare, german)
    if len(whole.to) == 1 and whole.to[0] in title:
        lines.insert(0, say("To ", "An ") + whole.to[0] + ".")
    for one in whole.attached:
        lines.append(say("Attachment: ", "Anhang: ") + quoted(cut(one, german), german) + ".")
    if whole.adds:
        lines.append(
            say(
                "The service adds something of its own, such as the mail it forwards.",
                "Der Dienst ergänzt selbst etwas, etwa die weitergeleitete Mail.",
            )
        )
    for name, value in whole.rest.items():
        field, said = quoted(name, german), quoted(cut(value, german), german)
        lines.append(say("Further detail ", "Weitere Angabe ") + f"{field}: {said}.")
    text = whole.text or _no_text(whole, german)
    return "\n".join([*lines, "", text]).strip()


def cut(value: str, german: bool) -> str:
    """A value for the app: one nobody would read to its end, such as a file, says how much of it
    is missing."""
    more = len(value) - MOST_VALUE
    if more <= 0:
        return value
    return value[:MOST_VALUE] + (
        f" … [gekürzt, {more} Zeichen fehlen]"
        if german
        else f" … [cut, {more} characters are missing]"
    )


__all__ = [
    "ASK",
    "OPEN",
    "Note",
    "Refused",
    "aloud",
    "asked_aloud",
    "check",
    "cut",
    "full",
    "note",
    "seen",
]

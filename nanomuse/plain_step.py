"""What Puck wants to do, in a sentence a person says: "Puck wants to send a mail with the service
Homelab". For a notification, which VoiceOver reads and a watch shows, where a tool's name and the
types of its fields help nobody.

The sentence is put together here, from the kind of step (:mod:`nanomuse.permissions`), the name
the owner knows the service by, and words of everyday things found in the tool's own name. No tool
has a sentence of its own. Nothing a model wrote and nothing from outside becomes part of it: a
thing is only looked up, a host has to look like one. What a service says about its tool comes
after it, as a quotation with the service's name before it, and only when it is plain words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from nanomuse.connector_access import sends
from nanomuse.permissions import Kind

#: words in a tool's name, and the thing they stand for; the first row that fits counts
_THINGS: tuple[tuple[frozenset[str], str, str], ...] = tuple(
    (frozenset(words.split()), english, german)
    for words, english, german in (
        ("mail email", "a mail", "eine Mail"),
        ("comment kommentar", "a comment", "einen Kommentar"),
        ("message nachricht sms dm", "a message", "eine Nachricht"),
        ("reminder erinnerung", "a reminder", "eine Erinnerung"),
        ("event calendar appointment meeting termin kalender", "an event", "einen Termin"),
        ("task todo aufgabe", "a task", "eine Aufgabe"),
        ("contact kontakt", "a contact", "einen Kontakt"),
        ("note notiz", "a note", "eine Notiz"),
        ("photo image picture bild foto", "a picture", "ein Bild"),
        ("page seite", "a page", "eine Seite"),
        ("file document datei dokument", "a file", "eine Datei"),
        ("issue ticket", "a ticket", "ein Ticket"),
        ("goal ziel", "a goal", "ein Ziel"),
        ("trigger routine", "a routine", "eine Routine"),
        ("skill", "a skill", "einen Skill"),
        ("post toot tweet beitrag", "a post", "einen Beitrag"),
    )
)
#: things that are sent; the others are published
_LETTERS = ("a mail", "a message")
#: what others notice though nothing is written to them
_SIGNS = frozenset("react like follow vote boost merge release deploy".split())
_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-ZÄÖÜ]?[a-zäöüß]+|[A-Z]+")
_HOST = re.compile(r"(?=.{4,60}$)[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,24}")
#: signs of a technical line, or of a quotation that would end early
_TECHNICAL = re.compile(r"[^\w\s.,;:!?'’&%/+-]|_|https?:|www\.|\w\.\w|\w:\w")
MOST_WORDS = 90


@dataclass(frozen=True)
class Service:
    """A connected service: its name as the owner knows it, the tool's name there, and what the
    service itself says the tool does."""

    name: str
    tool: str = ""
    says: str = ""
    #: the service has a question of its own before it goes on
    asks: bool = False


def readable(name: str) -> str:
    """``home_assistant`` as somebody would write it; "" when no letter is left."""
    words = " ".join(re.sub(r"[^\w\s.&+-]|_|-", " ", name).split())[:40].strip()
    return words[:1].upper() + words[1:] if re.search(r"[^\W\d_]", words) else ""


def quotable(says: str) -> str:
    """The first sentence of a service's description, when it is short and plain; else ""."""
    first = re.split(r"(?<=[.!?])\s|\n", says.strip(), maxsplit=1)[0].strip(" .!?")
    plain = 8 <= len(first) <= MOST_WORDS and " " in first and not _TECHNICAL.search(first)
    return first if plain and first.isprintable() else ""


def quoted(text: str, german: bool) -> str:
    """Words from elsewhere on one line, in quotation marks they cannot close themselves."""
    inner = " ".join(re.sub('[„“”"«»]', "'", text).split())
    return f"„{inner}“" if german else f"“{inner}”"


def name_words(tool: str) -> set[str]:
    """The words in a tool's name, also without their endings."""
    words = {w.lower() for w in _WORD.findall(tool)}
    return (  # and without the ending of a plural or of a German verb
        words
        | {w[:-1] for w in words if w[-1] in "sne"}
        | {w[:-2] for w in words if w[-2:] == "en"}
    )


def _thing(words: set[str]) -> tuple[str, str] | None:
    return next(((en, de) for known, en, de in _THINGS if words & known), None)


def _does(kind: Kind | None, words: set[str], named: bool, german: bool) -> str:
    """The act alone: "send a mail", "eine Mail senden"."""
    thing = _thing(words)
    if not named and thing and thing[0] == "a task":
        thing = None  # in Puck's own tools (phone_task) that is the job itself
    en, de = thing or ("something", "etwas")
    if kind == Kind.READ:
        return (f"{de} ansehen" if thing else "etwas nachsehen") if german else f"look at {en}"
    if kind == Kind.CHANGE:
        return f"{de} anlegen oder ändern" if german else f"create or change {en}"
    if kind == Kind.REPLACE:
        return f"{de} ändern oder überschreiben" if german else f"change or overwrite {en}"
    if kind == Kind.SEND:
        if named and not sends(words):
            # a service's tool nobody can tell about is asked about like one that sends
            return "eine Aktion ausführen" if german else "carry out an action"
        if words & _SIGNS:
            return "etwas tun, das andere sehen" if german else "do something others can see"
        if en == "an event":
            return "zu einem Termin einladen" if german else "invite people to an event"
        if thing and en not in _LETTERS:
            return f"{de} veröffentlichen oder teilen" if german else f"publish or share {en}"
        return f"{de} senden" if german else f"send {en}"
    if kind == Kind.BUY:
        return "etwas kaufen oder buchen" if german else "buy or book something"
    if kind == Kind.DESTROY:
        return f"{de} endgültig löschen" if german else f"delete {en} for good"
    if kind == Kind.COMMAND:
        return "einen Befehl ausführen" if german else "run a command"
    if kind == Kind.SCREEN:
        return "einen Bildschirm oder ein Gerät bedienen" if german else "use a screen or a device"
    if kind == Kind.SHARE and words & {"shell", "python"}:
        return (
            "einen Befehl ausführen, der private Daten weitergeben könnte"
            if german
            else "run a command that could pass on private data"
        )
    if kind == Kind.SHARE:
        return "private Daten weitergeben" if german else "pass on private data"
    return "einen Schritt ausführen" if german else "carry out a step"


def say(
    kind: Kind | None,
    german: bool,
    *,
    tool: str = "",
    service: Service | None = None,
    host: str = "",
    elsewhere: bool = False,
) -> tuple[str, str]:
    """A short question for the title, and the sentence. ``tool`` is one of Puck's own; ``host``
    the address it reaches, ``elsewhere`` for a step on another device."""
    if service and service.asks:
        who = readable(service.name) or ("Ein Dienst" if german else "A service")
        if german:
            return f"Rückfrage von {who}", f"{who} fragt noch etwas, bevor es weitergeht."
        return f"Question from {who}", f"{who} asks something before it goes on."
    does = _does(kind, name_words(service.tool if service else tool), service is not None, german)
    title = f"{does[0].upper()}{does[1:]}?"
    name = readable(service.name) if service else ""
    if name:
        place = f"mit dem Dienst {name} " if german else f" with the service {name}"
    elif elsewhere:
        place = "auf einem anderen Gerät " if german else " on another device"
    elif _HOST.fullmatch(host) and (_thing(name_words(tool)) or ("",))[0] not in _LETTERS:
        if kind in (Kind.SEND, Kind.SHARE):
            place = f"an {host} " if german else f" to {host}"
        else:
            place = f"auf {host} " if german else f" on {host}"
    else:
        place = ""
    sentence = f"Puck möchte {place}{does}." if german else f"Puck wants to {does}{place}."
    if service and kind == Kind.SEND and does in ("eine Aktion ausführen", "carry out an action"):
        sentence += (
            " Ob dabei etwas gesendet wird, ist nicht sicher."
            if german
            else " It is not certain whether that sends something."
        )
    if service and name and (words := quotable(service.says)):
        sentence += (
            f"\n{name} beschreibt es so: {quoted(words, german)}."
            if german
            else f"\n{name} describes it as: {quoted(words, german)}."
        )
    return title, sentence


__all__ = ["Service", "quotable", "name_words", "quoted", "readable", "say"]

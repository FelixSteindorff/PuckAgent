"""What kind of step a tool of a connected service is (:mod:`nanomuse.permissions`).

Reading never asks; sending, buying and deleting ask every time. An MCP server says which of its
tools only read (``readOnlyHint``); not every vendor fills that in, so the name of the tool is read
as well, and where the two disagree the stricter one counts. A ``risk`` the owner wrote into the
settings goes before all of it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Literal

from nanomuse.permissions import EACH_TIME
from nanomuse.permissions import Kind as Step

if TYPE_CHECKING:
    from nanomuse.config import MCPServerSettings

Kind = Literal["read", "change", "delete", "unclear"]

READS = frozenset(
    "get list search find read fetch query view show describe lookup look count check whoami "
    "resolve explain analyze analyse summarize summarise browse inspect preview compare "
    "status retrieve ask calculate validate suggest recommend download export".split()
)
DELETES = frozenset("delete remove purge destroy drop wipe erase trash revoke uninstall".split())
CHANGES = DELETES | frozenset(
    "create add update set edit write send post publish reply comment upload put patch insert "
    "append move copy rename merge close open reopen assign unassign invite share schedule book "
    "order buy pay charge refund transfer cancel approve reject submit run execute exec trigger "
    "start stop restart deploy rollback enable disable archive restore complete mark react like "
    "favourite favorite boost repost follow unfollow mute block join leave save manage modify "
    "change replace duplicate generate import sync subscribe unsubscribe push fork request turn "
    "toggle play pause broadcast apply log record".split()
)
#: words that make a change one of the steps asked about every time (docs/sentinel.md)
SENDS = frozenset(
    "send post publish reply comment invite share forward broadcast announce tweet repost boost "
    "react like follow vote respond submit push merge release deploy senden antworten teilen "
    "veroeffentlichen weiterleiten einladen kommentieren".split()
)
BUYS = frozenset(
    "buy order pay charge refund transfer book purchase checkout subscribe donate kaufen "
    "bestellen bezahlen buchen".split()
)
#: what somebody else sees or pays for as soon as it exists
_SEEN = frozenset("issue pull review mail email message invitation notification pr".split())
_COSTS = frozenset("booking reservation payment subscription purchase".split())
_FOR_GOOD = (DELETES - {"trash"}) | {"cancel", "unsubscribe", "loeschen", "stornieren", "kuendigen"}
_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def _hint(tool: Any) -> bool | None:
    notes = getattr(tool, "annotations", None)
    for name in ("read_only_hint", "readOnlyHint"):
        value = getattr(notes, name, None)
        if value is not None:
            return bool(value)
    return None


def kind(tool: Any) -> Kind:
    """What one listed tool does, by the vendor's own note and by its name."""
    # "system_log__get_entries": what stands before the double underscore is the place, not the act
    words = [w.lower() for w in _WORD.findall(tool.name.rsplit("__", 1)[-1])]
    first = next((w for w in words if w in READS or w in CHANGES), None)
    by_name: Kind = "unclear"
    if first in READS:
        # "search_and_replace", "get_or_create"
        also = {"and", "or"} & set(words) and CHANGES & set(words)
        by_name = "change" if also else "read"
    elif first is not None:
        by_name = "delete" if DELETES & set(words) else "change"
    hint = _hint(tool)
    if hint is True:
        return by_name if by_name in ("change", "delete") else "read"
    if hint is False:
        return "delete" if by_name == "delete" else "change"
    return by_name


_NEW = frozenset("create add make open new".split())


def sends(words: set[str]) -> bool:
    """Whether a tool with these words in its name says that something reaches somebody."""
    return bool(words & SENDS or (words & _NEW and words & _SEEN))


#: what destroys by its name. *Remove* and *drop* mostly take a label off or a song out of a list
_LOSES = frozenset("delete erase purge wipe destroy loeschen".split())


def loses(tool: Any) -> bool:
    """Whether the name of a tool that deletes for good says that something is gone, rather
    than ended or taken back."""
    words = {w.lower() for w in _WORD.findall(tool.name.rsplit("__", 1)[-1])}
    return bool(words & _LOSES) and "trash" not in words


def step(tool: Any, does: Kind) -> Step:
    """The kind of step a tool that does more than read is, by its name."""
    words = {w.lower() for w in _WORD.findall(tool.name.rsplit("__", 1)[-1])}
    if does == "delete" and not words & _FOR_GOOD:
        return Step.CHANGE  # into the bin
    if does == "delete" or words & _FOR_GOOD:
        return Step.DESTROY
    new = words & _NEW
    if words & BUYS or (new and words & _COSTS):
        return Step.BUY
    if words & {"draft", "drafts"}:
        return Step.CHANGE
    if sends(words):
        return Step.SEND
    return Step.CHANGE


#: with these in its name a tool writes to somebody, whoever runs the service
_TO_PEOPLE = frozenset(
    "mail mails email emails sms message messages nachricht nachrichten dm reply antworten forward "
    "weiterleiten invite invitation einladen share teilen".split()
)
#: what speaks to one's own rooms and devices
_OWN_DEVICES = frozenset(
    "notify notification notifications broadcast announce announcement toast device devices geraet "
    "speaker speakers lautsprecher tv display".split()
)
#: fields that say who gets it, as :func:`_field` writes them
_WHO = frozenset(
    "to an recipient recipients recipientid recipientids empfaenger empfänger toemail phone "
    "phonenumber chat chatid user userid username contact contactid attendees guests "
    "invitees".split()
)
#: verbs that cost money whatever the service is about, and those that also mean something else:
#: to order a list, to book as a noun, to transfer a song, to charge a car, to subscribe to a feed
_PAYS = frozenset("buy purchase pay checkout donate kaufen bestellen bezahlen".split())
_ORDERS = frozenset(("order", "book"))
_PLACES = _NEW | {"place", "submit"}
_MONEY = frozenset("money funds geld payment".split())
_LISTS = frozenset("list lists liste listen einkaufsliste wishlist sort position".split())


def _field(name: str) -> str:
    return re.sub(r"[\W_]+", "", name).lower()


def _at_home(tool: Any, by_name: Step) -> Step:
    """What a service of one's own does besides changing something there. Most of what its tools
    are called after stays in the house: a broadcast goes to the speakers, posting a document
    files it. What reaches a person or costs money is that at home as well."""
    words = [w.lower() for w in _WORD.findall(tool.name.rsplit("__", 1)[-1])]
    said = set(words)
    if by_name == Step.SEND:
        schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None) or {}
        if any(_field(str(name)) in _WHO for name in schema.get("properties") or {}):
            return Step.SEND
        if said & _TO_PEOPLE and not said & _OWN_DEVICES:
            return Step.SEND
    if by_name == Step.BUY and not said & _LISTS:
        first, last = words[0], words[-1]
        if (
            said & _PAYS
            or said & _MONEY
            or first in _ORDERS
            or (last in _ORDERS | {"booking", "reservation"} and said & _PLACES)
        ):
            return Step.BUY
    return Step.CHANGE


def service_of(cfg: MCPServerSettings) -> dict[str, Any] | None:
    """The catalogue entry this server was connected from, or None for one added by hand."""
    # here, not above: the helper on a person's computer (nanomuse/helper) uses this file and has
    # no network library
    from nanomuse import connectors

    try:
        row = connectors.entry(cfg.name)
    except KeyError:
        return None
    if "service" in row:
        return row if cfg.service == row["service"] else None
    if "npm" in row:
        return row if cfg.command and not cfg.url else None
    url = (cfg.url or "").split("?")[0]
    if "path" in row:
        return row if connectors.endpoint_root(row) in url else None
    return row if url == row["url"].split("?")[0] else None


def assumptions(cfg: MCPServerSettings, tool: Any, row: dict[str, Any] | None) -> dict[str, Any]:
    """The :class:`MCPTool` fields that follow from the rule above; empty where it says nothing.
    What the owner set for the server or for this tool goes before it."""
    policy = cfg.tools.get(tool.name)
    does = kind(tool)
    by_name = step(tool, does)
    risk = policy.risk if policy and policy.risk is not None else cfg.risk
    if risk.value == "sensitive":
        # asked about every time; the name only says what for
        return {"kind": by_name if by_name in EACH_TIME else Step.SEND}
    named = policy is not None and policy.risk is not None
    if (named or risk.value == "safe") and does != "read" and by_name in (Step.SEND, Step.BUY):
        # "safe" is about risk; that something goes out in their name is asked about all the same
        return {"kind": by_name}
    if named:
        # the owner's word for this one tool: also that its deletion lands in a trash
        return {"kind": Step.READ if risk.value == "safe" else Step.CHANGE}
    if risk.value == "safe":
        # said of the whole server, not of the one tool in it that deletes for good
        return {"kind": by_name if does != "read" and by_name in EACH_TIME else Step.READ}
    if row is None:
        return {"kind": Step.READ if does == "read" else by_name}
    at_home = "auth" not in row
    may_change = True
    if tool.name in (row.get("asks") or ()):
        return {"risk": "sensitive", "kind": Step.SEND}
    if does == "unclear" and not at_home and row["auth"]["kind"] == "oauth":
        may_change = False
    if does == "read":
        return {"risk": "safe", "settled": True, "kind": Step.READ}
    if at_home:
        # one's own server: switching a lamp or filing a letter sends nothing to anyone
        at = Step.DESTROY if does == "delete" else _at_home(tool, by_name)
        if at in (Step.SEND, Step.BUY):
            return {"risk": "sensitive", "kind": at}
        return {
            "risk": "sensitive" if does == "delete" else "moderate",
            "settled": True,
            "kind": at,
        }
    if does == "unclear" or not may_change:
        return {"kind": Step.SEND}  # nobody can say what it does
    if by_name == Step.CHANGE:
        # in the person's own account, but somebody else's place
        return {"risk": "moderate", "settled": True, "kind": Step.REPLACE}
    return {"risk": "sensitive", "kind": by_name}


__all__ = ["Kind", "assumptions", "kind", "loses", "service_of", "step"]

"""Looks up what a message answers (nanomuse/agent/quote.py): the id comes from the app, the words
from here."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from nanomuse.agent.quote import MESSAGE, MOST, POST, Quote, excerpt, is_private, mixed

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService, Thread

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
#: what somebody can answer in a chat; a question of Puck's that waits is a card of its own
_KINDS = {"user": "user", "assistant": "puck", "question": "puck"}


def clean(wanted: Any) -> dict[str, Any] | None:
    """``{"kind", "id"}`` as an app sends it; None for no reply. ValueError for anything else.
    A phone has posts of its own that never leave it; it sends their words along (``whole``)."""
    if not wanted:
        return None
    kind = wanted.get("kind") if isinstance(wanted, dict) else None
    found = str(wanted.get("id") or "") if isinstance(wanted, dict) else ""
    if kind not in (MESSAGE, POST) or not ID.fullmatch(found):
        raise ValueError("reply_to needs a kind (message or post) and an id")
    out: dict[str, Any] = {"kind": kind, "id": found}
    if kind == POST and wanted.get("whole") is True:
        out |= {"whole": True, "title": excerpt(str(wanted.get("title") or ""), 200)}
        out["text"] = str(wanted.get("text") or "")[: MOST[POST]]
    return out


def kept(value: Any) -> dict[str, Any] | None:
    """What another device kept with a reply of its own, as the relay brings it."""
    try:
        out = clean({**value, "whole": False}) if isinstance(value, dict) else None
    except ValueError:
        return None
    if out is not None:
        if (by := value.get("by")) in ("puck", "user"):
            out["by"] = by
        for name in ("title", "text"):
            if words := str(value.get(name) or ""):
                out[name] = excerpt(words)
    return out


def find_event(thread: Thread, wanted: str) -> dict[str, Any] | None:
    """A message by the id it has here or on every device."""
    return next(
        (e for e in thread.timeline.events if wanted in (e.get("id"), e.get("mid"))),
        None,
    )


def look_up(svc: MuseService, thread: Thread, wanted: dict[str, Any]) -> Quote:
    """What is answered. When it was deleted meanwhile the reply still arrives, with the words
    that were kept with it, or without any."""
    kind, found = str(wanted["kind"]), str(wanted["id"])
    if kind == MESSAGE:
        event = find_event(thread, found)
        if event is not None and event.get("type") in _KINDS and str(event.get("text") or ""):
            mid = found
            if event["type"] != "question":
                known = event.get("mid")
                mid = svc.sync.mid_of(thread, event)
                if not known:
                    svc.ui.patch(thread.id, event["id"], mid=mid)
            return Quote(
                MESSAGE,
                mid,
                str(event["text"]),
                by=_KINDS[event["type"]],
                at=_minute(event.get("ts")),
            )
    else:
        for post in posts(svc):
            # another device knows a post of this one by the id the sync gave it
            if found in (post.get("id"), svc.sync.feed._fid(str(post.get("id") or ""))):
                return Quote(
                    POST,
                    found,
                    str(post.get("body") or ""),
                    str(post.get("title") or ""),
                    at=_minute(post.get("ts")),
                    private=is_private(post),
                )
    return Quote(
        kind,
        found,
        str(wanted.get("text") or ""),
        str(wanted.get("title") or ""),
        by=str(wanted.get("by") or ""),
        private=kind == POST,
        gone=wanted.get("whole") is not True,
    )


def posts(svc: MuseService) -> list[dict[str, Any]]:
    """Those of the Feed, and the saved ones that are not in it any more."""
    saved = svc.rooms.state["posts"]
    return [*svc.feed_posts()["posts"], *svc.sync.feed.posts(), *saved]


def in_text(svc: MuseService, text: str) -> Quote | None:
    """The post an older app put into the words of the message."""
    return mixed(text, posts(svc)) if text else None


def answers_question(svc: MuseService, thread: Thread, quote: Quote | None) -> bool:
    """Whether a message goes to the question that is open: one that answers nothing does, and one
    that answers exactly this question. That is its card, or the bubble right in front of it in the
    same run when it holds the question too: the same words further up asked about something
    else."""
    if quote is None or quote.mixed:
        return True
    question = svc.ui.open_question(thread.id)
    if question is None or quote.kind != MESSAGE:
        return False
    if quote.id == question["id"]:
        return True
    asked = str(question.get("text") or "").strip()
    before = _before(thread, question)
    return (
        before is not None
        and quote.id in (before.get("id"), before.get("mid"))
        and bool(asked)
        and asked in str(before.get("text") or "")
    )


def _before(thread: Thread, question: dict[str, Any]) -> dict[str, Any] | None:
    """The last message of Puck's before a question, from the run that asks it."""
    seen = False
    for event in reversed(thread.timeline.events):
        if not seen:
            seen = event is question or event.get("id") == question["id"]
        elif event.get("type") == "assistant":
            return event
        elif event.get("type") == "user" or (event.get("type") == "notice" and event.get("source")):
            return None  # the run began here
    return None


def _minute(ts: Any) -> str:
    return str(ts or "")[:16].replace("T", " ")


__all__ = ["answers_question", "clean", "find_event", "in_text", "kept", "look_up", "posts"]

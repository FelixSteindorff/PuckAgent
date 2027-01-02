"""The iPhone tells something by itself, also with its app closed (docs/hub.md, "Events of the
iPhone"). It comes sealed, by the same way as any change a phone makes (``/v1/me/plan``).

What was told is kept in a list (:mod:`nanomuse.phone_events`), starts the routines that wait for
it, and goes to the ``watch`` routine with the mail and the events (:mod:`.arrivals`). Without
such a routine the review in the background looks at it (:mod:`.context_watch`).

The same way it fetches what this server wants to know of it, and answers
(:mod:`nanomuse.phone_questions`).
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from nanomuse.phone_events import KEEP, MOVEMENT, SOURCES, TOLD, Seal, read_event
from nanomuse.sources import Reach

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

OPS = ("phone_key", "phone_sealed")
MAX_AT_ONCE = 50


class PhoneInbox:
    def __init__(self, service: MuseService):
        self.svc = service
        self._seal: Seal | None = None

    @property
    def seal(self) -> Seal:
        if self._seal is None:
            self._seal = Seal(self.svc.data_dir / "phone.key")
        return self._seal

    def apply(self, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("op") == "phone_key":
            return {"key": self.seal.public}
        return {"sealed": self.seal.answer(body, self._act)}

    def _act(self, body: dict[str, Any]) -> dict[str, Any]:
        questions = self.svc.app.phone_questions
        call = body.get("call")
        if call == "events":
            return self._events(body)
        if call == "questions":
            return {"questions": questions.waiting(str(body.get("device_id") or ""))}
        if call == "answers":
            return {"taken": questions.answered(body.get("answers"))}
        return {"error": "unknown_call"}

    def _events(self, body: dict[str, Any]) -> dict[str, Any]:
        """``taken``: what the phone need not send again. ``refused``: the same, and why."""
        sources, store = self.svc.app.sources, self.svc.app.phone_events
        taken: list[str] = []
        refused: dict[str, str] = {}
        raw = body.get("events")
        device = str(body.get("device") or "")
        for one in raw[:MAX_AT_ONCE] if isinstance(raw, list) else []:
            event = read_event(one, device, time.time(), motion=sources.automatic(MOVEMENT))
            if event is None:
                if isinstance(one, dict):
                    refused[str(one.get("id") or "")[:64]] = "unknown"
                continue
            reach = sources.reach(event.source)
            if reach is Reach.OFF or (reach is Reach.ASKED and event.source != TOLD):
                refused[event.id] = reach.value
                continue
            # on request it waits in the list until somebody asks; what no routine takes stays
            # open for the review in the background
            if store.take(event) and (reach is not Reach.AUTO or self.svc.arrivals.phone(event)):
                store.done([event.id])
            taken.append(event.id)
        if taken:
            self.svc.bus.publish({"kind": "sources"})
        return {
            "taken": taken,
            "refused": refused,
            "reach": {s: sources.reach(s).value for s in (*SOURCES, MOVEMENT)},
        }

    # ------------------------------------------------------------------ for the page Sources
    def view(self) -> dict[str, Any]:
        store = self.svc.app.phone_events
        return {"days": store.keep_days, "would_go": store.would_go()}

    def set_keep(self, days: Any) -> None:
        if isinstance(days, bool) or days not in KEEP:
            raise ValueError("days must be one of " + ", ".join(map(str, KEEP)))
        connections = self.svc.connections
        connections.data = {**connections.data, "phone_keep_days": days}
        connections._save()
        self.svc.app.phone_events.sweep(now_too=True)
        self.svc.bus.publish({"kind": "sources"})

    def forget(self, source: str) -> None:
        """Delete what is kept of one source, and what still waits to be handed over."""
        if source not in SOURCES:
            raise KeyError(source)
        self.svc.app.phone_events.forget(source)
        self.svc.arrivals.forget(source)
        self.svc.bus.publish({"kind": "sources"})


__all__ = ["OPS", "PhoneInbox"]

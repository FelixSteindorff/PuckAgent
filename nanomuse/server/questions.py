"""The question that is open in a chat (docs/app.md, "A question with answers to tap").

There is at most one, and it is the message itself: an ``assistant`` event with ``ask``, which holds
the question without the list, the answers, and whether it is open. Nothing waits for it, so it stays
open over days and restarts, until the person writes in the chat, whatever they write, or a run they
set going asks something new. A question that was closed never opens again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from nanomuse.agent.ask import Ask, chosen
from nanomuse.agent.quote import MESSAGE, Quote, excerpt
from nanomuse.schema import ToolResult
from nanomuse.sentinel.gate import current_task

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService, Thread

ASKED = (
    "Asked. It stands in the chat now and your turn ends here; the answer comes as the user's next "
    "message, whenever they get to it."
)
READ_FIRST = "Not asked: the user has written something meanwhile. Read that first."
LATER = (
    "Not asked yet: another question of yours is still open in this chat, and the user answers one "
    "at a time. This work pauses here and is taken up again when that one is settled."
)
NOT_NOW = (
    "Not asked: another question of yours is still open in this chat. Go on without the answer, "
    "and say in your last message what is left to decide."
)


class Answered(ValueError):
    """The question is not open any more: answered on another device, or the chat went on."""


@dataclass
class Meant:
    """What a message of the person's is to the question that was open."""

    note: list[str] = field(default_factory=list)
    #: the task the question came from, when this is its answer: what was allowed there holds on
    task: str = ""


class Questions:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        self._open: dict[str, str] = {}  # thread → the message
        # thread → what its run ends with, and the task that asks
        self._asking: dict[str, tuple[Ask, str]] = {}
        self._put_back: set[str] = set()  # threads whose run wanted to ask and may not yet
        # message → task. Only here: after a restart everything is asked for anew
        self._tasks: dict[str, str] = {}
        self._task = ""

    # ------------------------------------------------------------------ which one is open
    def restore(self, thread: Thread) -> None:
        self._open.pop(thread.id, None)
        by = ""
        for event in reversed(thread.timeline.events):
            if (event.get("ask") or {}).get("open"):
                if by:  # written while the server was back on 1.3.0, which closes no question
                    ask = {**event["ask"], "open": False, "by": by}
                    thread.timeline.update(event["id"], ask=ask)
                else:
                    self._open[thread.id] = event["id"]
                return
            if event.get("type") == "user":
                by = event["id"]

    def open(self, thread_id: str) -> dict[str, Any] | None:
        thread = self.svc.threads.get(thread_id)
        event = thread.timeline.get(self._open.get(thread_id, "")) if thread else None
        return event if event is not None and (event.get("ask") or {}).get("open") else None

    def count(self) -> int:
        return sum(self.open(thread_id) is not None for thread_id in list(self._open))

    def goals(self) -> set[str]:
        """The goals that wait for an answer."""
        found = (self.open(thread_id) for thread_id in list(self._open))
        return {str(e["ask"]["goal"]) for e in found if e is not None and e["ask"].get("goal")}

    # ------------------------------------------------------------------ asking
    def begin(self, thread_id: str) -> None:
        self._asking.pop(thread_id, None)
        self._put_back.discard(thread_id)

    def ask(self, thread_id: str, question: Ask) -> ToolResult:
        """What ``ask_user`` comes back with. The message itself follows at the end of the run."""
        thread = self.svc.threads[thread_id]
        if thread.agent.next_heard() is not None:
            return ToolResult.fail(READ_FIRST)
        run = thread.running
        if self.open(thread_id) is not None and run is not None and run.run != "person":
            # two goals would push each other's question out for ever
            if not run.delivery or self.svc._reminder(run.delivery) is not None:
                return ToolResult.fail(NOT_NOW)
            self._put_back.add(thread_id)
            return ToolResult(output=LATER, stop=True)
        task = current_task()
        self._asking[thread_id] = (question, task.id if task else "")
        return ToolResult(output=ASKED, system=question.written(), stop=True)

    def put_back(self, thread_id: str) -> bool:
        return thread_id in self._put_back

    def record(self, thread: Thread, final: str) -> dict[str, Any] | None:
        """What stands with the last message of a run that ends with a question; None for any other
        run. What somebody wrote in the meantime, or a call that tells it elsewhere, closes it."""
        if (asked := self._asking.pop(thread.id, None)) is None:
            return None
        question, self._task = asked
        missed = thread.behind or any(
            getattr(item, "run", "person") == "person"
            for item in thread.inbox._queue  # type: ignore[attr-defined]
        )
        self.close(thread.id)
        ask: dict[str, Any] = {
            "text": question.without_list(final),
            "options": list(question.options),
            "open": not missed and not self.svc.calls.is_beside(thread),
        }
        delivery = thread.running.delivery if thread.running else ""
        source = self.svc.deliveries.get(delivery) if delivery else None
        if source is not None and source.kind == "goal":
            ask["goal"] = source.source_id
        return ask

    def opened(self, thread: Thread, event: dict[str, Any]) -> None:
        """Its message is in the chat."""
        self._open[thread.id] = event["id"]
        self._tasks[event["id"]] = self._task
        self.svc.bus.publish({"kind": "asked", "event": event})

    # ------------------------------------------------------------------ answers
    def close(self, thread_id: str, by: str = "") -> None:
        """The buttons go, on every device. ``by`` is the message that did it."""
        event = self.open(thread_id)
        self._open.pop(thread_id, None)
        if event is None:
            return
        ask = {**event["ask"], "open": False, **({"by": by} if by else {})}
        self.svc.ui.patch(thread_id, event["id"], ask=ask)
        self._settle(event["id"])

    def gone(self, thread: Thread) -> None:
        """Messages were deleted, and the question may have been among them."""
        if (event_id := self._open.get(thread.id)) and self.open(thread.id) is None:
            del self._open[thread.id]
            self._settle(event_id)

    def _settle(self, event_id: str) -> None:
        self.svc._settled({"type": "question", "id": event_id}, shown=True)
        self.svc.wake()  # work that had to wait with its own question

    def wrote(self, event: dict[str, Any]) -> None:
        """The person's message is in the chat."""
        self.close(str(event["thread"]), by=str(event["id"]))

    def before(self, thread: Thread, mid: str = "") -> dict[str, Any] | None:
        """The question a message of the person's meets: the open one, or the one it closed when
        it came over the sync, ahead of its run."""
        if (event := self.open(thread.id)) is not None or not mid:
            return event
        known = next((e for e in thread.timeline.events if e.get("mid") == mid), None)
        return self.closed_by(thread, known) if known is not None else None

    def closed_by(self, thread: Thread, event: dict[str, Any]) -> dict[str, Any] | None:
        events = reversed(thread.timeline.events)
        return next((e for e in events if (e.get("ask") or {}).get("by") == event["id"]), None)

    def picked(self, thread: Thread, choice: dict[str, Any], mid: str) -> tuple[str, str]:
        """The words of a tapped answer and the id of its question. The app says only which."""
        found, n = str(choice.get("id") or ""), choice.get("n")
        event = self.before(thread, mid)
        if event is None or found not in (event["id"], event.get("mid")):
            raise Answered("this question is not open any more")
        options = event["ask"].get("options") or []
        if type(n) is not int or not 0 <= n < len(options):
            raise ValueError("no such answer")
        return str(options[n]), str(event["id"])

    def came_after(self, thread: Thread, event_id: str) -> bool:
        """Whether something was said since the question, so that an answer has to name it."""
        for event in reversed(thread.timeline.events):
            if event["id"] == event_id:
                return False
            if event.get("type") in ("user", "assistant") and event.get("text"):
                return True
        return True

    def meant(
        self, event: dict[str, Any] | None, text: str, about: Quote | None, picked: bool = False
    ) -> Meant:
        """For the model, and for what was allowed in the task that asked."""
        if event is None:
            return Meant()
        ask = event["ask"]
        task = self._tasks.get(event["id"], "")
        asked = f"“{excerpt(str(ask.get('text') or ''))}”"
        if picked:
            return Meant(
                [
                    "They tapped one of the answers you offered. The words are yours, and the tap "
                    "answers the question; it agrees to nothing beyond that."
                ],
                task,
            )
        if about is not None and not about.mixed:
            if about.kind == MESSAGE and about.id in (event["id"], event.get("mid")):
                return Meant(task=task)
            return Meant([f"It does not answer your question {asked}, which was open until now."])
        n = chosen(ask.get("options") or [], text)
        if n is not None:
            return Meant([f"It answers your question {asked}: {ask['options'][n]}."], task)
        return Meant(
            [
                f"Your question {asked} was open until now. The user wrote this instead of tapping "
                "an answer: see whether it is one."
                if ask.get("options")
                else f"Your question {asked} was open until now: see whether this answers it."
            ]
        )


__all__ = ["Answered", "Meant", "Questions"]

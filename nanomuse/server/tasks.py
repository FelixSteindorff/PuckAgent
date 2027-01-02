"""What this runtime has to do, is doing and has done, as one list for every device.

Nothing here is stored: the overview is read from the chats, the hand-off of scheduled work
(:mod:`nanomuse.server.outbox`), the goals and the reminders each time. A goal itself is not a
task; the steps worked on for it are, and they name it. A routine is not one either, its next
run and its past runs are.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from nanomuse.clock import local_time
from nanomuse.reminders.store import name_of
from nanomuse.schema import MAIN_THREAD
from nanomuse.server import ask_note
from nanomuse.server.events import STOPPED_NOTICE
from nanomuse.server.failures import spelled_out
from nanomuse.tools.terminate import NO_SUMMARY

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService, Thread

SECTIONS = ("waiting", "running", "planned", "done")
KEEP_DAYS = 7
KEEP_DONE = 30
#: a routine's next run is listed when it is this near
SOON = timedelta(hours=24)
#: a message is a task of its own once the work took this long, or when it made a file
LONG_S = 60

GOAL = "Working on your goal: "
CHECK_IN = "Check-in: "
REMINDER = "Reminder: "
ROUTINE = "Routine: "
WEBHOOK = "Webhook: "
#: a goal without a date is not planned, it goes on; near its date the next step is
DUE_SOON = timedelta(days=7)


def _time(value: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else local_time(when)


def _line(text: Any, limit: int = 160) -> str:
    """The first line that says something, without Markdown around it."""
    for raw in str(text or "").splitlines():
        line = raw.strip().lstrip("#>*- ").replace("**", "").strip()
        if line:
            return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
    return ""


def _said(text: str) -> str:
    """What a run reported; nothing when it only says that it ended."""
    return "" if text.strip().startswith("Task finished with status:") else _line(text, 300)


class Tasks:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc

    # ------------------------------------------------------------------ the view
    def view(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        threads = self.svc.visible_threads()
        waiting = [row for t in threads for row in self._asks(t)]
        waiting += self._proposals()
        waiting.sort(key=lambda r: str(r["at"] or ""))
        asked = {row["thread"] for row in waiting if row["kind"] != "proposal"}
        running = [self._running(t) for t in threads if t.busy and t.id not in asked]
        running += self._elsewhere()
        done = [row for t in threads for row in self._done(t, now)]
        done.sort(key=lambda r: str(r["at"]), reverse=True)
        return {
            "waiting": waiting,
            "running": running,
            "planned": self._planned(now),
            "done": done[:KEEP_DONE],
        }

    def waiting_count(self) -> int:
        return sum(len(self._asks(t)) for t in self.svc.visible_threads()) + len(self._proposals())

    def _row(self, kind: str, title: str, thread: str = "", **more: Any) -> dict[str, Any]:
        """``chat``: the conversation as the other devices know it, ``main`` or its sync id."""
        owner = self.svc.threads.get(thread)
        chat = "main" if thread == MAIN_THREAD else (self.svc.sync.cid_of(thread) or "")
        return {
            "id": "",
            "kind": kind,
            "title": title,
            "detail": "",
            "goal_id": "",
            "goal": "",
            "at": "",
            "state": "",
            "thread": thread if owner else "",
            "thread_title": owner.title if owner else "",
            "chat": chat if owner else "",
            "event": "",
            **more,
        }

    # ------------------------------------------------------------------ waiting for the person
    def _asks(self, t: Thread) -> list[dict[str, Any]]:
        """The cards of a chat that somebody still listens to; one left over from before a
        restart has nobody behind it."""
        ui, out = self.svc.ui, []
        if (ev := self.svc.questions.open(t.id)) is not None:
            title = _line(ev["ask"]["text"], 400)
            text = str(ev.get("text") or "")
            out.append(
                self._row(
                    "question",
                    title,
                    t.id,
                    id=str(ev["id"]),
                    event=str(ev["id"]),
                    mid=self.svc.sync.mid_of(t, ev),
                    at=ev.get("ts") or "",
                    state="waiting",
                    detail="" if text.strip() == title else text[:2000],
                    **self._goal_of(str(ev.get("about") or "")),
                )
            )
        for ev in t.timeline.tail(400):
            if ev.get("status") != "pending":
                continue
            kind, eid = ev.get("type"), str(ev["id"])
            common = {"id": eid, "event": eid, "at": ev.get("ts") or "", "state": "waiting"}
            if kind == "approval":
                if eid not in ui.pending_approvals and eid not in self.svc.hub.remote_approvals:
                    continue
                asked = ui.asked.get(eid)
                about = [*(ev.get("warnings") or []), *(ev.get("reasons") or [])]
                goal = self._goal_of(str(ev.get("purpose") or ""))
                out.append(
                    self._row(
                        "approval",
                        _line(ev.get("summary"), 400) or str(ev.get("tool") or ""),
                        t.id,
                        **common,
                        **goal,
                        detail="\n".join(str(x) for x in about)[:1000],
                        purpose=str(ev.get("purpose") or "")[:300],
                        risk=str(ev.get("risk") or ""),
                        # a mail with every word, for the question on the phone
                        whole=ask_note.full(asked, self.svc._german()) if asked else "",
                        # what a yes covers: this step, or this kind of step for the task
                        covers=str(ev.get("covers") or "once"),
                        # a yes takes a passkey, a PIN or Face ID where one is set up
                        by_hand=ev.get("by_hand") is True,
                        amount=str(ev.get("amount") or ""),
                        kind_of_step=str(ev.get("kind") or ""),
                        scopes=["once"],  # for a device of an earlier version
                        timeout=int(ev.get("timeout") or ui.approval_timeout),
                    )
                )
        for hold in self.svc.holds_view():
            if (
                hold.get("thread") == t.id
                and hold.get("status") == "on"
                and hold.get("by") != "user"
            ):
                hid = str(hold.get("id") or "")
                out.append(
                    self._row("hold", str(hold.get("reason") or ""), t.id, id=hid, state="waiting")
                )
        return out

    def _proposals(self) -> list[dict[str, Any]]:
        """A changed plan the person has not answered."""
        return [
            self._row(
                "proposal",
                _line((g.proposal or {}).get("reason"), 300),
                id=f"proposal:{g.id}",
                goal_id=g.id,
                goal=g.title,
                detail="\n".join(str(s) for s in (g.proposal or {}).get("steps") or [])[:1500],
                at=g.updated_at,
                state="waiting",
            )
            for g in self.svc.app.goals.list("active")
            if g.proposal
        ]

    # ------------------------------------------------------------------ under way
    def _running(self, t: Thread) -> dict[str, Any]:
        common = {"id": f"run:{t.id}", "at": t.running_since, "state": "running"}
        work = t.running
        delivery = self.svc.deliveries.get(work.delivery) if work and work.delivery else None
        if delivery is not None:
            return self._scheduled(delivery.kind, delivery.source_id, delivery.label, t.id, common)
        said = next((e for e in reversed(t.timeline.events) if e.get("type") == "user"), None)
        return self._row("chat", _line((said or {}).get("text")) or t.title, t.id, **common)

    def _elsewhere(self) -> list[dict[str, Any]]:
        """Another device of the account is answering in a chat that is here too."""
        out = []
        for w in self.svc.sync.working_view():
            tid = str(w.get("thread") or "")
            thread = self.svc.threads.get(tid)
            if thread is None or thread.busy or w.get("state") in ("idle", "done"):
                continue
            at = datetime.fromtimestamp(float(w.get("at") or 0), UTC).isoformat(timespec="seconds")
            out.append(
                self._row(
                    "chat",
                    thread.title,
                    tid,
                    id=f"run:{tid}",
                    at=at,
                    state="elsewhere",
                    detail=str(w.get("device_name") or ""),
                )
            )
        return out

    def _scheduled(
        self, kind: str, source: str, label: str, thread: str, common: dict[str, Any]
    ) -> dict[str, Any]:
        """A run the schedule, a goal or an event started, named by what it is about."""
        app = self.svc.app
        if kind in ("goal", "goal_check"):
            goal = app.goals.get(source)
            title = goal.title if goal else label.split(": ", 1)[-1]
            step = goal.next_step.title if goal and goal.next_step and kind == "goal" else ""
            return self._row(
                "step", step or title, thread, **common, goal_id=source if goal else "", goal=title
            )
        if kind == "reminder":
            item = app.reminders.get(source)
            text = item.name if item else name_of(label.split(": ", 1)[-1])
            routine = item.kind == "task" if item else label.startswith(ROUTINE)
            return self._row("routine" if routine else "reminder", _line(text), thread, **common)
        return self._row("event", _line(label.removeprefix(WEBHOOK)), thread, **common)

    # ------------------------------------------------------------------ planned, or waiting for something
    def _planned(self, now: datetime) -> list[dict[str, Any]]:
        svc, out = self.svc, []
        running = {t.running.delivery for t in svc.threads.values() if t.running}
        for d in svc.deliveries.pending():
            if d.id not in running:
                common = {"id": f"queued:{d.id}", "state": "queued", "held": bool(d.held)}
                if d.asks:
                    common["asks"] = True  # it waits for the question that is open, not a model
                out.append(self._scheduled(d.kind, d.source_id, d.label, d.thread, common))
        queued = {row["goal_id"] for row in out if row["goal_id"]}
        later: list[dict[str, Any]] = []
        for status in ("active", "paused"):
            for r in svc.app.reminders.list(status):
                at = _time(r.next_at)
                if r.repeat and (status == "paused" or at is None or at - now > SOON):
                    continue
                later.append(
                    self._row(
                        "routine" if r.kind == "task" else "reminder",
                        r.name,
                        r.thread,
                        id=f"reminder:{r.id}",
                        routine_id=r.id,
                        repeat=r.repeat,
                        detail=r.text[:2000] if r.name != r.text.strip() else "",
                        at=r.next_at,
                        state="paused" if status == "paused" else "planned",
                    )
                )
        later.sort(key=lambda r: (not r["at"], str(r["at"])))
        steps = []
        for g in svc.app.goals.list("active"):
            if g.id in queued:
                continue
            row = {"goal_id": g.id, "goal": g.title, "id": f"goal:{g.id}"}
            if g.waiting_for:
                steps.append(
                    self._row("step", g.waiting_for, **row, at=g.recheck, state="waiting_for")
                )
            elif g.next_step is not None and self._near(g.due, now):
                steps.append(self._row("step", g.next_step.title, **row, at=g.due, state="planned"))
        return [*out, *later, *steps]

    @staticmethod
    def _near(due: str, now: datetime) -> bool:
        at = _time(due)
        return at is not None and at - now <= DUE_SOON

    # ------------------------------------------------------------------ done
    def _done(self, t: Thread, now: datetime) -> list[dict[str, Any]]:
        """The finished work of a chat: every scheduled run that had something to say, and the
        messages that took real work. A run that reported nothing is not listed."""
        since = now - timedelta(days=KEEP_DAYS)
        out: list[dict[str, Any]] = []
        asked: dict[str, Any] | None = None
        made = False
        for ev in t.timeline.events:
            kind, background = ev.get("type"), ev.get("source") == "background"
            if kind == "user":
                asked = ev
                continue
            if kind == "artifact" and not background:
                made = True
                continue
            failed = kind == "notice" and ev.get("level") == "error"
            stopped = kind == "notice" and ev.get("text") == STOPPED_NOTICE
            if not (failed or stopped or (kind == "assistant" and ev.get("final"))):
                continue
            at = _time(ev.get("ts"))
            text = spelled_out(ev)
            state = "failed" if failed else "stopped" if stopped else "done"
            common = {
                "id": f"done:{ev['id']}",
                "event": str(ev["id"]),
                "at": ev.get("ts") or "",
                "state": state,
            }
            recent = at is not None and at >= since
            if background:
                if recent and not ev.get("quiet") and text.strip() != NO_SUMMARY:
                    out.append(self._finished(str(ev.get("about") or ""), text, t.id, common))
                continue
            began = _time((asked or {}).get("ts"))
            long = began is not None and at is not None and (at - began).total_seconds() >= LONG_S
            if asked is not None and recent and (made or long):
                title = _line(asked.get("text")) or t.title
                out.append(self._row("chat", title, t.id, **common, detail=_said(text)))
            asked, made = None, False
        return out

    def _finished(
        self, about: str, text: str, thread: str, common: dict[str, Any]
    ) -> dict[str, Any]:
        said = _said(text)
        if about.startswith((GOAL, CHECK_IN)):
            goal = self._goal_of(about)
            if not said and text.strip() != NO_SUMMARY:
                common = {**common, "state": "failed"}  # it ended without saying why
            return self._row("step", said or goal["goal"], thread, **common, **goal)
        for prefix, kind in ((ROUTINE, "routine"), (REMINDER, "reminder")):
            if about.startswith(prefix):
                name = self._name(about[len(prefix) :])
                return self._row(kind, name, thread, **common, detail=said)
        about = about.removeprefix(WEBHOOK)
        return self._row("event", about or said, thread, **common, detail=said if about else "")

    def _name(self, label: str) -> str:
        """Labels up to 1.0.12 were the start of the instructions."""
        if not label.endswith("…"):
            return label
        name = name_of(label)
        live = [r for s in ("active", "paused") for r in self.svc.app.reminders.list(s)]
        return next((r.name for r in live if name_of(r.text) == name), name)

    def _goal_of(self, about: str) -> dict[str, str]:
        """The goal a run's label names; nothing for any other label."""
        for prefix in (GOAL, CHECK_IN):
            if about.startswith(prefix):
                title = about[len(prefix) :]
                match = next((g for g in self.svc.app.goals.list() if g.title == title), None)
                return {"goal_id": match.id if match else "", "goal": title}
        return {}

    # ------------------------------------------------------------------ has it changed
    def stamp(self) -> str:
        return digest(self.view())


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


__all__ = ["SECTIONS", "Tasks", "digest"]

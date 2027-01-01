"""The account's goals, routines and interests, changed from any of its devices.

This runtime keeps them and carries them out. The other devices read them as the ``plan``
document (:mod:`nanomuse.hub.docs_sync`) and change them here, through the relay: one request
is one ``op``, and the answer is the plan as it stands afterwards. A device that moves its own
goals over may ask twice for the same one, so creating what already exists returns it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from nanomuse.goals import Goal
from nanomuse.permissions import MODES
from nanomuse.reminders import Reminder

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

MAX_STEPS = 20
GOAL_FIELDS = {
    "title": 200,
    "description": 4000,
    "category": 40,
    "due": 20,
    "check_in": 40,
    "done_when": 300,
    "waiting_for": 300,
    "recheck": 20,
}


def _text(body: dict[str, Any], key: str, limit: int) -> str | None:
    """The field as text; None when the request does not name it."""
    value = body.get(key)
    return None if value is None else str(value).strip()[:limit]


class SharedPlan:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc

    # ------------------------------------------------------------------ read
    def view(self) -> dict[str, Any]:
        """The plan as every device lists it. ``writable``: this address takes changes."""
        app = self.svc.app
        return {
            "writable": self.svc.roles.on,
            # how often Puck asks: cautious, balanced or independent (nanomuse/permissions.py)
            "safety_level": MODES[self.svc.settings.sentinel.mode].value,
            # a question about a mail shows how its text begins (nanomuse/server/ask_note.py)
            "notify_mail_text": self.svc.mail_text_notified,
            # voice messages: what is chosen on the models page, and how long recordings stay
            "voice": self.svc.voice.view(),
            "goals": [
                {
                    "id": g.id,
                    "title": g.title,
                    "about": g.description[:2000],
                    "status": g.status,
                    "category": g.category,
                    "progress": g.progress,
                    "next": g.next_step.title if g.next_step else "",
                    "due": g.due,
                    "check_in": g.check_in,
                    "done_when": g.done_when,
                    "waiting_for": g.waiting_for,
                    "recheck": g.recheck,
                    "note": _last_note(g.notes),
                    "steps": [
                        {"index": s.idx, "title": s.title[:200], "status": s.status}
                        for s in g.steps[:MAX_STEPS]
                    ],
                }
                for g in app.goals.list()
                if g.status in ("active", "paused")
            ],
            "routines": [
                {
                    "id": r.id,
                    "title": r.name,
                    "text": r.text[:2000],
                    "kind": r.kind,
                    "status": r.status,
                    "repeat": r.repeat,
                    "next_at": r.next_at,
                }
                for status in ("active", "paused")
                for r in app.reminders.list(status)
            ],
            "interests": [
                {
                    "id": i["id"],
                    "topic": i["topic"],
                    "level": i["level"],
                    "chosen": i["chosen"],
                    "why": i["signals"][0]["note"] if i["signals"] else "",
                }
                for i in self.svc.interests_view()[:60]
            ],
            # what waits for the person, and a stamp that moves when a room does (rooms.py)
            "rooms": self.svc.rooms.badge(),
        }

    # ------------------------------------------------------------------ change
    def apply(self, body: dict[str, Any]) -> dict[str, Any]:
        """Carry out one ``op``; ValueError says what is wrong with it, KeyError what is gone."""
        op = str(body.get("op") or "")
        actions = {
            "goal_new": self._goal_new,
            "goal_change": self._goal_change,
            "goal_delete": self._goal_delete,
            "goal_run": self._goal_run,
            "routine_new": self._routine_new,
            "routine_change": self._routine_change,
            "routine_delete": self._routine_delete,
            "routine_run": self._routine_run,
            "interest_new": self._interest_new,
            "locks": self.svc.chat_locks.told,
            "interest_level": self._interest_level,
            "interest_delete": self._interest_delete,
            **self.svc.rooms.ops(),
        }
        if op not in actions:
            raise ValueError(f"op must be one of {', '.join(actions)}")
        changed = actions[op](body)
        kinds = {"goal": "goals", "routine": "reminders", "interest": "memory"}
        if kind := kinds.get(op.split("_")[0]):
            self.svc.bus.publish({"kind": kind})
        return {"id": changed, "plan": self.view()}

    def _goal(self, body: dict[str, Any]) -> Goal:
        goal = self.svc.app.goals.get(str(body.get("id") or ""))
        if goal is None:
            raise KeyError("no such goal")
        return goal

    def _goal_new(self, body: dict[str, Any]) -> str:
        known = {goal.id for goal in self.svc.app.goals.list()}
        goal_id = self.new_goal(body)
        if goal_id not in known:
            self.svc.vouch(self._goal_words(goal_id))
        return goal_id

    def _goal_words(self, goal_id: str) -> str:
        goal = self.svc.app.goals.get(goal_id)
        return goal.render() if goal is not None else ""

    def new_goal(self, body: dict[str, Any]) -> str:
        store = self.svc.app.goals
        fields = {k: _text(body, k, n) or "" for k, n in GOAL_FIELDS.items()}
        for goal in store.list():
            if (
                goal.status in ("active", "paused")
                and goal.title.casefold() == fields["title"].casefold()
            ):
                return goal.id
        rows = body.get("steps")
        steps: list[tuple[str, bool]] = []
        for row in rows if isinstance(rows, list) else []:
            done = isinstance(row, dict) and row.get("done") is True
            title = str(row.get("title") if isinstance(row, dict) else row or "").strip()[:300]
            if title:
                steps.append((title, done))
        # a goal without a step is never picked up by the background passes
        steps = steps[:MAX_STEPS] or [(fields["title"], False)]
        goal = store.create(steps=[title for title, _ in steps], **fields)
        if not all(done for _, done in steps):
            for index, (_, done) in enumerate(steps, start=1):
                if done:
                    store.update_step(goal.id, index, "done")
        if note := _text(body, "note", 2000):
            store.append_note(goal.id, note)
        if body.get("paused") is True:
            store.set_status(goal.id, "paused")
        return goal.id

    def _goal_change(self, body: dict[str, Any]) -> str:
        store = self.svc.app.goals
        goal = self._goal(body)
        before = goal.render()
        status = _text(body, "status", 20)
        if status and status not in ("active", "paused", "done"):
            raise ValueError("status must be active, paused or done")
        fields = {k: v for k, n in GOAL_FIELDS.items() if (v := _text(body, k, n)) is not None}
        if fields:
            store.update(goal.id, **fields)
        if body.get("step_index") is not None:
            try:
                index = int(body["step_index"])
            except (TypeError, ValueError):
                raise ValueError("step_index must be a number") from None
            store.update_step(goal.id, index, _text(body, "step_status", 20))
        if step := _text(body, "step_new", 300):
            store.add_step(goal.id, step)
        if note := _text(body, "note", 2000):
            store.append_note(goal.id, note)
        if status:
            store.set_status(goal.id, status)
        self.svc.vouch(self._goal_words(goal.id), before)
        return goal.id

    def _goal_delete(self, body: dict[str, Any]) -> str:
        goal_id = str(body.get("id") or "")
        self.svc.app.goals.delete(goal_id)  # gone already is what was asked for
        return goal_id

    def _goal_run(self, body: dict[str, Any]) -> str:
        return self.svc.advance_goal(self._goal(body).id).id

    def _interest_new(self, body: dict[str, Any]) -> str:
        return str(self.svc.add_interest(_text(body, "topic", 200) or "")["id"])

    def _interest_level(self, body: dict[str, Any]) -> str:
        """``level`` 1 to 5, or 0 to leave it to the evidence."""
        try:
            level = int(body.get("level") or 0)
        except (TypeError, ValueError):
            raise ValueError("level must be a number") from None
        view = self.svc.set_interest(str(body.get("id") or ""), level or None)
        if view is None:
            raise KeyError("no such interest")
        return str(view["id"])

    def _interest_delete(self, body: dict[str, Any]) -> str:
        interest_id = str(body.get("id") or "")
        if any(i["id"] == interest_id for i in self.svc.interests_view()):
            self.svc.forget_memory(interest_id)
        return interest_id

    def _routine(self, body: dict[str, Any]) -> Reminder:
        item = self.svc.app.reminders.get(str(body.get("id") or ""))
        if item is None or item.status not in ("active", "paused"):
            raise KeyError("no such routine")
        return item

    def _routine_new(self, body: dict[str, Any]) -> str:
        text = _text(body, "text", 2000) or ""
        repeat = (_text(body, "repeat", 40) or "").lower()
        kind = "remind" if body.get("kind") == "remind" else "task"
        store = self.svc.app.reminders
        for item in store.list("active") + store.list("paused"):
            if repeat and (item.text, item.repeat, item.kind) == (text, repeat, kind):
                return item.id
        item = self.svc.create_reminder(
            text,
            at=_text(body, "at", 40) or "",
            repeat=repeat,
            kind=kind,
            title=_text(body, "title", 80) or "",
        )
        self.svc.vouch(text, thread=item.thread)
        if body.get("paused") is True:
            store.set_paused(item.id, True)
        return item.id

    def _routine_change(self, body: dict[str, Any]) -> str:
        item = self._routine(body)
        store = self.svc.app.reminders
        text, at, repeat = (
            _text(body, "text", 2000),
            _text(body, "at", 40),
            _text(body, "repeat", 40),
        )
        title = _text(body, "title", 80)
        if any(v is not None for v in (text, at, repeat, title)):
            store.update(item.id, text=text, at=at, repeat=repeat, title=title)
            self.svc.vouch(text, item.text, item.thread)
        if isinstance(body.get("paused"), bool):
            store.set_paused(item.id, body["paused"])
        return item.id

    def _routine_delete(self, body: dict[str, Any]) -> str:
        item_id = str(body.get("id") or "")
        self.svc.cancel_reminder(item_id)
        return item_id

    def _routine_run(self, body: dict[str, Any]) -> str:
        return self.svc.fire_reminder(self._routine(body).id).id


def _last_note(notes: str) -> str:
    """The newest note without its time stamp."""
    rows = [line for line in (notes or "").splitlines() if line.strip()]
    line = rows[-1] if rows else ""
    if line.startswith("[") and "] " in line:
        line = line.split("] ", 1)[1]
    return line[:300]


__all__ = ["SharedPlan"]

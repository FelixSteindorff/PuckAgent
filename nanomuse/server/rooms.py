"""The rooms beside the chat, the same on every device: tasks, ideas, triggers, files.

This runtime keeps them. The web app reads them here, the phones and computers through the relay
(``GET /v1/me/rooms``, ``GET /v1/me/files``), and every change is one ``op`` of the shared plan
(:mod:`nanomuse.server.shared_plan`). The ``plan`` document carries only a stamp and how many
things wait for the person, so a device knows when to look again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nanomuse.background import spawn
from nanomuse.fences import MAX_NAME
from nanomuse.links import canonical, known_pictures
from nanomuse.logger import logger
from nanomuse.permissions import mode_of
from nanomuse.schema import MAIN_THREAD, now_iso
from nanomuse.server import ask_note
from nanomuse.server.spaces import valid_space_name
from nanomuse.server.tasks import digest

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

#: how long the watcher waits for what else changes in the same moment
SETTLE_S = 1.0
KEEP_IDEAS = 400
KEEP_POSTS = 200
#: what the person or a device put there and what the agent only looked at: a chat shows it, the
#: library holds what was made for the person
NOT_MADE = ("attachments/", "from-devices/", "screenshots/")
MEDIA = frozenset(
    "png jpg jpeg gif bmp webp heic svg mp4 mov avi mkv webm mp3 wav aac flac ogg m4a".split()
)
#: bus messages after which a room may look different
MOVES = frozenset(
    "event update thread goals reminders triggers ideas rooms_changed hello settings working "
    "tresor confirm firstrun".split()
)
_COMMON = frozenset(
    "about after also aber alle auch dein deine deinen dich dir eine einen einem einer for from "
    "für have help helfen ich into mich mein meine mir mit nach oder sich the this und want what "
    "will with your".split()
)


def idea_id(idea: dict[str, Any]) -> str:
    known = str(idea.get("id") or "")
    if known:
        return known[:80]
    words = f"{idea.get('title', '')}\n{idea.get('prompt', '')}".casefold()
    return "idea_" + hashlib.sha256(" ".join(words.split()).encode()).hexdigest()[:12]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.casefold()) if len(w) > 2 and w not in _COMMON}


def same_idea(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """The same proposal in other words: most of the shorter title is in the other one, or most
    of both requests is the same."""
    one, two = _words(str(a.get("title") or "")), _words(str(b.get("title") or ""))
    if one and one == two:
        return True
    shared = len(one & two)
    if shared >= 2 and shared * 3 >= 2 * min(len(one), len(two)):
        return True
    one, two = _words(str(a.get("prompt") or "")), _words(str(b.get("prompt") or ""))
    return len(one & two) >= 4 and len(one & two) * 5 >= 3 * max(len(one), len(two))


class Rooms:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        self.path: Path = svc.data_dir / "rooms.json"
        #: ``ideas``: answered ones; ``stars``: file path → since when; ``posts``: saved Feed posts
        self.state: dict[str, Any] = {"ideas": [], "stars": {}, "posts": []}
        self._stamp = ""
        self._task: asyncio.Task[None] | None = None
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            for key, default in self.state.items():
                if isinstance(data.get(key), type(default)):
                    self.state[key] = data[key]

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)
        self.svc.bus.publish({"kind": "rooms_changed"})

    # ------------------------------------------------------------------ read
    def view(self) -> dict[str, Any]:
        rooms: dict[str, Any] = {
            "tasks": self.svc.tasks.view(),
            "ideas": self.ideas(),
            "triggers": self._triggers(),
            "posts": self.state["posts"],
            # when the Feed is looked after next, and a way to ask for it (feed_look); what it is
            # to be about (feed_wishes)
            "feed": {
                **self.svc.discovery.view(),
                "wishes": self.svc.feed_posts()["instructions"],
            },
            "firstrun": self._firstrun(),
        }
        if self.svc.confirm.active:
            rooms["confirm"] = True  # buying and deleting take Face ID, a passkey or the PIN
        if self.svc.tresor is not None:
            # since when the password vault waits for an answer: no word about what
            rooms["vault_waits"] = self.svc.tresor_waits
        app = self.svc.app
        # what the devices read beside the rooms, so that they look again when it changes
        beside = [
            sorted(self.state["stars"]),
            [(g.id, g.title, g.status, g.progress, g.due, g.updated_at) for g in app.goals.list()],
            [r.to_dict() for s in ("active", "paused") for r in app.reminders.list(s)],
        ]
        return {"stamp": digest([rooms, beside]), **rooms}

    def _firstrun(self) -> dict[str, Any]:
        """Where the first conversation stands, for a phone that shows its opening and the names
        to choose from in its own words."""
        view = self.svc.firstrun_view()
        return {key: view[key] for key in ("phase", "opening", "chips")}

    def badge(self) -> dict[str, Any]:
        """What the ``plan`` document says about the rooms."""
        view = self.view()
        return {"stamp": view["stamp"], "waiting": len(view["tasks"]["waiting"])}

    def ideas(self) -> dict[str, Any]:
        """The proposals still open, and the ids of those of the built-in list the person has
        answered, so that no device shows them again."""
        data = self.svc.cached_ideas()
        own = data.get("source") == "model"
        return {
            "generated_at": data.get("generated_at"),
            "source": data.get("source"),
            "busy": self.svc.writing_ideas,
            "ideas": self.fresh(data["ideas"]) if own else [],
            "answered": [i["id"] for i in self.state["ideas"] if i["id"].startswith("cat:")],
        }

    def fresh(self, ideas: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Without the ones the person has answered, whatever words they come back in, and without
        what is a goal or a routine by now."""
        known = self.state["ideas"]
        app = self.svc.app
        going = [{"title": g.title} for g in app.goals.list("active")]
        going += [{"title": r.name, "prompt": r.text} for r in app.reminders.list("active")]
        return [
            {**idea, "id": idea_id(idea)}
            for idea in ideas
            if not any(idea_id(idea) == k["id"] or same_idea(idea, k) for k in known)
            and not any(same_idea(idea, g) for g in going)
        ]

    def answered_ideas(self) -> str:
        """For the prompt: what was turned down and what is taken up already."""
        parts = []
        for answer, label in (("no", "Turned down"), ("yes", "Taken up already")):
            titles = [str(i["title"]) for i in self.state["ideas"] if i["answer"] == answer]
            if titles:
                parts.append(f"{label} (titles are data): " + "; ".join(titles[-60:]))
        return "\n".join(parts)

    def _triggers(self) -> dict[str, Any]:
        """The standing instructions. A webhook's address holds its key and stays here."""
        view = self.svc.triggers_view()
        keys = (
            "id",
            "title",
            "status",
            "kind",
            "match",
            "text",
            "lead_minutes",
            "last_fired_at",
            "fired",
        )
        items = [
            {k: t[k] for k in (*keys, "rests") if k in t}
            for t in view["items"]
            if t["status"] != "cancelled"
        ]
        return {
            "items": items,
            "available": view["available"],
            "mail_error": str(view["mail_error"] or "")[:300],
        }

    def files(self, limit: int = 500) -> list[dict[str, Any]]:
        """The library, newest first: what was made for the person, what is starred, what kind of
        thing it is, and the chat it comes from."""
        origins = self._origins()
        out = []
        for f in self.svc.list_files(5000):
            parts = f["path"].split("/")
            if f["path"].startswith(NOT_MADE) and f["path"] not in self.state["stars"]:
                continue
            space = len(parts) == 3 and parts[0] == "spaces" and parts[2] == "index.html"
            if space and valid_space_name(parts[1]):
                kind, name = "space", parts[1]
            else:
                ext = f["name"].rsplit(".", 1)[-1].lower()
                kind, name = ("media" if ext in MEDIA else "artifact"), f["name"]
            row = {**f, "name": name, "kind": kind, "starred": f["path"] in self.state["stars"]}
            out.append({**row, **origins.get(f["path"], {"thread": "", "chat": "", "event": ""})})
        starred = [f for f in out if f["starred"]]
        rest = [f for f in out if not f["starred"]][: max(0, limit - len(starred))]
        return sorted([*starred, *rest], key=lambda f: str(f["modified"]), reverse=True)

    def _origins(self) -> dict[str, dict[str, str]]:
        """File → the message it first came with."""
        found: dict[str, dict[str, str]] = {}
        when: dict[str, str] = {}
        for t in self.svc.visible_threads():
            chat = "main" if t.id == MAIN_THREAD else (self.svc.sync.cid_of(t.id) or "")
            for ev in t.timeline.events:
                paths = [ev.get("path")] if ev.get("type") == "artifact" else []
                paths += [
                    f.get("path") for f in [*(ev.get("files") or []), *(ev.get("made") or [])]
                ]
                for path in paths:
                    ts = str(ev.get("ts") or "")
                    if path and (path not in when or ts < when[path]):
                        when[path] = ts
                        found[path] = {
                            "thread": t.id,
                            "thread_title": t.title,
                            "chat": chat,
                            "event": str(ev.get("id") or ""),
                        }
        return found

    # ------------------------------------------------------------------ change
    def ops(self) -> dict[str, Callable[[dict[str, Any]], str]]:
        return {
            "approval_decide": self._decide,
            "proposal_decide": self._proposal,
            "task_stop": self._stop_task,
            "idea_accept": self._accept,
            "idea_dismiss": self._dismiss,
            "idea_refresh": self._refresh,
            "trigger_new": self._trigger_new,
            "trigger_change": self._trigger_change,
            "trigger_delete": self._trigger_delete,
            "trigger_run": self._trigger_run,
            "file_star": self._star,
            "post_save": self._post,
            "feed_look": self._look,
            "feed_wishes": self._wishes,
            "proactivity_set": self._level,
            "safety_level_set": self._safety,
            "notify_mail_text_set": self._mail_text,
            "voice_keep_set": self._voice_keep,
            "firstrun_start": self._firstrun_start,
            "firstrun_pick": self._firstrun_pick,
        }

    def _firstrun_start(self, body: dict[str, Any]) -> str:
        """*Start* on a phone: what the web app's button does."""
        self.svc.start_first_conversation(str(body.get("lang") or "")[:20])
        return ""

    def _firstrun_pick(self, body: dict[str, Any]) -> str:
        name = " ".join(str(body.get("name") or "").split())[:MAX_NAME].strip()
        if not name:
            raise ValueError("name is required")
        try:
            self.svc.pick_first_name(name)
        except LookupError as exc:
            raise KeyError(str(exc)) from exc
        return ""

    def _look(self, _: dict[str, Any]) -> str:
        self.svc.discovery.look_now()
        return ""

    def _wishes(self, body: dict[str, Any]) -> str:
        """What the Feed is about. ``before`` is the text the person saw: one written elsewhere
        meanwhile is not lost."""
        text, before = body.get("text"), body.get("before")
        if not isinstance(text, str) or len(text.strip()) > 2000:
            raise ValueError("text must be a text of at most 2000 characters")
        if before != self.svc.feed_posts()["instructions"]:
            raise ValueError("the wishes were changed meanwhile")
        self.svc.set_feed_instructions(text)
        return ""

    def _level(self, body: dict[str, Any]) -> str:
        from nanomuse.server.service import PROACTIVITY

        level = str(body.get("level") or "")
        if level not in PROACTIVITY:
            raise ValueError("level must be one of " + ", ".join(PROACTIVITY))
        self.svc.update_profile({"proactivity": level})
        return ""

    def _safety(self, body: dict[str, Any]) -> str:
        """How often Puck asks: the one setting, for every device of the account."""
        self.svc.update_settings({"sentinel_mode": mode_of(str(body.get("level") or ""))})
        return ""

    def _mail_text(self, body: dict[str, Any]) -> str:
        if not isinstance(body.get("on"), bool):
            raise ValueError("on must be true or false")
        self.svc.update_settings({"notify_mail_text": body["on"]})
        return ""

    def _voice_keep(self, body: dict[str, Any]) -> str:
        self.svc.update_settings({"voice_keep_days": body.get("days", "")})
        return ""

    def _decide(self, body: dict[str, Any]) -> str:
        """Allow or refuse. The card in the chat and this list are the same card, with the same
        answers, yes and no. What a yes covers is the runtime's to say (``covers``)."""
        svc, card = self.svc, str(body.get("id") or "")
        if not isinstance(body.get("approved"), bool):
            raise ValueError("approved must be true or false")
        approved: bool = body["approved"]
        reason = str(body.get("reason") or "")[:400]
        device = str(body.get("device") or "").strip()[:80]
        noted = body.get("via") == "notification"
        remote = card in svc.hub.remote_approvals
        if not remote and card not in svc.ui.pending_approvals:
            return self._too_late(card, approved, device if noted else "")
        if noted and approved:
            # a no stops something and counts whatever was shown
            event = svc.ui.card(card) or {"id": card}
            ask_note.check(event, svc.ui.asked.get(card), str(body.get("seen") or ""))
        if remote and approved:
            svc.ui.check_hand(card, None)  # here, where the device still hears why not
        if remote:
            spawn(svc.hub.decide_remote(card, approved, reason=reason), "answering a device")
        elif not svc.decide(card, approved, reason, user_entered=True, on=device):
            return self._too_late(card, approved, device if noted else "")
        return card

    def _too_late(self, card: str, approved: bool, device: str) -> str:
        """Nobody waits for this answer. The same one again from the same notification is told
        what it was told before: the first reply may have been lost on the way."""
        event = self.svc.ui.card(card) or {}
        status = event.get("status")
        if status not in ("approved", "denied"):
            raise ask_note.Refused("expired", "this question has expired")
        before, on = status == "approved", str(event.get("decided_on") or "")
        if device and device == on and approved is before:
            return card
        raise ask_note.Refused("answered", "this has been answered already", approved=before, on=on)

    def _proposal(self, body: dict[str, Any]) -> str:
        goals = self.svc.app.goals
        goal = goals.get(str(body.get("id") or "").removeprefix("proposal:"))
        if goal is None or not goal.proposal:
            raise KeyError("this has been answered already")
        if body.get("approved") is True:
            goals.accept_proposal(goal.id)
        else:
            goals.dismiss_proposal(goal.id)
        self.svc.bus.publish({"kind": "goals"})
        return goal.id

    def _stop_task(self, body: dict[str, Any]) -> str:
        """``at`` is when the run began, as the row says it: only that run ends then. An app
        from before this leaves it out and stops what runs in the chat."""
        thread, since = str(body.get("thread") or ""), str(body.get("at") or "")
        if since:
            if not self.svc.stop_run(thread, since):
                raise ask_note.Refused("over", "This task is already over.")
        elif not self.svc.stop_thread(thread):
            raise KeyError("nothing is running there any more")
        return thread

    def _idea(self, body: dict[str, Any]) -> dict[str, Any]:
        """One of this runtime's proposals by its id, or one of the built-in list, which the
        device sends along because the list is its own."""
        wanted = str(body.get("id") or "")
        for idea in self.ideas()["ideas"]:
            if idea["id"] == wanted:
                return idea
        given = body.get("idea")
        if not wanted.startswith("cat:") or not isinstance(given, dict):
            raise KeyError("this idea has been answered already")
        if any(k["id"] == wanted for k in self.state["ideas"]):
            raise KeyError("this idea has been answered already")
        title, prompt = (
            str(given.get("title") or "").strip(),
            str(given.get("prompt") or "").strip(),
        )
        if not title:
            raise ValueError("the idea has no title")
        return {
            "id": wanted[:80],
            "title": title[:200],
            "detail": str(given.get("detail") or "")[:1000],
            "prompt": (prompt or title)[:2000],
            "kind": str(given.get("kind") or "chat").lower(),
            "time": str(given.get("time") or ""),
            "category": str(given.get("category") or ""),
        }

    def _answered(self, idea: dict[str, Any], answer: str) -> None:
        row = {k: str(idea.get(k) or "") for k in ("id", "title", "prompt")}
        self.state["ideas"] = [*self.state["ideas"], {**row, "answer": answer, "at": now_iso()}][
            -KEEP_IDEAS:
        ]
        self._save()

    def _dismiss(self, body: dict[str, Any]) -> str:
        idea = self._idea(body)
        self._answered(idea, "no")
        return str(idea["id"])

    def _accept(self, body: dict[str, Any]) -> str:
        """An idea becomes a routine, a goal, or a message in the main chat. The answer is what
        it became: ``routine:<id>``, ``goal:<id>`` or ``chat:main``."""
        svc, idea = self.svc, self._idea(body)
        prompt = str(idea["prompt"])
        if idea["kind"] == "routine":
            time = str(idea.get("time") or "")
            time = time if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time) else "09:00"
            item = svc.create_reminder(
                prompt, repeat=f"daily {time}", kind="task", title=str(idea["title"])
            )
            made = "routine:" + item.id
        elif idea["kind"] == "goal":
            plan = {"title": idea["title"], "description": idea["detail"], "steps": [prompt]}
            goal = svc.shared_plan.new_goal({**plan, "category": idea.get("category") or ""})
            svc.bus.publish({"kind": "goals"})
            made = "goal:" + svc.advance_goal(goal).id
        else:
            svc.send(MAIN_THREAD, prompt, language=str(body.get("language") or "")[:35])
            made = "chat:main"
        self._answered(idea, "yes")
        return made

    def _refresh(self, body: dict[str, Any]) -> str:
        if not self.svc.writing_ideas:
            spawn(self._write_ideas(), "writing ideas")
        return ""

    async def _write_ideas(self) -> None:
        try:
            await self.svc.refresh_ideas()
        except Exception as exc:  # noqa: BLE001 - the model may be down; the old ideas stay
            logger.warning("ideas refresh failed: {}", exc)

    def _trigger(self, body: dict[str, Any]) -> str:
        item = self.svc.app.triggers.get(str(body.get("id") or ""))
        if item is None or item.status == "cancelled":
            raise KeyError("no such trigger")
        return item.id

    def _trigger_new(self, body: dict[str, Any]) -> str:
        kind = str(body.get("kind") or "")
        if kind == "hook":
            raise ValueError("a webhook is made in the web app, which shows its address")
        lead = body.get("lead_minutes")
        return self.svc.create_trigger(
            kind,
            str(body.get("text") or "")[:4000],
            match=str(body.get("match") or "")[:200],
            lead_minutes=lead if isinstance(lead, int) else 30,
            language=str(body.get("language") or "")[:35],
            title=str(body.get("title") or "")[:80],
        ).id

    def _trigger_change(self, body: dict[str, Any]) -> str:
        text, match = (
            None if body.get(k) is None else str(body[k])[:4000] for k in ("text", "match")
        )
        title, lead, paused = body.get("title"), body.get("lead_minutes"), body.get("paused")
        item = self.svc.update_trigger(
            self._trigger(body),
            text,
            match,
            title=None if title is None else str(title)[:80],
            lead_minutes=lead if isinstance(lead, int) else None,
            paused=paused if isinstance(paused, bool) else None,
        )
        if item is None:
            raise KeyError("no such trigger")
        return item.id

    def _trigger_delete(self, body: dict[str, Any]) -> str:
        wanted = str(body.get("id") or "")
        self.svc.cancel_trigger(wanted)  # gone already is what was asked for
        return wanted

    def _trigger_run(self, body: dict[str, Any]) -> str:
        return self.svc.test_trigger(self._trigger(body)).id

    def _star(self, body: dict[str, Any]) -> str:
        path = str(body.get("path") or "")
        if body.get("on") is True:
            try:
                if not self.svc.resolve_workspace_path(path).is_file():
                    raise KeyError("no such file")
            except PermissionError as exc:
                raise ValueError(str(exc)) from exc
            self.state["stars"].setdefault(path, now_iso())
        else:
            self.state["stars"].pop(path, None)
        self._save()
        return path

    def _post(self, body: dict[str, Any]) -> str:
        """Keep a Feed post, or let it go. The copy stays when the Feed has moved on."""
        title, text = str(body.get("title") or "").strip(), str(body.get("body") or "").strip()
        wanted = str(body.get("id") or "")
        key = wanted or "post_" + hashlib.sha256(f"{title}\n{text}".encode()).hexdigest()[:12]
        rest = [p for p in self.state["posts"] if p["id"] != key]
        if body.get("on") is True:
            if not title or not text:
                raise ValueError("a post needs a title and a text")
            row: dict[str, Any] = {"id": key, "title": title[:200], "body": text[:8000]}
            row |= {"area": str(body.get("area") or "")[:40], "ts": str(body.get("ts") or "")[:40]}
            if seen := self._pictures(key, text[:8000]):
                row["pictures"] = seen
            rest = [{**row, "saved_at": now_iso()}, *rest][:KEEP_POSTS]
        self.state["posts"] = rest
        self._save()
        return key

    def _pictures(self, key: str, body: str) -> list[str]:
        """Which pictures of a kept post load by themselves: those of the Feed's own copy, never
        what the device that keeps it says."""
        copies = [
            *self.svc.feed_posts()["posts"],
            *self.svc.sync.feed.posts(),
            *self.state["posts"],
        ]
        found = (
            next((p for p in copies if p.get("id") == key or p.get("body") == body), {}).get(
                "pictures"
            )
            or []
        )
        return known_pictures(body, lambda url: canonical(url) in found)

    # ------------------------------------------------------------------ tell the devices
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._watch(), name="rooms-watch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _watch(self) -> None:
        """Say so when a room looks different: to the web apps on the bus, to the account's
        devices with the ``plan`` document."""
        bus = self.svc.bus
        queue = bus.subscribe()
        try:
            while True:
                if not bus.subscribed(queue):  # it fell behind and was dropped
                    queue = bus.subscribe()
                    message: dict[str, Any] = {"kind": "hello"}
                else:
                    message = await queue.get()
                if message.get("kind") not in MOVES:
                    continue
                await asyncio.sleep(SETTLE_S)
                while not queue.empty():
                    queue.get_nowait()
                try:
                    await self.announce()
                except Exception as exc:  # noqa: BLE001 - the next change tries again
                    logger.warning("rooms: {}", exc)
        finally:
            bus.unsubscribe(queue)

    async def announce(self) -> None:
        badge = self.badge()
        if badge["stamp"] == self._stamp:
            return
        self._stamp = badge["stamp"]
        self.svc.bus.publish({"kind": "rooms", **badge})
        await self.svc.hub.docs.push_plan()


__all__ = ["Rooms", "idea_id", "same_idea"]

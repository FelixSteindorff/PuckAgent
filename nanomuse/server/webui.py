"""A :class:`nanomuse.ui.UI` implementation that speaks *events* instead of printing.

One ``WebUI`` serves every thread. The thread an agent callback belongs to is
carried in a :mod:`contextvars` variable set by the worker task, so several
threads (main chat + side chats) can run at the same time and still land their
bubbles, tool chips and approval cards in the right place.
"""

from __future__ import annotations

import asyncio
import contextvars
import os
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nanomuse.confirm import Confirm, ConfirmNeeded, Ticket
from nanomuse.links import known_pictures
from nanomuse.llm import session as llm_session
from nanomuse.logger import logger
from nanomuse.prompts import split_quiet
from nanomuse.schema import ToolCall, ToolResult
from nanomuse.sentinel.grants import wire_grant_target
from nanomuse.server import ask_note
from nanomuse.server.events import MAIN_THREAD, EventBus, Timeline, new_id, now_iso
from nanomuse.titles import document_title
from nanomuse.tools.browser import BrowserFrame
from nanomuse.ui import ApprovalDecision, ApprovalRequest
from nanomuse.workspace import is_private

current_thread: contextvars.ContextVar[str] = contextvars.ContextVar(
    "nanomuse_thread", default=MAIN_THREAD
)

# browser frames kept per thread (in memory; a restart clears them)
_FRAMES_KEPT = 12

#: events that wait for the person and get a notification
CARDS = ("approval", "question", "hold")
_TOOL_LABELS = {
    "web_search": "Searching the web",
    "web_fetch": "Reading a web page",
    "weather": "Looking up the weather",
    "files": "Working with files",
    "shell": "Running a command",
    "python_execute": "Running Python",
    "read_emails": "Reading email",
    "send_email": "Sending email",
    "browser": "Browsing",
    "browser_captcha": "Looking at a captcha",
    "goals": "Updating goals",
    "feed_post": "Writing to the Feed",
    "remember": "Saving a memory",
    "recall": "Recalling memories",
    "chats": "Looking through the chats",
    "forget": "Forgetting a memory",
    "ask_user": "Waiting for you",
    "saved_login": "Waiting for you",
    "terminate": "Wrapping up",
}

# Tools that cannot create files; no point scanning the workspace around them.
_READ_ONLY_TOOLS = {
    "web_search",
    "web_fetch",
    "weather",
    "recall",
    "chats",
    "remember",
    "forget",
    "goals",
    "feed_post",
    "ask_user",
    "terminate",
    "read_emails",
    "send_email",
    "saved_login",
    # looks at this computer's screen land in screenshots/; they are not the agent's work
    "computer_screen",
    "computer_act",
    "computer_task",
}
# the browser's persistent profile lives in the workspace too (cookies, caches) — never an artifact
_SKIP_DIRS = {"node_modules", "__pycache__", ".venv", "venv", ".git", "browser-profile"}
_SCAN_CAP = 3000


class WebUI:
    """Turns agent callbacks into timeline events + live WebSocket messages."""

    def __init__(
        self,
        bus: EventBus,
        get_timeline: Callable[[str], Timeline],
        approval_timeout: float = 3600.0,
        show_thinking: bool = False,
        workspace: Path | None = None,
        exclude: tuple[Path, ...] = (),
    ):
        self.bus = bus
        self.get_timeline = get_timeline
        self.approval_timeout = approval_timeout
        # the conversations with a run under way
        self.running: set[str] = set()
        self.show_thinking = show_thinking
        self.workspace = workspace
        # directories inside the workspace that are nanoMuse's own (the data dir, when
        # someone points both at the same place) — never artifacts. A data dir that
        # *contains* the workspace (~/.nanomuse and ~/.nanomuse/workspace) is not inside
        # it and must not blank the whole scan.
        ws = workspace.resolve() if workspace is not None else None
        self.exclude = tuple(
            p.resolve() for p in exclude if ws is None or ws in p.resolve().parents
        )
        # workspace snapshot taken before a tool ran, per thread; files that are new or
        # changed afterwards become artifact cards — whatever tool wrote them
        self._ws_before: dict[str, dict[str, float] | None] = {}
        # artifact events already shown in the current run: path -> event id
        self._artifacts: dict[str, dict[str, str]] = {}
        self.pending_approvals: dict[str, asyncio.Future[ApprovalDecision]] = {}
        #: the questions behind those cards, whole: what a yes given elsewhere is checked against
        self.asked: dict[str, ApprovalRequest] = {}
        self.pending_questions: dict[str, asyncio.Future[str]] = {}  # thread -> future
        self.question_events: dict[str, str] = {}  # thread -> id of that question's card
        self.status: dict[str, dict[str, Any]] = {}
        # streaming state per thread
        self._stream_ids: dict[str, str] = {}
        self._stream_buf: dict[str, str] = {}
        self._tool_events: dict[str, str] = {}  # tool call id -> event id
        self.last_assistant_text: dict[str, str] = {}
        self.last_assistant_event: dict[str, str] = {}  # thread -> id of that bubble
        self._step_text: dict[str, str] = {}  # text of the response currently being handled
        # threads whose final reply is already on screen (text + terminate in one response)
        self.reply_shown: set[str] = set()
        # threads currently running background work (goal passes…) → the label of that work.
        # Events emitted meanwhile are tagged so the Feed can show what happened while you
        # were away.
        self.background: dict[str, str] = {}
        # threads that used a tool which is there only when asked: what is said there from then
        # on is marked, and nothing takes it up by itself (nanomuse.server.events.learnable)
        self.kept: set[str] = set()
        # threads the person is on the phone in: what Puck answers there is said, not only shown
        self.on_call: set[str] = set()
        self._asked: dict[str, str] = {}  # thread -> id of the message its run answers
        # threads on *Use nanoMuse Cloud this time* → the model id; the turn's reply and a
        # failure of it carry it as `model_used`
        self.model_once: dict[str, str] = {}
        # threads whose last reply came from a model that stepped in → its name and the other's
        self.stood_in: dict[str, tuple[str, str]] = {}
        # called with every persisted event; the service decides what deserves a push
        self.on_event: Callable[[dict[str, Any]], None] | None = None
        # called with a card that waited and does no longer: answered, expired or stopped
        self.on_settled: Callable[[dict[str, Any]], None] | None = None
        #: Face ID, a passkey or the PIN for what cannot be undone (nanomuse/confirm.py)
        self.confirm: Confirm | None = None
        self._told: set[str] = set()  # cards whose chat was told that a plain yes is not enough
        #: whether a conversation was given that address by the person or by a public source
        self.knows: Callable[[str, str], bool] = lambda thread, url: False
        #: whether the person reads German, for the words a card brings along
        self.german: Callable[[], bool] = lambda: False
        # the browser as the user sees it: recent frames per thread (id -> jpeg) and the
        # card of the current run, which is updated in place frame after frame
        self.browser_frames: dict[str, OrderedDict[str, bytes]] = {}
        self._browser_card: dict[str, str] = {}
        # pictures that show what a person typed; gone when they hand the page back
        self._private_frames: dict[str, set[str]] = {}
        # the hands on this computer: the card of the current task, updated step by step
        self._hands_card: dict[str, str] = {}

    # ------------------------------------------------------------------ run lifecycle
    def begin_run(self, thread: str, background: str | None = None, model_used: str = "") -> None:
        """Called by the service before each agent run in ``thread``. ``model_used`` names
        the model of a turn running on *Use Puck Server this time*."""
        self.running.add(thread)
        self.reply_shown.discard(thread)
        if model_used:
            self.model_once[thread] = model_used
        else:
            self.model_once.pop(thread, None)
        self.last_assistant_event.pop(thread, None)
        self.stood_in.pop(thread, None)
        self._step_text.pop(thread, None)
        self._artifacts[thread] = {}
        self._browser_card.pop(thread, None)
        self._asked[thread] = self._last_asked(thread)
        if background:
            self.background[thread] = background
        else:
            self.background.pop(thread, None)

    def end_run(self, thread: str) -> None:
        self.running.discard(thread)
        self._asked.pop(thread, None)
        self.background.pop(thread, None)
        self.model_once.pop(thread, None)
        self._ws_before.pop(thread, None)
        card = self._browser_card.pop(thread, None)
        if card is not None:
            self.patch(thread, card, status="done", updated_ts=now_iso())
        # a bubble still streaming when the run ended without a message (the model call
        # failed after its first words, the person stopped it): closed here, so it does
        # not sit open in the page or take the next run's words
        sid = self._stream_ids.pop(thread, None)
        self._stream_buf.pop(thread, None)
        if sid is not None:
            self.bus.publish({"kind": "stream_end", "thread": thread, "id": sid, "discard": True})

    # ------------------------------------------------------------------ browser view
    def on_browser_frame(self, frame: BrowserFrame) -> None:
        """A new picture of the browser: keep it, and show/update the browser card."""
        thread = frame.thread or self.thread()
        frames = self.browser_frames.setdefault(thread, OrderedDict())
        fid = new_id("f")
        frames[fid] = frame.jpeg
        if frame.private:
            self._private_frames.setdefault(thread, set()).add(fid)
        while len(frames) > _FRAMES_KEPT:
            frames.popitem(last=False)
        fields = {
            "url": frame.url,
            "title": frame.title,
            "action": frame.action,
            "frame": fid,
            "by_user": frame.by_user,
            "backend": frame.backend,
            "width": frame.width,
            "height": frame.height,
            "status": "live",
            "updated_ts": now_iso(),
        }
        card = self._browser_card.get(thread)
        if card is None and frame.by_user:
            # the user is driving between runs: refresh the last browser card if there is one
            for ev in reversed(self.get_timeline(thread).events):
                if ev.get("type") == "browser":
                    card = ev["id"]
                    break
        if card is not None:
            existing = self.get_timeline(thread).get(card)
            fields["frames"] = int((existing or {}).get("frames", 0)) + 1
            fields["status"] = "live" if thread in self._browser_card else "done"
            self.patch(thread, card, **fields)
            return
        ev = self.emit({"type": "browser", "thread": thread, "frames": 1, **fields})
        self._browser_card[thread] = ev["id"]

    def on_hands(self, body: dict[str, Any]) -> None:
        """A step of the hands on this computer (see ``ComputerLink.on_event``): one *Hands*
        card per task, updated in place, plus a live message for the stage overlay."""
        event = str(body.get("event") or "")
        thread = self.thread()
        self.bus.publish({"kind": "hands", "thread": thread, **body})
        if event == "begin":
            ev = self.emit(
                {
                    "type": "hands",
                    "thread": thread,
                    "text": str(body.get("text") or ""),
                    "status": "live",
                    "steps": 0,
                    "updated_ts": now_iso(),
                }
            )
            self._hands_card[thread] = ev["id"]
            return
        card = self._hands_card.get(thread)
        if event == "act":
            fields: dict[str, Any] = {
                "last": {
                    k: body.get(k)
                    for k in (
                        "action",
                        "label",
                        "x",
                        "y",
                        "x2",
                        "y2",
                        "fx",
                        "fy",
                        "fx2",
                        "fy2",
                        "mode",
                        "text",
                        "keys",
                    )
                    if body.get(k) is not None
                },
                "app": body.get("app") or "",
                "title": body.get("title") or "",
                "updated_ts": now_iso(),
            }
            if card is None:
                # a single computer_act outside a task: its own small card
                ev = self.emit(
                    {
                        "type": "hands",
                        "thread": thread,
                        "text": "",
                        "status": "done",
                        "steps": 1,
                        **fields,
                    }
                )
                return
            existing = self.get_timeline(thread).get(card) or {}
            self.patch(thread, card, steps=int(existing.get("steps", 0)) + 1, **fields)
        elif event in ("end", "stop", "notice"):
            if card is None:
                return
            status = "stopped" if event == "stop" else "done"
            fields = {"status": status, "updated_ts": now_iso()}
            if event == "notice" and body.get("text"):
                fields["notice"] = str(body["text"])
            self.patch(thread, card, **fields)
            if event != "notice":
                self._hands_card.pop(thread, None)

    def browser_frame(self, thread: str, fid: str) -> bytes | None:
        frames = self.browser_frames.get(thread)
        return frames.get(fid) if frames is not None else None

    # ------------------------------------------------------------------ holds (C1)
    def on_hold(self, event: dict[str, Any]) -> None:
        """A hold went on or off (:mod:`nanomuse.agent.holds`): one *hold* card per hold in
        the chat, updated in place when it goes off, and the live frame for every client."""
        thread = str(event.get("thread") or self.thread())
        if event.get("tool") == "browser" and event.get("status") == "off":
            frames = self.browser_frames.setdefault(thread, OrderedDict())
            for fid in self._private_frames.pop(thread, ()):
                frames.pop(fid, None)
        timeline = self.get_timeline(thread)
        if timeline.get(str(event.get("id"))) is None:
            self.emit({**event, "thread": thread})
            return
        fields = {k: v for k, v in event.items() if k not in ("id", "type", "thread")}
        self.patch(thread, str(event["id"]), **fields)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def thread() -> str:
        return current_thread.get()

    def _scan_workspace(self) -> dict[str, float] | None:
        """Relative path → mtime for every visible file, or None when the workspace is
        too big to diff cheaply (then only the files tool announces artifacts)."""
        ws = self.workspace
        if ws is None or not ws.is_dir():
            return None
        out: dict[str, float] = {}
        for root, dirs, files in os.walk(ws):
            here = Path(root)
            if any(here == x or x in here.parents for x in self.exclude):
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in _SKIP_DIRS]
            for name in files:
                if name.startswith("."):
                    continue
                p = Path(root) / name
                try:
                    out[p.relative_to(ws).as_posix()] = p.stat().st_mtime
                except OSError:
                    continue
                if len(out) > _SCAN_CAP:
                    return None
        return out

    def artifacts(self, thread: str) -> list[str]:
        """The files the current run made or changed, oldest first."""
        return list(self._artifacts.get(thread, {}))

    def _announce_artifact(self, thread: str, rel: str, action: str) -> None:
        seen = self._artifacts.setdefault(thread, {})
        if rel in seen:
            # The same file touched again in this run: refresh the card, don't stack another.
            # The action stays what it was — a page written in parts (write, then append)
            # is still a new page, not an update of something the user had before.
            self.patch(thread, seen[rel], updated_ts=now_iso(), title=self._title(rel))
            return
        ev = self.emit(
            {
                "type": "artifact",
                "path": rel,
                "name": rel.rsplit("/", 1)[-1],
                "title": self._title(rel),
                "action": action,
                "thread": thread,
            }
        )
        seen[rel] = ev["id"]

    def _title(self, rel: str) -> str:
        """What the document calls itself. A link that leads out of the workspace has no title."""
        if self.workspace is None:
            return ""
        root = self.workspace.resolve()
        target = (root / rel).resolve()
        if root not in target.parents or is_private(target, self.exclude):
            return ""
        return document_title(root, target)

    def _last_asked(self, thread: str) -> str:
        events = reversed(self.get_timeline(thread).events)
        return next((str(e["id"]) for e in events if e.get("type") == "user"), "")

    def stays_here(self, thread: str = "") -> None:
        """A tool that is there only when asked is used in ``thread``: mark the question that
        led to it and everything after it. A background run's own words are no part of it."""
        thread = thread or self.thread()
        if thread in self.kept:
            return
        self.kept.add(thread)  # until a pause ends it (MuseService._end_what_stays)
        timeline = self.get_timeline(thread)
        first = self._asked.get(thread) or self._last_asked(thread)
        ids = [e["id"] for e in timeline.events]
        for event in timeline.events[ids.index(first) if first in ids else 0 :]:
            if event.get("source") != "background":
                event["stays_here"] = True
        timeline.save()

    def emit(self, event: dict[str, Any], persist: bool = True) -> dict[str, Any]:
        thread = event.get("thread") or self.thread()
        event["thread"] = thread
        if (
            thread in self.background
            and "source" not in event
            # what the user typed while a background pass runs in the thread, and the look
            # card that answers it, are theirs — not the pass's, and not Feed items
            and event.get("type") not in ("user", "avatar")
        ):
            event["source"] = "background"
            event["about"] = self.background[thread]
        if thread in self.kept and event.get("source") != "background":
            event["stays_here"] = True
        if (
            thread in self.on_call
            and event.get("type") == "assistant"
            and not event.get("source")
            and thread not in self.background
        ):
            event.setdefault("via", "call")
        if event.get("type") == "assistant" and (
            seen := self.pictures(thread, event.get("text", ""))
        ):
            event["pictures"] = seen
        if persist:
            event = self.get_timeline(thread).add(event)
        else:
            event.setdefault("id", new_id())
            event.setdefault("ts", now_iso())
        self.bus.publish({"kind": "event", "event": event})
        if persist and self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as exc:  # noqa: BLE001
                logger.warning("event hook failed: {}", exc)
        return event

    def pictures(self, thread: str, text: str) -> list[str]:
        """The addresses of a reply the apps may load a picture from without being asked."""
        return known_pictures(text, lambda url: self.knows(thread, url))

    def patch(self, thread: str, event_id: str, **fields: Any) -> None:
        if "text" in fields:
            before = self.get_timeline(thread).get(event_id)
            if before is not None and before.get("type") == "assistant":
                seen = self.pictures(thread, fields["text"])
                if seen or "pictures" in before:
                    fields["pictures"] = seen
        ev = self.get_timeline(thread).update(event_id, **fields)
        if ev is not None:
            self.bus.publish({"kind": "update", "event": ev})
            if self.on_settled is not None and "status" in fields and ev.get("type") in CARDS:
                if fields["status"] not in ("pending", "on"):
                    self.on_settled(ev)

    def card(self, event_id: str) -> dict[str, Any] | None:
        """The card with that id, in whichever chat it stands, answered or not."""
        for _, timeline in self._all_timelines():
            if (ev := timeline.get(event_id)) is not None:
                return ev
        return None

    def cut_stream(self, thread: str) -> str:
        """The reply being written in ``thread`` is broken off; the id its bubble has."""
        sid = self._stream_ids.pop(thread, None)
        self._stream_buf.pop(thread, None)
        if sid is not None:
            self.bus.publish({"kind": "stream_end", "thread": thread, "id": sid})
        return sid or new_id("a")

    def set_status(self, state: str, detail: str = "", thread: str | None = None) -> None:
        thread = thread or self.thread()
        self.status[thread] = {"thread": thread, "state": state, "detail": detail, "ts": now_iso()}
        self.bus.publish({"kind": "status", "status": self.status[thread]})

    def overall_status(self) -> dict[str, Any]:
        """What the avatar shows: the busiest thread wins, main chat breaks ties."""
        working = [s for s in self.status.values() if s["state"] != "idle"]
        if not working:
            return {"state": "idle", "detail": "", "thread": MAIN_THREAD}
        working.sort(key=lambda s: (s["thread"] != MAIN_THREAD, s["ts"]))
        return working[0]

    # ------------------------------------------------------------------ UI protocol
    def on_text_delta(self, text: str) -> None:
        if not text:
            return
        thread = self.thread()
        sid = self._stream_ids.get(thread)
        if sid is None:
            sid = new_id("a")
            self._stream_ids[thread] = sid
            self._stream_buf[thread] = ""
            self.bus.publish({"kind": "stream_start", "thread": thread, "id": sid, "ts": now_iso()})
        self._stream_buf[thread] = self._stream_buf.get(thread, "") + text
        self.bus.publish({"kind": "delta", "thread": thread, "id": sid, "text": text})

    def on_reasoning_delta(self, text: str) -> None:
        # live thinking, streamed to the bubble but never persisted on its own:
        # the final assistant event carries the full reasoning for the "Show thinking" fold
        if not text or not self.show_thinking:
            return
        thread = self.thread()
        sid = self._stream_ids.get(thread)
        if sid is None:
            sid = new_id("a")
            self._stream_ids[thread] = sid
            self._stream_buf[thread] = ""
            self.bus.publish({"kind": "stream_start", "thread": thread, "id": sid, "ts": now_iso()})
        self.bus.publish({"kind": "reasoning_delta", "thread": thread, "id": sid, "text": text})

    def on_assistant_message(self, content: str | None, reasoning: str | None) -> None:
        thread = self.thread()
        sid = self._stream_ids.pop(thread, None)
        self._stream_buf.pop(thread, None)
        if (stood := llm_session.stepped_in()) is not None:
            self.stood_in[thread] = stood
        else:
            self.stood_in.pop(thread, None)
        # _step_text describes this response only; a terminate-only response after a
        # text reply must not look like "already said its piece".
        self._step_text.pop(thread, None)
        text = (content or "").strip()
        quiet = False
        if thread in self.background:
            quiet, text = split_quiet(text)
            text = text.strip()
        if sid is not None:
            end: dict[str, Any] = {"kind": "stream_end", "thread": thread, "id": sid}
            if not text:
                # what streamed was not the reply after all — a prompt-mode tool call the
                # parser took out, or a quiet background pass — so the bubble goes now
                end["discard"] = True
            self.bus.publish(end)
        if not text and not (self.show_thinking and reasoning):
            return
        event: dict[str, Any] = {"id": sid or new_id("a"), "type": "assistant", "text": text}
        if quiet:
            event["quiet"] = True
        if self.show_thinking and reasoning:
            event["reasoning"] = reasoning.strip()
        if thread in self.model_once:
            event["model_used"] = self.model_once[thread]
        # the turn in the account's record this reply came from, so a thumb on the bubble
        # can name it (``turn_source`` "own" when the turn ran on the person's own key)
        turn_id, turn_source = llm_session.last_turn()
        if turn_id:
            event["turn"] = turn_id
            if turn_source == "own":
                event["turn_source"] = "own"
        self.last_assistant_text[thread] = text
        self._step_text[thread] = text
        self.last_assistant_event[thread] = self.emit(event)["id"]

    def on_tool_call(self, call: ToolCall, summary: str) -> None:
        thread = self.thread()
        if call.name in ("terminate", "ask_user"):
            # The final summary becomes the assistant bubble and questions get their own
            # card — a chip for either would only duplicate them.
            if call.name == "terminate" and self._step_text.get(thread):
                # The model already said its piece in the same response; the summary it
                # hands to terminate would be the same thing twice.
                self.reply_shown.add(thread)
            self.set_status("working", _TOOL_LABELS.get(call.name, "Working…"), thread)
            return
        self._step_text.pop(thread, None)
        args = call.arguments if isinstance(call.arguments, dict) else {}
        # the model's own words for the step ("打开携程网站") head the pill and the status
        # line; the technical summary stays underneath for the trace
        step = call.step
        if call.name == "saved_login":
            # which website and why is between the person's device and the guard; a chat's
            # steps pass through the relay
            signing_in = args.get("action") in ("fill", "code")
            summary, args, step = "", {}, "Signing in" if signing_in else ""
        ev = self.emit(
            {
                "type": "tool",
                "tool": call.name,
                "summary": summary,
                "title": step,
                "args": _preview_args(args),
                "status": "running",
            }
        )
        self._tool_events[call.id] = ev["id"]
        if call.name not in _READ_ONLY_TOOLS:
            self._ws_before[thread] = self._scan_workspace()
        label = _TOOL_LABELS.get(call.name, f"Using {call.name}")
        self.set_status("working", step or (f"{label}: {summary}" if summary else label), thread)

    def on_tool_result(self, call: ToolCall, result: ToolResult) -> None:
        thread = self.thread()
        eid = self._tool_events.pop(call.id, None)
        status = (
            "ok"
            if result.ok
            else ("blocked" if "Sentinel blocked" in (result.error or "") else "error")
        )
        preview = (result.output or result.error or "")[:600]
        if call.name == "saved_login":
            preview = ""  # it can name entries of the vault
        if eid:
            self.patch(thread, eid, status=status, output=preview)
        if result.ok and call.name not in _READ_ONLY_TOOLS:
            self._announce_new_files(thread, call)
        # Let the Goals / Memory tabs refresh when the agent changed them.
        if result.ok and call.name == "goals":
            self.bus.publish({"kind": "goals"})
        elif result.ok and call.name in ("remember", "forget"):
            self.bus.publish({"kind": "memory"})
        if call.name != "terminate":
            self.set_status("working", "", thread)

    def _announce_new_files(self, thread: str, call: ToolCall) -> None:
        """Every file a tool created or changed in the workspace becomes an artifact card:
        a page from python_execute, a PDF from a shell command, a note from files."""
        before = self._ws_before.pop(thread, None)
        after = self._scan_workspace() if before is not None else None
        if before is not None and after is not None:
            for rel, mtime in after.items():
                if before.get(rel) != mtime:
                    self._announce_artifact(thread, rel, "write" if rel not in before else "update")
            return
        # no cheap diff available: fall back to what the files tool tells us
        if call.name == "files":
            args = call.arguments if isinstance(call.arguments, dict) else {}
            path = str(args.get("path") or "")
            if args.get("action") in ("write", "append") and path:
                if self.workspace is not None and Path(path).is_absolute():
                    try:
                        path = Path(path).resolve().relative_to(self.workspace.resolve()).as_posix()
                    except ValueError:
                        return
                self._announce_artifact(thread, path, str(args["action"]))

    def on_sentinel(self, decision: str, summary: str, reasons: list[str]) -> None:
        if decision == "deny":
            self.emit(
                {
                    "type": "notice",
                    "level": "warn",
                    "text": f"Sentinel blocked: {summary}"
                    + (f": {'; '.join(reasons)}" if reasons else ""),
                }
            )

    def info(self, message: str) -> None:
        self.emit({"type": "notice", "level": "info", "text": message})

    def warn(self, message: str) -> None:
        self.emit({"type": "notice", "level": "warn", "text": message})

    async def ask_approval(self, request: ApprovalRequest) -> ApprovalDecision:
        thread = self.thread()
        # as in on_tool_start: this card reaches every device, over the relay too
        args = {} if request.tool == "saved_login" else request.args
        approval_id = new_id("ap")
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[ApprovalDecision] = loop.create_future()
        wait_s = request.wait_s or self.approval_timeout
        # registered before the card goes out, so whoever reacts to the event (push badge)
        # already counts it
        self.pending_approvals[approval_id] = fut
        self.asked[approval_id] = request
        ev = self.emit(
            {
                "id": approval_id,
                "type": "approval",
                "tool": request.tool,
                "summary": request.summary,
                "risk": request.risk.value,
                "reasons": request.reasons,
                "warnings": request.warnings,
                "egress_target": request.egress_target,
                "purpose": request.purpose,
                "target": request.target,
                "kind": request.kind.value,
                # what a yes covers: this step, or this kind of step for the task
                "covers": request.covers,
                **({"by_hand": True} if request.by_hand else {}),
                **({"amount": request.amount} if request.amount else {}),
                "timeout": int(wait_s),
                "grant_target": wire_grant_target(request.tool, request.target, args),
                "grant_options": ["once"],  # for a screen of an earlier version
                "args": _preview_args(args),
                # a mail or a message whole: the other values are cut, and a yes needs all of its words
                **_mail_of(request, self.german()),
                "status": "pending",
            }
        )
        self.set_status("waiting", f"Needs your approval: {request.summary}", thread)
        ended = "expired"
        by_hand = self.wants_hand(approval_id)
        if by_hand:
            self.say_hand("waiting", approval_id, thread)
        try:
            decision = await asyncio.wait_for(fut, timeout=wait_s)
            ended = (
                "confirmed" if decision.by_hand else "allowed" if decision.approved else "refused"
            )
        except TimeoutError:
            decision = ApprovalDecision(approved=False, reason="no answer (timed out)")
            self.patch(thread, ev["id"], status="expired")
        finally:
            self.pending_approvals.pop(approval_id, None)
            self.asked.pop(approval_id, None)
            self._told.discard(approval_id)
            if self.confirm is not None:
                self.confirm.forget(approval_id)
            if by_hand:
                self.say_hand(ended, approval_id, thread)
        # a question of a background run waits beside it, and may outlast it
        over = request.wait_s is not None and thread not in self.running
        self.set_status("idle" if over else "working", "", thread)
        return decision

    def say_hand(self, state: str, approval_id: str, thread: str) -> None:
        """How a question stands that waits for such a yes: for a call, and for a device that
        shows the dialog while another one answers."""
        self.bus.publish({"kind": "confirm", "state": state, "id": approval_id, "thread": thread})

    def wants_hand(self, approval_id: str) -> bool:
        """Whether a yes to this question takes Face ID, a passkey or the PIN."""
        if self.confirm is None or not self.confirm.active:
            return False
        request = self.asked.get(approval_id)
        if request is not None:
            return request.by_hand
        # a question of another device, answered here
        return bool((self.card(approval_id) or {}).get("by_hand"))

    def waiting_by_hand(self, thread: str | None = None) -> list[str]:
        """The questions that wait for such a yes, in one chat or in all of them. A call reads
        this to say aloud which step it is while the app shows how to confirm it."""
        chats = [t for t in self._all_timelines() if thread in (None, t[0])]
        return [i for i in self.asked if self.wants_hand(i) and any(tl.get(i) for _, tl in chats)]

    def check_hand(self, approval_id: str, ticket: Ticket | None) -> bool:
        """Before any yes counts: True when it was given by hand, False when it need not be, and
        :class:`ConfirmNeeded` when it should have been."""
        if not self.wants_hand(approval_id):
            return False
        assert self.confirm is not None
        if self.confirm.spend(approval_id, ticket):
            return True
        words = (
            "Kaufen und endgültiges Löschen gibst du mit Face ID, Passkey oder PIN frei. Öffne "
            "dafür Puck in der aktuellen App oder im Browser. Die Frage wartet weiter."
            if self.german()
            else "Buying and deleting for good take Face ID, a passkey or your PIN. Open Puck in "
            "the current app or in the browser for that. The question keeps waiting."
        )
        if self.confirm.damaged:
            words = self.confirm.damaged_words(self.german())
        card = self.card(approval_id)
        if card is not None and approval_id not in self._told:
            self._told.add(approval_id)
            self.emit(
                {
                    "type": "notice",
                    "level": "info",
                    "text": words,
                    "code": "confirm",
                    "thread": card.get("thread") or MAIN_THREAD,
                }
            )
        raise ConfirmNeeded(words)

    def resolve_approval(
        self,
        approval_id: str,
        approved: bool,
        reason: str = "",
        *,
        remember_reason: bool = False,
        on: str = "",
        ticket: Ticket | None = None,
    ) -> bool:
        """The one place where a question asked here is answered."""
        fut = self.pending_approvals.get(approval_id)
        if fut is None or fut.done():
            return False
        by_hand = approved and self.check_hand(approval_id, ticket)
        decision = ApprovalDecision(
            approved=approved,
            reason=reason,
            remember_reason=remember_reason and not approved,
            by_hand=by_hand,
        )
        for tl_thread, tl in self._all_timelines():
            if tl.get(approval_id) is not None:
                self.patch(
                    tl_thread,
                    approval_id,
                    status="approved" if approved else "denied",
                    decided_ts=now_iso(),
                    decided_on=on or None,
                    **({"confirmed": True} if by_hand else {}),
                    decline_reason=reason if decision.remember_reason and reason else None,
                )
                break
        fut.set_result(decision)
        return True

    async def ask_user(self, question: str) -> str:
        thread = self.thread()
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        self.pending_questions[thread] = fut
        ev = self.emit({"type": "question", "text": question, "status": "pending"})
        self.question_events[thread] = ev["id"]
        self.set_status("waiting", "Waiting for your answer", thread)
        try:
            answer = await asyncio.wait_for(fut, timeout=self.approval_timeout)
        except TimeoutError:
            answer = ""
        finally:
            self.pending_questions.pop(thread, None)
            self.question_events.pop(thread, None)
        if answer:
            self.patch(thread, ev["id"], status="answered", answer=answer)
        else:
            self.patch(thread, ev["id"], status="expired")
        self.set_status("working", "", thread)
        return answer

    def answer_question(self, thread: str, text: str) -> bool:
        fut = self.pending_questions.get(thread)
        if fut is None or fut.done():
            return False
        fut.set_result(text)
        return True

    def open_question(self, thread: str) -> dict[str, Any] | None:
        """The card of the question that waits in ``thread``."""
        if not self.has_pending_question(thread):
            return None
        return self.get_timeline(thread).get(self.question_events.get(thread, ""))

    def leave_question(self, thread: str) -> None:
        """The person wrote about something else: the run goes on without an answer and reads
        that instead of waiting."""
        self.answer_question(thread, "")

    def has_pending_question(self, thread: str) -> bool:
        fut = self.pending_questions.get(thread)
        return fut is not None and not fut.done()

    # ------------------------------------------------------------------ internals
    _timelines_provider: Callable[[], list[tuple[str, Timeline]]] | None = None

    def _all_timelines(self) -> list[tuple[str, Timeline]]:
        if self._timelines_provider is None:
            return []
        try:
            return self._timelines_provider()
        except Exception as exc:  # noqa: BLE001  pragma: no cover
            logger.warning("timeline provider failed: {}", exc)
            return []


def _mail_of(request: ApprovalRequest, german: bool) -> dict[str, Any]:
    whole = request.whole
    if whole is None or whole.what not in ask_note.LETTERS:
        return {}
    rest = {k: ask_note.cut(v, german) for k, v in whole.rest.items()}
    if whole.what == "message":
        said = whole.model_dump(include={"to", "via", "service", "text", "again", "adds"})
        return {"message": {**said, "rest": rest}}
    keys = {"to", "cc", "bcc", "sender", "account", "subject", "text", "answers", "before", "adds"}
    said = whole.model_dump(include=keys)
    said["attached"] = [ask_note.cut(one, german) for one in whole.attached]
    said["rest"] = rest
    return {"mail": said}


def _preview_args(args: dict[str, Any], limit: int = 400) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in args.items():
        s = v if isinstance(v, (int, float, bool)) or v is None else str(v)
        if isinstance(s, str) and len(s) > limit:
            s = s[:limit] + f"… [+{len(s) - limit} chars]"
        out[k] = s
    return out


__all__ = ["WebUI", "current_thread"]

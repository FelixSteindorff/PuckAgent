"""The agent loop: think (LLM) → act (tools through the Sentinel) → repeat."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections.abc import Callable, Iterator
from datetime import datetime
from itertools import chain
from pathlib import Path
from typing import Any

from nanomuse import prompts
from nanomuse.agent import notes, summary
from nanomuse.agent.ask import Ask
from nanomuse.agent.calling import Calling
from nanomuse.agent.context import (
    SHORT,
    fit_context,
    fits,
    newest,
    requests,
    shorten,
    trimmed,
    windows,
)
from nanomuse.agent.journal import Journal, read_steps
from nanomuse.agent.quote import MESSAGE, POST, Quote
from nanomuse.calendar import CalendarFeeds
from nanomuse.config import Settings
from nanomuse.contacts import ContactBook
from nanomuse.goals import GoalStore
from nanomuse.llm import budget as task_budget
from nanomuse.llm import session as llm_session
from nanomuse.llm import window
from nanomuse.llm.base import BaseLLM
from nanomuse.llm.vision import keep_newest_images
from nanomuse.logger import logger
from nanomuse.memory import Interests, MemoryItem, MemoryStore
from nanomuse.memory.interests import LEVELS
from nanomuse.permissions import MODES, Level
from nanomuse.persona_docs import PersonaDocStore
from nanomuse.runtime import device
from nanomuse.schema import (
    AgentState,
    Attachment,
    LLMResponse,
    Message,
    RiskLevel,
    Role,
    ToolCall,
    ToolResult,
    new_id,
)
from nanomuse.sentinel import AuditLog, Sentinel
from nanomuse.sentinel.gate import WAITING, current_task
from nanomuse.skills import SkillLibrary
from nanomuse.tools.base import BaseTool, CallAssessment, ToolCollection
from nanomuse.tools.terminate import AskUser, Terminate
from nanomuse.ui import UI

MAX_SANDBOX_WRITE_RETRIES = 2
SANDBOX_WRITE_RETRY_DELAYS = (0.2, 0.5)


def _format_retry_summary(retries: list[dict[str, Any]]) -> str:
    parts = []
    for entry in retries:
        outcome = "succeeded" if entry["ok"] else f"failed: {entry['last_error']}"
        parts.append(
            f"{entry['summary']} (retried {entry['retries']} time(s) after "
            f"'{entry['first_error']}'; {outcome})"
        )
    return "[Retry summary] " + "; ".join(parts)


#: for the model, in place of the result of a call the end of the process broke off
CUT_SHORT = (
    "(no result: the app was restarted before this call finished. It may have taken effect; "
    "look before doing it again)"
)
NOT_BEGUN = "(not run: the app was restarted before its turn came)"
#: calls that hold what the person got to read
LAST_WORDS = ("terminate", "ask_user")
#: in the meta of a message: the conversation holds private data (read when a chat is opened,
#: MuseService, by 1.2.0 as well)
PRIVATE = "connected_context"
#: in place of a question that went away with the process, for work that is begun again
LAPSED = (
    "(not done: this step waited for the person's yes when the app was restarted, and the question "
    "went away unanswered. Try the step again if it is still needed; they are asked anew)"
)


def _own_words(text: str, about: Quote | None) -> str:
    """What of a message the person wrote. An app that put a post into it sent words for them."""
    if about is None:
        return text
    return about.own_words(text) or "(asked about a post from the Feed)"


class Incoming:
    """A user message on its way to the agent: the text, what was attached to it, the
    language of the client's screens (a BCP-47 tag, "" when the client did not say), and,
    for *Use Puck Server this time*, the model client this one turn runs on (``llm``)
    and its id (``model``); None and "" for a turn on the configured model. ``run`` is what
    set the turn going, in the relay's word (``person``, ``schedule``, ``feed``, ``goal``,
    ``hub``; docs/cloud.md "Provenance"). ``mid`` is the message's id in the synced chat when
    another device wrote it (nanomuse/hub/chat_turns.py). ``task`` is the task it carries on,
    whose answers from the person still hold. ``spoken``: the words come from a recording, so
    they can be misheard (nanomuse/server/voice.py). ``call``: said on a call, which has its own
    way of speaking to the model. ``relayed``: Puck's words and not the person's, though the run is
    theirs. ``beside`` is the chat whose call this work goes on beside. ``once``: a model on the
    internet may answer this one, though one at home was asked (``ModelRoles.once``). ``about``:
    the message or the post it answers."""

    __slots__ = (
        "about",
        "beside",
        "call",
        "delivery",
        "files",
        "language",
        "llm",
        "mid",
        "model",
        "once",
        "picked",
        "question",
        "relayed",
        "run",
        "spoken",
        "task",
        "text",
    )

    def __init__(
        self,
        text: str,
        files: list[Attachment] | None = None,
        language: str = "",
        llm: BaseLLM | None = None,
        model: str = "",
        delivery: str = "",
        run: str = "person",
        mid: str = "",
        task: str = "",
        spoken: bool = False,
        call: Calling | None = None,
        relayed: bool = False,
        beside: str = "",
        about: Quote | None = None,
    ):
        self.text = text
        self.files = files or []
        self.language = language
        self.llm = llm
        self.model = model
        self.delivery = delivery
        self.run = run
        self.mid = mid
        self.task = task
        self.spoken = spoken
        self.call = call
        self.relayed = relayed
        self.beside = beside
        self.once = False
        self.about = about
        #: what it is to the question that was open, for the model (nanomuse/server/questions.py)
        self.question: list[str] = []
        #: a tapped answer: the words are the model's
        self.picked = False


class MuseAgent:
    def __init__(
        self,
        settings: Settings,
        llm: BaseLLM,
        tools: ToolCollection,
        sentinel: Sentinel,
        ui: UI,
        audit: AuditLog,
        memory: MemoryStore | None = None,
        goals: GoalStore | None = None,
        calendar: CalendarFeeds | None = None,
        contacts: ContactBook | None = None,
        skills: SkillLibrary | None = None,
        session_file: Path | None = None,
        conversation_id: str | None = None,
    ):
        self.settings = settings
        self.llm = llm
        self.tools = tools
        self.sentinel = sentinel
        self.ui = ui
        self.audit = audit
        self.memory = memory
        self.goals = goals
        self.calendar = calendar
        self.contacts = contacts
        self.skills = skills
        self.session_file = session_file
        # The conversation (thread) this agent is; approvals "for this conversation" are
        # bound to it and last as long as it does. Without one, each run stands alone.
        self.conversation_id = conversation_id
        # The id model calls carry for a vendor that wants one per conversation (OpenCode Go):
        # the thread's, else one of this agent's own for as long as it lives.
        self.session_id = conversation_id or llm_session.new_fallback()
        # the id the record keeps the latest model call under and where it was kept
        # (``cloud`` or ``own``; ""/"" before the first), for the notes about the turn
        self.last_call: tuple[str, str] = ("", "")
        self.messages: list[Message] = []
        self._journal = Journal()
        self.state = AgentState.IDLE
        self.turns = 0
        self.last_retry_summary = ""
        self.last_stop_reason = ""
        self.last_turn_calls: list[dict[str, Any]] = []
        # Optional queue of user messages that arrive *while* a run is in progress (the app
        # lets you interrupt or pile on requests). They are folded into the conversation
        # before the next model call instead of waiting for the current run to finish.
        self.inbox: asyncio.Queue[str | Incoming] | None = None
        self._told_no_vision = False
        self.last_budget: dict[str, Any] = {}
        self._task_start = 0
        # what set the run under way going (``person``, ``schedule``, …)
        self._run_kind = "person"
        # The language of the screens the person reads this conversation on, from the latest
        # message that said (a BCP-47 tag); the language rule names it ahead of the script
        # of one message. "" means no client has said, and the script decides.
        self.ui_language = ""
        # Words for this conversation alone, read when the system prompt is built (the first
        # conversation's phase, nanomuse/server/firstrun.py); None or "" adds nothing.
        self.prompt_addendum: Callable[[], str] | None = None
        #: what the model said it takes, in this run
        self._window = 0
        # messages folded into the run whose note is still to be written
        self._came_in: list[tuple[Message, str, Calling | None, Quote | None, list[str]]] = []
        #: called after each step where somebody sums up what gets out of view
        self.sums_up: Callable[[], None] | None = None
        #: what the model takes beside instructions and tools, 0 while it has named no limit
        self.room = 0
        # the call the run under way belongs to
        self.calling: Calling | None = None

    @property
    def task_start(self) -> int:
        """Where in ``messages`` the latest run begins."""
        return self._task_start

    def _drain_inbox(self) -> int:
        if self.inbox is None:
            return 0
        count = 0
        while (incoming := self.next_heard()) is not None:
            try:
                self.inbox.get_nowait()
            except asyncio.QueueEmpty:  # pragma: no cover
                break
            if incoming.language:
                self.ui_language = incoming.language
            text = incoming.text if incoming.picked else self._expand_skill(incoming.text)
            asked = self._asked(incoming.about)
            on_call = incoming.call is not None
            message = self.user_message(
                text, incoming.files, incoming.mid, incoming.spoken and not on_call
            )
            if self._run_kind != "person":
                message.meta["heard_beside"] = True
                if self.stays_from() is not None:
                    message.meta["stays_here"] = True  # typed there, though that run hears it
            self.messages.append(message)
            self._came_in.append((message, text, incoming.call, incoming.about, incoming.question))
            self.audit.record("user_message", content=text, interjected=True)
            if incoming.run == "person" and not incoming.relayed:
                said = _own_words(incoming.text, incoming.about)
                self.sentinel.heard(said, asked, spoken=incoming.spoken, picked=incoming.picked)
            self._look_at_post(incoming.about)
            count += 1
        return count

    def next_heard(self) -> Incoming | None:
        """The message the run under way takes in with its next step. None when there is none, or
        when it must run as a turn of its own."""
        if self.inbox is None or self.inbox.empty():
            return None
        item = self.inbox._queue[0]  # type: ignore[attr-defined]
        incoming = item if isinstance(item, Incoming) else Incoming(item)
        if incoming.run != "person" and self._run_kind == "person":
            # nobody typed it: it does not get what a person's own run may do
            return None
        if incoming.llm is not None or incoming.model or incoming.once or incoming.delivery:
            # A one-turn client belongs to the queued turn, not to the run that happens
            # to be in progress, and scheduled work (a reminder, a routine, a trigger)
            # is a background run with a purpose of its own that acknowledges its
            # source when it ends.
            return None
        return incoming

    def _asked(self, about: Quote | None) -> str:
        """The words of the agent's that a message answers: its last ones, unless the person says
        which others they mean. A yes to an older message is none to the newest question."""
        if about is None or about.mixed:
            return self._last_reply()
        return about.text if about.kind == MESSAGE and about.by == "puck" else ""

    def _look_at_post(self, about: Quote | None) -> None:
        if about is not None and about.kind == POST:
            self.sentinel.shown_post(f"{about.title}\n{about.text}", private=about.private)

    def _last_reply(self) -> str:
        """The agent's last words to the person."""
        for message in reversed(self.messages):
            if message.role == Role.TOOL and message.meta.get("reply"):
                return str(message.meta["reply"])
            if message.role == Role.TOOL and message.name == "terminate":
                return message.content or ""
            if message.role == Role.ASSISTANT and (message.content or "").strip():
                return message.content or ""
        return ""

    def _expand_skill(self, text: str) -> str:
        """A message that opens with a skill's slash command (``/weekly-review …``) gets
        the skill's instructions, whether it starts a turn or is folded into one already
        running."""
        if self.skills is not None and "skills" in self.tools:
            return self.skills.expand(text)
        return text

    def user_message(
        self,
        text: str,
        files: list[Attachment] | None = None,
        mid: str = "",
        spoken: bool = False,
    ) -> Message:
        """The user's message as the model gets it: the text, a line per attached file
        (path and what it is), and the pictures as images when the model takes them.
        ``mid`` is its id in the synced chat, so a question asked anew replaces itself."""
        if spoken:
            text = f"{text}\n\n{prompts.SPOKEN_NOTE}"
        meta = {"user_request": True, "request_id": new_id("message")}
        if mid:
            meta["mid"] = mid
        if not files:
            return Message(role=Role.USER, content=text, meta=meta)
        lines = [f"- {a.path} ({a.describe()})" for a in files]
        note = "[Attached files]\n" + "\n".join(lines)
        if any(a.kind != "image" for a in files):
            note += "\nRead them with `files` action=read."
        content = f"{text}\n\n{note}" if text.strip() else note
        workspace = Path(self.settings.agent.workspace).expanduser()
        images = [str(workspace / a.path) for a in files if a.kind == "image"]
        return Message(
            role=Role.USER,
            content=content,
            images=images or None,
            meta=meta,
        )

    # ------------------------------------------------------------------ prompt
    def sandbox_note(self) -> str:
        """How commands run, from the shell tool's sandbox (the tools own it)."""
        shell = self.tools.get("shell")
        box = getattr(shell, "sandbox", None)
        if box is not None and box.active:
            note = box.describe().replace("Commands run", "Commands (shell, python_execute) run")
            if box.blocks_network:
                note += (
                    " Commands that need the network say so by what they run (curl, pip, git, a "
                    "URL, a script that imports requests …); otherwise pass network=true."
                )
            return note
        return "Commands (shell, python_execute) run in the workspace with a scrubbed environment."

    def skills_section(self) -> str:
        """The index of skills — names and descriptions; the tool has the instructions."""
        lib = self.skills
        if lib is None or "skills" not in self.tools:
            return ""
        index = lib.index()
        if not index:
            return ""
        return prompts.SKILLS_SECTION.format(items=index)

    def phone_status(self) -> str | None:
        """The phone, when GUI operation is on: connected or not, and what is on it."""
        task = self.tools.get("phone_task")
        link = getattr(task, "link", None)
        if task is None or link is None:
            return None
        device = link.device
        if device is None:
            return (
                "- GUI operation is on, but no phone is connected right now: the `phone_*` tools "
                "will fail until the user opens the Puck app on the phone (or the MobileGym "
                "module). Say so if a step needs the phone."
            )
        apps = device.app_list()
        status = f"- The user's phone is connected: {device.name} ({device.platform})."
        return f"{status} Apps on it: {apps}." if apps else status

    def device_section(self) -> str:
        """The phone this runs on, when its capabilities are there as `device__*` tools."""
        from nanomuse.runtime import DEVICE_PREFIX

        names = sorted(
            t.name[len(DEVICE_PREFIX) :] for t in self.tools if t.name.startswith(DEVICE_PREFIX)
        )
        if not names:
            return ""
        return prompts.DEVICE_SECTION.format(tools=", ".join(names))

    def computer_status(self) -> str | None:
        """This computer's screen, when the hands are on: available or not, and what is in front."""
        task = self.tools.get("computer_task")
        link = getattr(task, "link", None)
        if task is None or link is None:
            return None
        status = link.status() if hasattr(link, "status") else {}
        if not status.get("available", True):
            reason = status.get("reason") or "no backend"
            return (
                "- The hands are turned on, but they cannot drive this computer right now "
                f"({reason}): the `computer_*` tools will fail. Say so if a step needs the screen."
            )
        last = link.last_screen
        status_line = (
            f"- The hands can drive this computer ({status.get('backend') or 'hands'} on "
            f"{link.device.platform}, screen {link.device.width}×{link.device.height})."
        )
        if last is not None and last.title:
            status_line += f" In front last time: {last.title}."
        return status_line

    def devices_status(self) -> str | None:
        """The user's other devices, when this computer is on the hub (the `devices` tool)."""
        tool = self.tools.get("devices")
        hub = getattr(tool, "hub", None)
        if tool is None or hub is None:
            return None
        others = hub.others()
        if not getattr(hub, "client", None) or not hub.client.connected.is_set():
            return (
                "- This computer is not connected to the Puck hub right now, so the other "
                "devices cannot be reached; say so if a step needs one."
            )
        if not others:
            return (
                f"- This computer is on the hub as “{hub.device_name}”; no other device of the "
                "user's has joined yet."
            )
        listed = ", ".join(
            f"{d.get('name')} ({d.get('kind') or 'device'}, "
            f"{'online' if d.get('online') else 'offline'})"
            for d in others
        )
        return f"- This computer is “{hub.device_name}”. Other devices: {listed}."

    def goals_status(self) -> str | None:
        active = self.goals.list("active")[:5] if self.goals is not None else []
        lines = []
        for g in active:
            nxt = g.next_step
            bits = [f"progress {g.progress}"]
            if g.category:
                bits.append(g.category)
            if g.due:
                bits.append(f"due {g.due}" + (", overdue" if g.overdue else ""))
            if nxt:
                bits.append(f"next: {nxt.idx}. {nxt.title}")
            if g.waiting_for:
                bits.append(f"waiting for {g.waiting_for}, look again {g.recheck}")
            if g.proposal:
                bits.append("a plan change is awaiting the user's answer")
            lines.append(f"- {g.id}: {g.title} ({', '.join(bits)})")
        return "\n".join(lines) or None

    def calendar_status(self) -> str | None:
        """Today and tomorrow, from the cache: the tool fetches when more is needed."""
        if self.calendar is None or not self.calendar.by_itself():
            return None
        today = datetime.now(self.calendar.tz).date()
        events = self.calendar.agenda(today, 2)
        if not events:
            return "(nothing on the calendar today or tomorrow)"
        return self.calendar.render(events, today)

    def contacts_note(self) -> str:
        """One line on the address book, when there is one (the tool does the looking up)."""
        book = self.contacts
        tool = self.tools.get("contacts")
        if book is None or not self._reached(tool) or not book.configured:
            return ""
        n = len(book)
        return (
            f"- Address book: {n} {'person' if n == 1 else 'people'}; look someone up with "
            "`contacts` before writing to them; never guess an address\n"
        )

    async def recall_for(self, user_input: str) -> list[MemoryItem]:
        """The memories that go along with this message, by meaning too when an embedding
        endpoint is set up (that is the awaited part)."""
        if self.memory is None or not self.settings.memory.enabled:
            return []
        try:
            return await self.memory.relevant_async(
                user_input, limit=self.settings.memory.max_inject
            )
        except Exception as exc:  # noqa: BLE001 — recall must never stop a turn
            logger.warning("recall failed ({}); using the keyword ranking", exc)
            return self.memory.relevant(user_input, limit=self.settings.memory.max_inject)

    # ------------------------------------------------------------------ notes with the messages
    async def _take_note(
        self,
        message: Message,
        text: str,
        call: Calling | None,
        about: Quote | None = None,
        question: list[str] | None = None,
    ) -> None:
        """What the model should know with this message and does not yet (agent/notes.py)."""
        head: dict[str, Any] = {
            "at": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M (%A, UTC%z)")
        }
        if self.settings.agent.language in ("", "auto"):
            head["language"] = prompts.detect_language(text)
        if call is not None:
            head["call"] = ["This was said on the call.", *call.news()]
        if about is not None or question:
            head[notes.REPLY] = [*(about.note() if about else []), *(question or [])]
        interests = None
        if self.memory is not None and self.settings.memory.enabled:
            interests = Interests(self.memory).levels()
        found = {
            "goals": self.goals_status(),
            "calendar": self.calendar_status(),
            "phone": self.phone_status(),
            "computer": self.computer_status(),
            "devices": self.devices_status(),
        }
        memories = [m.id for m in await self.recall_for(text)]
        history = self.view()
        at = next((i for i, m in enumerate(history) if m is message), len(history))
        message.meta[notes.KEY] = notes.news(
            notes.told(history[:at]),
            head,
            memories,
            interests,
            {name: status for name, status in found.items() if status},
        )

    def _with_notes(self, view: list[Message]) -> list[Message]:
        """Copies with the notes in them, for the model alone."""
        memory = self.memory if self.settings.memory.enabled else None

        def remembered(memory_id: str) -> str:
            item = memory.get(memory_id) if memory is not None else None
            return item.render() if item is not None else ""

        def cares_for(memory_id: str, level: Any) -> str:
            item = memory.get(memory_id) if memory is not None else None
            return f"{item.content}: {LEVELS.get(level, '')}" if item is not None else ""

        writer = notes.Writer(remembered, cares_for, self.settings.memory.max_inject)
        history = self.view()
        at = self._summed_up(history)
        before = str(history[at].meta[summary.KEY]) if at is not None else ""
        return writer.write(history, view, before)

    def _summed_up(self, history: list[Message]) -> int | None:
        """Up to which message of ``history`` a summary stands in for it, in this run: one that
        nobody typed does without what was written down since something stays in the chat."""
        start = None if self._run_kind == "person" else self.stays_from()
        if start is not None:
            hidden = {id(m) for m in self.messages[start + 1 :]}
            history = [m for m in history if id(m) not in hidden]
        return summary.last(history)

    def _from_summary(self, history: list[Message]) -> list[Message]:
        """What a summary does not stand in for, and what the turn it ends in was asked."""
        at = self._summed_up(history)
        if at is None:
            return history
        asked = [] if history[at].meta.get("turn_start") else requests(history[:at], 1)
        return asked + history[at:]

    def sum_up(self, seen: list[Message], text: str) -> bool:
        """``text`` stands from now on for what came before the last of ``seen``. False when one
        of them is gone: the conversation was cleared meanwhile, or what stayed in it is over."""
        if not {id(m) for m in seen} <= {id(m) for m in self.messages}:
            return False
        seen[-1].meta[summary.KEY] = text
        if self.state != AgentState.RUNNING:  # a run saves everything at its end
            self._save_session()
        return True

    def language_rule(self) -> str:
        """The `## Language` paragraph of the system prompt. A reply language set under
        Settings wins; else the language of the client's screens when a client has said
        (``ui_language``); else the message's own, which its note names."""
        fixed = self.settings.agent.language
        if fixed not in ("", "auto"):
            return prompts.LANGUAGE_FIXED.format(language=fixed)
        ui = prompts.language_name(self.ui_language)
        return prompts.LANGUAGE_UI.format(language=ui) if ui else prompts.LANGUAGE_AUTO

    def build_system_prompt(self) -> str:
        """What stays the same from message to message. What does not is in the notes, so that a
        provider can go on using what it has read of the conversation."""
        a = self.settings.agent
        sections = [self.device_section(), self.skills_section()]
        if self.memory is not None and self.settings.memory.enabled:
            sections.insert(0, prompts.MEMORY_SECTION)
        if self.goals is not None:
            sections.append(prompts.GOALS_SECTION)
        calendar = self.tools.get("calendar")
        if self.calendar is not None and self.calendar.configured and self._reached(calendar):
            sections.append(prompts.CALENDAR_SECTION)
        if self.phone_status() is not None:
            sections.append(prompts.PHONE_SECTION)
        if "in_background" in self.tools.tool_map:
            sections.append(prompts.CALL_SECTION)
        if self.computer_status() is not None:
            sections.append(prompts.COMPUTER_SECTION)
        elif device() is None and not self.settings.hands.enabled:
            # one line saying where the switch is, so a request for a desktop application gets
            # the way to it, not a shrug
            sections.append(prompts.COMPUTER_OFF_SECTION)
        if self.devices_status() is not None:
            sections.append(prompts.DEVICES_SECTION)
        profile = (
            prompts.USER_PROFILE_SECTION.format(profile=a.user_profile.strip())
            if a.user_profile.strip()
            else ""
        )
        extra = (
            f"\n## Additional instructions\n{a.instructions.strip()}\n"
            if a.instructions.strip()
            else ""
        )
        has_profile_doc = any(t.name == "profile_doc" for t in self.tools)
        docs_text = PersonaDocStore(self.settings.data_dir).render_prompt_sections(
            include_routing=has_profile_doc
        )
        if docs_text:
            extra += f"\n{docs_text}\n"
        addendum = (self.prompt_addendum() if self.prompt_addendum is not None else "").strip()
        if addendum:
            extra += f"\n## This conversation\n{addendum}\n"
        return prompts.SYSTEM_PROMPT.format(
            name=a.name,
            language_rule=self.language_rule(),
            workspace=str(a.workspace.resolve()),
            sentinel_mode=prompts.LEVEL_WORDS[
                MODES.get(self.settings.sentinel.mode, Level.CAUTIOUS).value
            ],
            sandbox=self.sandbox_note(),
            contacts=self.contacts_note(),
            user_profile=profile,
            notes=prompts.NOTES_SECTION,
            sections="".join(sections),
            extra=extra,
        )

    # ------------------------------------------------------------------ context window
    def stays_from(self) -> int | None:
        """Where the part of the conversation begins that stays in it: the turn that first used
        a tool which is there only when asked."""
        first = next((i for i, m in enumerate(self.messages) if m.meta.get("stays_here")), None)
        if first is None:
            return None
        if self.messages[first].role != Role.TOOL:
            return first  # marked for itself: written on another device or during another run
        while first > 0 and not self.messages[first].meta.get("turn_start"):
            first -= 1
        return first

    def _without_what_stays(self, start: int, end: int) -> list[Message]:
        """``messages[start:end]`` without the turns that stay between the person and this
        conversation. The background turns among them saw nothing of it, and neither did a
        question Puck asked by itself, so they stay in."""
        seen, visible = [], False
        for message in self.messages[start:end]:
            if message.meta.get("turn_start"):
                visible = message.meta.get("run", "person") != "person"
            if message.meta.get("stays_here"):
                visible = False
            if visible or message.meta.get("outreach_event"):
                seen.append(message)
        return seen

    def view(self) -> list[Message]:
        """The history this run may see: a run nobody typed sees nothing of what stays."""
        start = None if self._run_kind == "person" else self.stays_from()
        if start is None or start >= self._task_start:
            return self.messages
        seen = self.messages[:start] + self._without_what_stays(start, self._task_start)
        return seen + self.messages[self._task_start :]

    def end_what_stays(self) -> bool:
        """The part that stays here is over: take it out of the history for good, with a line in
        its place that says so. The chat keeps showing it to the person. False while the turn
        under way still belongs to it."""
        start = self.stays_from()
        if start is None:
            return True
        running = self.state == AgentState.RUNNING
        end = self._task_start if running else len(self.messages)
        if running and (
            self._run_kind == "person"
            or any(m.meta.get("stays_here") for m in self.messages[self._task_start :])
        ):
            return False
        before, after = self.messages[:start], self._without_what_stays(start, end)
        for message in after + self.messages[end:]:
            message.meta.pop(summary.KEY, None)  # something of it may be in there
        if not (before and before[-1].meta.get("stayed_here")):
            note = Message.user(prompts.STAYED_HERE)
            note.meta["stayed_here"] = True
            before.append(note)
        # in place: a run under way holds the same list
        self.messages[:end] = before + after
        if running:
            self._task_start = len(before) + len(after)
        self._save_session()
        return True

    def _trimmed_view(self) -> list[Message]:
        return trimmed(self.view(), self.settings.agent.max_context_messages)

    def context_messages(self) -> list[Message]:
        """The window the model sees: the newest ``max_context_messages`` (never starting
        inside a tool exchange), with pictures only on the newest ``max_context_images``
        image-bearing messages — a hands session would otherwise send every screenshot of
        the run on every step (C9). Copies where a picture was dropped; the history itself
        keeps them."""
        agent = self.settings.agent
        history = self._trimmed_view()
        if self.sums_up is None or self.calling is not None:
            window = newest(history, agent.max_context_messages)
        else:
            window = self._from_summary(history)
            # until it is summed up, or when that fails
            most = summary.limit(agent.max_context_messages) * 3 // 2
            cost = summary.costs(window)
            if sum(cost) > most:
                window = next(windows(window, cost, most), window[-1:])
        return keep_newest_images(window, agent.max_context_images)

    # ------------------------------------------------------------------ calls
    @staticmethod
    def _final_text(
        run: str,
        response: LLMResponse,
        call: ToolCall,
        tool: BaseTool | None,
        result: ToolResult,
        on_call: bool = False,
    ) -> str:
        """What a turn that ends with this call says. To a person it is the text beside
        ``terminate``, as in the chat, and the summary only when there is none. A run nobody
        waits for is told that the summary is its message, so there it comes first."""
        beside = (response.content or "").strip()
        if isinstance(tool, AskUser) and result.stop:
            if not result.system:
                return ""  # it may not ask yet
            asked = Ask.of(call.arguments.get("question"), call.arguments.get("options"))
            # on a call the words beside it were said already
            return asked.written("" if on_call else prompts.split_quiet(beside)[1])
        if not (isinstance(tool, Terminate) and result.ok and beside):
            return result.output
        given = call.arguments.get("summary")
        if run != "person" and isinstance(given, str) and given.strip():
            return result.output
        return response.content or ""

    def cut_reply(self, reply: Message, heard: str) -> None:
        """The person interrupted ``reply`` and heard only ``heard`` of it: that is what was said.
        What the turn did, its tool calls and their results, stays as it is."""
        at = next((i for i, m in enumerate(self.messages) if m is reply), None)
        if at is None:
            return
        # a final answer can stand in the call of `terminate` as well, and in its result
        ids = {c.id for c in reply.tool_calls or [] if c.name in LAST_WORDS}
        if reply.role == Role.TOOL and reply.name in LAST_WORDS:
            ids.add(reply.tool_call_id or "")
        else:
            reply.content = heard or None
        for message in self.messages:
            if message.role == Role.TOOL and message.tool_call_id in ids:
                message.content = heard or "(interrupted before it was heard)"
                message.meta.pop("reply", None)
            for call in message.tool_calls or []:
                if call.id in ids:
                    self._say_instead(call, heard)
        if reply.role == Role.ASSISTANT and not heard and not reply.tool_calls:
            del self.messages[at]
            if self.state == AgentState.RUNNING and at < self._task_start:
                self._task_start -= 1
        else:
            reply.meta["interrupted"] = True
        self._save_session()

    def forget_words(self, role: Role, text: str, mid: str, newer: int) -> None:
        """A message was deleted on another device: its words go from the history, and every
        summary that may hold them. ``newer``: how many messages with the same words came after
        it, for one that has no ``mid`` here. What the turn did stays known, as in
        :meth:`cut_reply`."""

        def has(m: Message) -> bool:
            said = (m.content or "").strip()
            if role == Role.USER:  # files and notes may stand below the words
                asked = m.role == Role.USER and bool(m.meta.get("user_request"))
                return asked and (said == text or said.startswith(f"{text}\n\n"))
            if any(c.name == "ask_user" for c in m.tool_calls or []):
                return False  # its words are at the result, with the question
            if m.name == "ask_user":
                return m.meta.get("reply") == text
            return said == text and (m.role == role or m.name == "terminate")

        found = [i for i, m in enumerate(self.messages) if m.meta.get("mid") == mid]
        if not found and text:
            same = [i for i, m in enumerate(self.messages) if has(m)]
            found = same[-1 - newer :][:1] if newer < len(same) else []
        for i in found:
            old = self.messages[i]
            meta = {k: v for k, v in old.meta.items() if k not in (summary.KEY, "reply")}
            # a new object: a summary that is being written of the old one is not taken
            self.messages[i] = old.model_copy(
                update={"content": prompts.DELETED, "images": None, "meta": meta}
            )
            for m in self.messages if old.tool_call_id else []:
                for call in m.tool_calls or []:
                    if call.id == old.tool_call_id:
                        self._say_instead(call, prompts.DELETED)
                        if old.name == "ask_user" and m.content:
                            m.content = prompts.DELETED  # it stood above the question
        # where it stood is not known: then it may be in any of them
        for message in self.messages[found[0] if found else 0 :]:
            message.meta.pop(summary.KEY, None)
        self._save_session()

    @staticmethod
    def _say_instead(call: ToolCall, words: str) -> None:
        """What was said with this call, ``terminate`` or ``ask_user``, was something else."""
        if call.name == "ask_user":
            said = {"question": words}
        else:
            said = {**call.arguments, "summary": words}
        call.function.arguments = json.dumps(said, ensure_ascii=False)

    def said(self, text: str, interrupted: bool = False) -> Message:
        """Something the person heard that no finished reply of the model holds."""
        message = Message.assistant(text)
        if interrupted:
            message.meta["interrupted"] = True
        self.messages.append(message)
        self._save_session()
        return message

    # ------------------------------------------------------------------ stuck detection
    def _is_stuck(self) -> bool:
        # This turn only: asking for the same thing again in a new message is not a loop.
        turn = self.messages[self._task_start :]
        assistants = [m for m in turn if m.role == Role.ASSISTANT][-3:]
        if len(assistants) < 3:
            return False

        def sig(m: Message) -> str:
            calls = [(tc.function.name, tc.function.arguments) for tc in (m.tool_calls or [])]
            return json.dumps([m.content, calls], ensure_ascii=False, sort_keys=True)

        return len({sig(m) for m in assistants}) == 1

    # ------------------------------------------------------------------ main loop
    async def run(
        self,
        user_input: str,
        purpose: str | None = None,
        files: list[Attachment] | None = None,
        language: str = "",
        run: str = "person",
        mid: str = "",
        task: str = "",
        spoken: bool = False,
        call: Calling | None = None,
        relayed: bool = False,
        about: Quote | None = None,
        question: list[str] | None = None,
        picked: bool = False,
    ) -> str:
        if self.state == AgentState.RUNNING:
            raise RuntimeError("agent is already running")
        self.last_retry_summary = ""
        self.last_stop_reason = ""
        self.last_turn_calls = []
        token = task_budget.begin(self.settings.agent.budget, inherit=False)
        budget = task_budget.current()
        assert budget is not None
        self._task_start = len(self.messages)
        deadline = asyncio.timeout(self.settings.agent.budget.max_seconds or None)
        try:
            async with deadline:
                return await self._run(
                    user_input,
                    purpose=purpose,
                    files=files,
                    language=language,
                    run=run,
                    mid=mid,
                    task=task,
                    spoken=spoken,
                    call=call,
                    relayed=relayed,
                    about=about,
                    question=question,
                    picked=picked,
                )
        except (task_budget.BudgetExceeded, TimeoutError) as exc:
            if isinstance(exc, TimeoutError) and not deadline.expired():
                raise
            reason = exc.reason if isinstance(exc, task_budget.BudgetExceeded) else "time"
            budget.stopped = reason
            self.last_stop_reason = f"budget:{reason}"
            reply_language = language or self.ui_language or self.settings.agent.language
            if reply_language in ("", "auto"):
                reply_language = "zh" if prompts.detect_language(user_input) == "Chinese" else "en"
            final = task_budget.BudgetExceeded(reason).message(reply_language)
            if self.last_retry_summary:
                final = f"{final}\n\n{self.last_retry_summary}"
            self._repair_dangling_tool_calls(reason=final)
            self.messages.append(Message.assistant(final))
            self.ui.on_assistant_message(final, None)
            self.state = AgentState.FINISHED
            self._save_session()
            return final
        finally:
            try:
                self.last_budget = budget.snapshot()
                # a line in the audit log when a budget is in force or was reached; a task
                # with no limits set leaves the log as it was
                if budget.limited or budget.stopped:
                    self.audit.record("task_budget", **self.last_budget)
            finally:
                task_budget.end(token)

    def _previous_requests(self) -> list[Message]:
        """The requests of the turn before this one. "Carry on" or "send that report" means
        nothing once a long turn has pushed them out of the window."""
        seen = self.view()
        earlier = seen[: len(seen) - (len(self.messages) - self._task_start)]
        return requests(earlier, 1)

    def _with_requests(
        self, window: list[Message], protected: list[Message], tail: Message | None
    ) -> list[Message]:
        # A long turn pushes the request out of the message window; without it the model
        # forgets what it was asked and guesses, so it stays in view whatever the limits,
        # and so do the previous turn's.
        present = {rid for m in window if (rid := m.meta.get("request_id")) is not None}
        window = [m for m in protected if m.meta.get("request_id") not in present] + window
        if tail:
            window.append(tail)
        # pinned requests may carry pictures: the cap counts them too
        return keep_newest_images(window, self.settings.agent.max_context_images)

    def _shorter(
        self, system_prompt: str, tools: list[dict[str, Any]] | None, most: int
    ) -> Iterator[list[Message]]:
        """Windows for :meth:`_context_limit` that begin later than one of ``most`` messages."""
        history = self._trimmed_view()
        if self.sums_up is not None:
            history = self._from_summary(history)
        plain = [shorten(m, SHORT).model_copy(update={"images": None}) for m in history]
        costs = [task_budget.estimate_tokens([m]) for m in self._with_notes(plain)]
        room = self._context_limit()
        room -= task_budget.estimate_tokens([Message.system(system_prompt)], tools)
        self.room = max(0, room)
        for one in windows(history, costs, room) if room > 0 else ():
            if len(one) < most:
                yield one

    def _request_context(
        self,
        system_prompt: str,
        tools: list[dict[str, Any]] | None,
        tail: Message | None = None,
    ) -> list[Message]:
        protected = self._previous_requests() + [
            m for m in self.messages[self._task_start :] if m.meta.get("user_request")
        ]
        limit = self._context_limit()
        window = whole = self._with_requests(self.context_messages(), protected, tail)
        if limit:
            # A window that is too long begins later, by a large step. When none fits, the
            # messages go one by one below.
            for one in chain((whole,), self._shorter(system_prompt, tools, len(whole))):
                one = one if one is whole else self._with_requests(one, protected, tail)
                visible = {call.id for m in one for call in m.tool_calls or []}
                ends = [m for m in (self._task_ledger(visible),) if m is not None]
                asked = [Message.system(system_prompt), *self._with_notes(one + ends)]
                if fits(asked, tools, limit):
                    window = one
                    break
        ledger: Message | None = None
        while True:
            # the tail stays last; the ledger stands before it
            ends = [m for m in (ledger, tail) if m is not None]
            asked = [m for m in window if m is not tail] + ends
            fitted = fit_context(
                [Message.system(system_prompt), *self._with_notes(asked)],
                tools,
                limit,
                protected + ([ledger] if ledger else []),
            )
            # copies share the original's meta
            left = {id(m.meta) for m in fitted}
            if any(id(m.meta) not in left for m in window if notes.of(m)):
                # what went said something: write it into the ones that stay
                window = [m for m in window if id(m.meta) in left]
                continue
            visible = {call.id for message in fitted for call in message.tool_calls or []}
            known, ledger = ledger, self._task_ledger(visible)
            if (known.content if known else None) == (ledger.content if ledger else None):
                return fitted
            # The ledger can evict another exchange. Begin again with what was left until it
            # stops changing; removed messages never reenter.
            window = [m for m in window if id(m.meta) in left]

    def _task_ledger(self, visible: set[str]) -> Message | None:
        """The sensitive actions and file writes whose calls are no longer in view.
        Out of the window, the model sends the same mail again. Files
        read are left out: listing their names did not cut rereads."""
        pending: dict[str, tuple[int, Any]] = {}
        succeeded: list[tuple[int, Any]] = []
        for index, message in enumerate(self.view()):
            if message.role == Role.ASSISTANT:
                for call in message.tool_calls or []:
                    pending[call.id] = (index, call)
            elif message.role == Role.TOOL and message.tool_call_id in pending:
                entry = pending.pop(message.tool_call_id)
                if message.meta.get("tool_ok") is True and message.tool_call_id not in visible:
                    succeeded.append(entry)

        done: list[str] = []
        for _, call in sorted(succeeded, key=lambda entry: entry[0]):
            tool = self.tools.get(call.name)
            if tool is None:
                continue
            args = call.arguments
            action = args.get("action") if call.name == "files" else None
            try:
                assessment = tool.assess(args)
                risk, summary = assessment.risk, assessment.summary
            except Exception:  # noqa: BLE001
                risk, summary = tool.risk, tool.name
            if risk == RiskLevel.SENSITIVE or action in ("write", "append"):
                done.append(summary)
        if not done:
            return None
        lines = ["[Runtime note, not from the user] Earlier in this conversation, out of view now:"]
        lines.append("Done:")
        if len(done) > 60:
            lines.append(f"({len(done) - 60} older actions omitted)")
        lines.extend(f"- {summary}" for summary in done[-60:])
        lines.append("Do not repeat an action listed as done unless the user asks for it again.")
        return Message.user("\n".join(lines))

    def _context_limit(self) -> int:
        """In tokens, 0 for none: what the settings say, and what the model said in this run."""
        return min(
            (n for n in (self.settings.agent.max_context_tokens, self._window) if n), default=0
        )

    async def _ask_within(
        self,
        system_prompt: str,
        tools: list[dict[str, Any]] | None,
        tail: Message | None = None,
    ) -> LLMResponse:
        """One reply. A model that refuses the request for its length, and says how much it
        takes, is asked again with a shorter history, for the rest of the run as well. When
        nothing shorter fits, the whole request goes out once more, for whoever may step in."""
        refused: Exception | None = None
        for tries_left in (2, 1, 0):
            try:
                context = self._request_context(system_prompt, tools, tail)
            except task_budget.BudgetExceeded:
                if refused is None:
                    raise
                # the beginning alone is too long for this model
                self._window, tries_left = 0, 0
                context = self._request_context(system_prompt, tools, tail)
            token = window.shortens.set(tries_left > 0)
            try:
                return await self._ask_model(context, tools)
            except Exception as exc:
                said = window.window_of(window.told(exc)) if tries_left else None
                if said is None:
                    raise
                refused = exc
                room = said.room(task_budget.estimate_tokens(context, tools))
                # the second time it has to come out shorter than the first
                self._window = min(room, self._window * 3 // 4) if self._window else room
                logger.info("{} tokens are the most this model takes; asking again", said.limit)
            finally:
                window.shortens.reset(token)
        raise AssertionError("unreachable")

    async def _ask_model(
        self, context: list[Message], tools: list[dict[str, Any]] | None
    ) -> LLMResponse:
        """One reply, for a step and for the wrap-up at the step limit alike."""
        with llm_session.step():
            response = await task_budget.ask(
                self.llm,
                context,
                tools=tools,
                on_delta=self.ui.on_text_delta,
                on_reasoning_delta=self.ui.on_reasoning_delta,
            )
        if response.finish_reason == "length" and not response.content and not response.tool_calls:
            # the model thought until the budget ran out (reasoning models do on a
            # hard step): the same call once more, with room to think and answer
            logger.info("reply cut off before it began; asking again with more room")
            with llm_session.step():
                response = await task_budget.ask(
                    self.llm,
                    context,
                    tools=tools,
                    on_delta=self.ui.on_text_delta,
                    on_reasoning_delta=self.ui.on_reasoning_delta,
                    max_tokens=self.llm.roomier_max_tokens(),
                )
        if response.request_id:
            self.last_call = (response.request_id, response.turn_source)
        return response

    async def _run(
        self,
        user_input: str,
        purpose: str | None = None,
        files: list[Attachment] | None = None,
        language: str = "",
        run: str = "person",
        mid: str = "",
        task: str = "",
        spoken: bool = False,
        call: Calling | None = None,
        relayed: bool = False,
        about: Quote | None = None,
        question: list[str] | None = None,
        picked: bool = False,
    ) -> str:
        """One task: a user message (or a background prompt) worked to completion.

        ``purpose`` is what approval cards show as the reason for an action; it defaults
        to the message itself. ``files`` are the attachments that came with the message.
        ``language`` is the BCP-47 tag of the client's screens when the client sent one;
        it is remembered for the conversation and names the reply language ahead of the
        script of the message. ``run`` is what set the turn going (``person`` by default;
        ``schedule``, ``feed``, ``goal``, ``hub`` for the runs nobody typed), told to the
        relay with every call of the turn. ``task`` carries on an earlier task. ``call``,
        ``relayed``, ``about``, ``question`` and ``picked``: see :class:`Incoming`.
        """
        if self.state == AgentState.RUNNING:
            raise RuntimeError("agent is already running")
        self.state = AgentState.RUNNING
        self.turns += 1
        self._window = 0
        self._came_in.clear()
        final: str | None = None
        turn_retries: list[dict[str, Any]] = []
        task_token: Any = None
        session_token: Any = None
        turn_token: Any = None
        try:
            if language:
                self.ui_language = language
            self._run_kind = run
            self.calling = call
            typed = _own_words(user_input, about)
            asked = self._asked(about)
            user_input = user_input if picked else self._expand_skill(user_input)
            request = self.user_message(user_input, files, mid, spoken and call is None)
            request.meta["turn_start"] = True
            if run != "person":
                request.meta["run"] = run
            self.messages.append(request)
            attached = {"files": [a.path for a in files]} if files else {}
            self.audit.record("user_message", content=user_input, **attached)
            await self._take_note(request, user_input, call, about, question)
            system_prompt = self.build_system_prompt()
            tool_params = self.tools.to_params()
            step = 0
            empty_replies = 0
            task_token = self.sentinel.begin_task(
                purpose or user_input,
                task_id=task or None,
                conversation=self.conversation_id,
                execution_llm=self.llm,
                run=run,
                request="" if relayed else typed,
                question=asked,
                stays_here=run == "person" and self.stays_from() is not None,
                spoken=spoken,
                picked=picked,
                aside=call is not None,
            )
            self._look_at_post(about)
            session_token = llm_session.enter(self.session_id)
            turn_token = llm_session.begin_turn(run, self.turns, call is not None)
            while step < self.settings.agent.max_steps:
                step += 1
                if self._drain_inbox():
                    logger.debug("folded queued user message(s) into the running turn")
                    empty_replies = 0  # a new message deserves its own second try
                    while self._came_in:
                        await self._take_note(*self._came_in.pop(0))
                    # the app's language can be another now
                    system_prompt = self.build_system_prompt()
                # after the notes: a step is written once, what is changed later is not
                self._save_step()
                if self.sums_up is not None:
                    self.sums_up()
                response = await self._ask_within(system_prompt, tool_params)
                if self.llm.vision_available is False and not self._told_no_vision:
                    if any(m.images for m in self.messages if m.role == Role.USER):
                        self._told_no_vision = True
                        self.ui.warn(
                            "This model does not take images, so the picture was described to "
                            "it by name only. It stays in the workspace; a model with vision "
                            "(Settings → Connections) would see it."
                        )
                assistant = response.to_message()
                assistant.meta.update({"step": step, "usage": response.usage})
                self.messages.append(assistant)
                self._save_step()  # before its calls run: one that is cut short leaves a trace
                self.ui.on_assistant_message(response.content, response.reasoning)
                self.audit.record(
                    "assistant_message",
                    step=step,
                    content=response.content or "",
                    tool_calls=[tc.function.name for tc in response.tool_calls],
                    usage=response.usage,
                )

                if not response.tool_calls:
                    if response.content and response.content.strip():
                        final = response.content
                        self.last_stop_reason = "normal"
                        break
                    empty_replies += 1
                    if empty_replies >= 2:
                        if response.reasoning and response.reasoning.strip():
                            final = response.reasoning.strip()
                            self.ui.on_text_delta(final)
                            self.last_stop_reason = "normal"
                        else:
                            final = ""
                            self.last_stop_reason = "empty_reply"
                        break
                    nudge = (
                        "(Your reply contained only internal thinking with no visible answer. Write your final response directly outside thinking tags.)"
                        if response.reasoning and response.reasoning.strip()
                        else "(Your reply was empty. Continue the task, or call `terminate` if it is done.)"
                    )
                    self.messages.append(Message.user(nudge))
                    continue

                empty_replies = 0  # only replies in a row count, and this one asked for a tool
                stop = False
                batch_failed = False
                pictures: list[str] = []
                for tool_call in response.tool_calls:
                    budget = task_budget.current()
                    if budget is not None:
                        budget.check()
                    tool = self.tools.get(tool_call.name)
                    refused = tool.out_of_place(call is not None) if tool is not None else ""
                    if (
                        batch_failed
                        and isinstance(tool, Terminate)
                        and tool_call.arguments.get("status") != "failure"
                    ):
                        # The model wrote this summary before it could see the failure. The
                        # step may not matter to the task, so the model reads the results
                        # and decides again; nothing after `terminate` runs either.
                        self._repair_dangling_tool_calls(
                            reason="Not run: a tool failed in this same reply, before you "
                            "could see its result. Read the results above, then continue the "
                            "task or call `terminate` again."
                        )
                        break
                    assessment = None
                    if tool is None:
                        summary = f"{tool_call.name}(?)"
                    elif refused:
                        summary = tool_call.name
                    elif "__raw__" in tool_call.arguments:
                        raw = str(tool_call.arguments["__raw__"])
                        summary = f"{tool_call.name}: arguments cut off ({len(raw)} chars)"
                    else:
                        try:
                            assessment = tool.assess(tool_call.arguments)
                            summary = assessment.summary
                        except Exception as exc:  # noqa: BLE001
                            # the gate's assess will fail the same way, as a tool result
                            summary = f"{tool_call.name}: bad arguments ({type(exc).__name__})"
                    self.ui.on_tool_call(tool_call, summary)
                    call_entry: dict[str, Any] = {
                        "call_id": tool_call.id,
                        "tool": tool_call.name,
                        "ok": None,
                        "blocked": False,
                    }
                    self.last_turn_calls.append(call_entry)
                    if tool is None:
                        result = ToolResult.fail(
                            f"unknown tool '{tool_call.name}'. Available tools: {', '.join(self.tools.tool_map)}"
                        )
                    elif refused:
                        result = ToolResult(error=refused, blocked=True)
                    else:
                        result, retry_info = await self._execute_with_bounded_retry(
                            tool_call, tool, assessment, summary
                        )
                        if retry_info is not None:
                            turn_retries.append(retry_info)
                    self.ui.on_tool_result(tool_call, result)
                    call_entry["ok"] = result.ok
                    call_entry["blocked"] = result.blocked
                    if not result.ok:
                        batch_failed = True
                    tool_message = Message.tool(result.for_model(), tool_call.id, tool_call.name)
                    tool_message.meta["tool_ok"] = result.ok  # read by the task ledger
                    if result.outcome_unknown:
                        tool_message.meta["outcome_unknown"] = True
                    if tool is not None and not result.blocked and self._stays(tool, tool_call):
                        tool_message.meta["stays_here"] = True
                    final_text = self._final_text(
                        run, response, tool_call, tool, result, call is not None
                    )
                    if result.stop and final_text != result.output:
                        tool_message.meta["reply"] = final_text  # what the person got to read
                    self.messages.append(tool_message)
                    self._save_step()
                    if result.images:
                        pictures.extend(result.images)
                    if result.stop:
                        final = final_text
                        self.last_stop_reason = (
                            "terminate_failure"
                            if tool_call.name == "terminate"
                            and tool_call.arguments.get("status") == "failure"
                            else "normal"
                        )
                        stop = True
                        break
                if stop:
                    # Keep tool_calls/tool-result parity if the model bundled another call after terminate.
                    self._repair_dangling_tool_calls(
                        reason="Not run: you asked the user first."
                        if self.messages[-1].name == "ask_user"
                        else "Skipped after terminate."
                    )
                    break
                if (
                    pictures
                    and self.llm.vision_available is not False
                    and self.settings.llm.vision != "off"
                ):
                    # A tool result cannot carry an image, so the picture (the phone's screen)
                    # follows as a user message; models without vision get the text alone.
                    self.messages.append(
                        Message.user(
                            "[The screenshot that goes with the tool result above.]",
                            images=pictures[-2:],
                        )
                    )
                if self._is_stuck():
                    logger.warning("agent seems stuck; nudging")
                    self.messages.append(Message.user(prompts.STUCK_PROMPT))
            else:
                # Step budget exhausted: ask for a wrap-up without tools.
                # The window is taken before the prompt joins the history: as the newest
                # user message it would be the cutoff, and the wrap-up would see no work.
                wrap_up = Message.user(prompts.MAX_STEPS_PROMPT)
                wrap_up.meta["wrap_up"] = True
                response = await self._ask_within(system_prompt, None, wrap_up)
                final = response.content or ""
                if not final.strip():
                    final = "(step limit reached)"
                reply = response.to_message()
                # No tools were offered, so nothing will answer any calls in the reply. The
                # text is saved as it is shown: some providers reject an empty reply.
                reply.tool_calls = None
                reply.content = final
                reply.meta.update({"step": step, "usage": response.usage})
                # The prompt joins the history with its reply: left behind by a failed
                # request, it would tell the next turn not to call tools.
                self.messages += [wrap_up, reply]
                self.ui.on_assistant_message(final, response.reasoning)
                self.audit.record(
                    "assistant_message",
                    step=step,
                    content=final,
                    tool_calls=[tc.function.name for tc in response.tool_calls],
                    usage=response.usage,
                    wrap_up=True,  # any calls listed here were ignored
                )
                self.last_stop_reason = "step_limit"
            self.state = AgentState.FINISHED
        except asyncio.CancelledError:
            self._mark_cut_short()
            self._repair_dangling_tool_calls(
                reason="Cancelled before this tool finished.", begun=True
            )
            self.state = AgentState.IDLE
            raise
        except task_budget.BudgetExceeded:
            raise
        except Exception as exc:
            self._repair_dangling_tool_calls(
                reason=f"Tool failed unexpectedly: {type(exc).__name__}", begun=True
            )
            self.state = AgentState.ERROR
            raise
        finally:
            text = final or ""
            if turn_retries:
                note = _format_retry_summary(turn_retries)
                self.last_retry_summary = note
                text = f"{text}\n\n{note}" if text else note
                final = text
                if (
                    self.state == AgentState.FINISHED
                    and self.messages
                    and self.messages[-1].role == Role.ASSISTANT
                ):
                    existing = self.messages[-1].content or ""
                    self.messages[-1].content = f"{existing}\n\n{note}" if existing else note
            if turn_token is not None:
                llm_session.end_turn(turn_token)
            if session_token is not None:
                llm_session.leave(session_token)
            if task_token is not None:
                ctx = current_task()
                if ctx is not None and ctx.stays_here and self.stays_from() is None:
                    # such a tool was broken off and left no result to carry the mark
                    self.messages[self._task_start].meta["stays_here"] = True
                self.sentinel.end_task(task_token)
            self.calling = None
            self._save_session()
        return text

    async def _execute_with_bounded_retry(
        self,
        call: ToolCall,
        tool: BaseTool,
        assessment: CallAssessment | None,
        summary: str,
    ) -> tuple[ToolResult, dict[str, Any] | None]:
        """Retry only idempotent in-sandbox writes up to MAX_SANDBOX_WRITE_RETRIES,
        rechecking eligibility and routing every attempt through Sentinel."""
        result = await self.sentinel.guard(call, tool)

        identity = assessment.retry_identity if assessment is not None else None
        if (
            result.ok
            or result.blocked
            or assessment is None
            or not assessment.permits_retry(identity)
        ):
            return result, None

        first_error = result.error or "unknown error"
        retries = 0
        for retry_num in range(1, MAX_SANDBOX_WRITE_RETRIES + 1):
            try:
                fresh_assessment = tool.assess(call.arguments)
            except Exception:  # noqa: BLE001
                break
            if not fresh_assessment.permits_retry(identity):
                break
            budget = task_budget.current()
            if budget is not None:
                budget.check()
            delay = SANDBOX_WRITE_RETRY_DELAYS[
                min(retry_num - 1, len(SANDBOX_WRITE_RETRY_DELAYS) - 1)
            ]
            if delay > 0:
                await asyncio.sleep(delay)
            try:
                fresh_assessment = tool.assess(call.arguments)
            except Exception:  # noqa: BLE001
                break
            if not fresh_assessment.permits_retry(identity):
                break
            if budget is not None:
                budget.check()
            self.ui.warn(f"Retrying {summary} ({retry_num}/{MAX_SANDBOX_WRITE_RETRIES})")
            result = await self.sentinel.guard(call, tool, retry_identity=identity)
            retries = retry_num
            if result.ok or result.blocked:
                break

        if retries == 0:
            return result, None

        note = f"[retried {retries} time(s) inside sandbox; initial error: {first_error}]"
        if result.ok:
            result.output = f"{result.output}\n{note}" if result.output else note
        elif result.error:
            result.error = f"{result.error} {note}"
        else:
            result.error = note
        return result, {
            "summary": summary,
            "retries": retries,
            "ok": result.ok,
            "first_error": first_error,
            "last_error": result.error or "",
        }

    # ------------------------------------------------------------------ session persistence
    def reset(self) -> None:
        self.messages.clear()
        # only this conversation: the taint of the chats running beside this one is theirs
        self.sentinel.untaint(self.conversation_id or "")
        self.sentinel.links.forget(self.conversation_id or "")
        self.state = AgentState.IDLE

    def _save_step(self) -> None:
        """What came since the last step, for a process that ends before the run does."""
        if not self.session_file:
            return
        self._note_private()
        try:
            if self._journal.add(self.session_file, self.messages, self.turns, self._private()):
                return
        except OSError as exc:
            logger.warning("could not save a step: {}", exc)
            return
        self._save_session()

    def _save_session(self) -> None:
        if not self.session_file:
            return
        self._note_private()
        base = self._journal.begin()
        temporary: Path | None = None
        try:
            self.session_file.parent.mkdir(parents=True, exist_ok=True)
            data: dict[str, Any] = {
                "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "turns": self.turns,
                "private": self._private(),
                "save": base,
                "messages": [m.model_dump(mode="json") for m in self.messages],
            }
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                errors="backslashreplace",  # half an emoji becomes the escape JSON has for it
                dir=self.session_file.parent,
                prefix=f".{self.session_file.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                json.dump(data, handle, ensure_ascii=False, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.session_file)
            temporary = None
            self._journal.saved(self.session_file, base, len(data["messages"]))
        except OSError as exc:  # pragma: no cover
            logger.warning("could not save session: {}", exc)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def load_session(self, path: Path) -> int:
        data = json.loads(Path(path).read_text("utf-8"))
        self.messages = [Message.model_validate(m) for m in data.get("messages", [])]
        self.turns = int(data.get("turns", 0))
        base = str(data.get("save") or "")
        steps, turns, private = read_steps(Path(path), base, len(self.messages))
        self.messages += steps
        self.turns = max(self.turns, turns)
        if private or (data["private"] if "private" in data else self._may_hold_private()):
            self.sentinel.taint(self.conversation_id or "")
        if steps:
            self._mark_cut_short()
        self._forget_questions()
        self._repair_dangling_tool_calls()
        self._remember_outcomes()
        self._journal = Journal()
        if steps:
            self._save_session()
        elif self.session_file and Path(path) == Path(self.session_file):
            self._journal.go_on(base, len(data.get("messages", [])))
        return len(self.messages)

    def _private(self) -> bool:
        """Whether private data was read in this conversation. Saved with it, so that a restart
        does not forget it."""
        return self.sentinel.tainted_for(self.conversation_id)

    def _note_private(self) -> None:
        """The same with a message, for a server that is set back to 1.2.0 and forward again: that
        one saves a conversation without the mark, but leaves the messages as they are."""
        if self.messages and self._private():
            if not any(m.meta.get(PRIVATE) for m in self.messages):
                self.messages[-1].meta[PRIVATE] = True

    def _reached(self, tool: BaseTool | None) -> bool:
        """Whether the model is told of it at all."""
        sources = self.tools.sources
        return tool is not None and (sources is None or sources.note(tool) is not None)

    def _stays(self, tool: BaseTool, call: Any) -> bool:
        sources = self.sentinel.sources
        try:
            return tool.only_when_asked or (
                sources is not None and sources.stays(tool, call.arguments)
            )
        except Exception:  # noqa: BLE001 - arguments no tool can read
            return True

    def _may_hold_private(self) -> bool:
        """The same for a conversation saved before that was written down: by the tools it used.
        One that is not there now belongs to a service, and may have read anything."""
        if not self.settings.sentinel.taint_tracking:
            return False
        for message in self.messages:
            for call in message.tool_calls or []:
                tool = self.tools.get(call.name)
                try:
                    if (
                        tool is None
                        or tool.assess(call.arguments).reads_private_data
                        or self._stays(tool, call)
                    ):
                        return True
                except Exception:  # noqa: BLE001 - arguments no tool can read were never run
                    continue
        return False

    def put_off(self) -> bool:
        """No model answered, and the work is begun again later. A turn that got nowhere leaves
        no trace; one that did something counts as cut off by a restart: its steps stay known, and
        the Sentinel asks before one of them is made again. True for the latter."""
        begun = len(self.messages) > self._task_start + 1
        if begun:
            self._mark_cut_short()
            self._remember_outcomes()
        else:
            del self.messages[self._task_start :]
        self._save_session()
        return begun

    def _forget_questions(self) -> None:
        """After a restart no question waits any more. Work that is begun again must not count on
        the answer."""
        cut_short = False
        for message in self.messages:
            if message.meta.get("turn_start"):
                cut_short = bool(message.meta.get("cut_short"))
            if cut_short and message.role == Role.TOOL and WAITING in (message.content or ""):
                message.content = LAPSED

    def settle(self, name: str, args: dict[str, Any], result: ToolResult | None) -> bool:
        """What came of a step that waited (None: it only begins), put where the work that is begun again reads it: at
        the call itself. False when that call is not in the conversation any more."""
        calls = {
            c.id: c
            for m in self.messages
            for c in m.tool_calls or []
            if c.function.name == name and c.arguments == args
        }
        found = False
        for message in self.messages:
            if message.role != Role.TOOL or message.tool_call_id not in calls:
                continue
            if WAITING not in (message.content or "") and not message.meta.get("late"):
                continue
            found = True
            message.meta["late"] = True
            message.meta["outcome_unknown"] = result is None
            message.meta["tool_ok"] = result is not None and result.ok
            message.content = CUT_SHORT if result is None else result.for_model(20_000)
        if found:
            self._save_session()
        return found

    def _mark_cut_short(self) -> None:
        """The latest turn did not get to its end. When it is work that comes at its time, it is
        begun again."""
        for message in reversed(self.messages):
            if message.meta.get("turn_start"):
                message.meta["cut_short"] = True
                return

    def _remember_outcomes(self) -> None:
        """After a restart: a call whose end nobody saw may have taken effect, and those a cut
        off run had finished did. The Sentinel asks before one of them is made again."""
        calls: dict[str, ToolCall] = {}  # some models number them anew in every reply
        cut_short = False
        for message in self.messages:
            calls |= {c.id: c for c in message.tool_calls or []}
            if message.meta.get("turn_start"):
                cut_short = bool(message.meta.get("cut_short"))
            unknown = bool(message.meta.get("outcome_unknown"))
            ran = cut_short and message.meta.get("tool_ok") is True
            call = calls.get(message.tool_call_id or "") if unknown or ran else None
            tool = self.tools.get(call.name) if call is not None else None
            if call is not None and tool is not None:
                self.sentinel.remember_call(
                    self.conversation_id or "", tool, call.arguments, known=ran
                )

    def _repair_dangling_tool_calls(self, reason: str = "", begun: bool = False) -> None:
        """A restart in the middle of a tool call (say, while an approval was pending)
        leaves an assistant message whose tool calls have no results. Providers reject
        that history outright, so give every orphan a result that says what happened."""
        repaired: list[Message] = []
        i = 0
        while i < len(self.messages):
            msg = self.messages[i]
            repaired.append(msg)
            i += 1
            if msg.role != Role.ASSISTANT or not msg.tool_calls:
                continue
            answered: set[str] = set()
            while i < len(self.messages) and self.messages[i].role == Role.TOOL:
                repaired.append(self.messages[i])
                answered.add(self.messages[i].tool_call_id or "")
                i += 1
            under_way = True  # they run one after the other: only the first can have begun
            for call in msg.tool_calls:
                if call.id in answered:
                    continue
                text = reason or (CUT_SHORT if under_way else NOT_BEGUN)
                result = Message.tool(text, call.id, call.function.name)
                if under_way and (begun or not reason):
                    result.meta["outcome_unknown"] = True
                if not reason:
                    tool = self.tools.get(call.function.name)
                    if tool is not None and self._stays(tool, call):
                        result.meta["stays_here"] = True  # it may have shown something
                under_way = False
                repaired.append(result)
                if reason:
                    self.ui.on_tool_result(call, ToolResult.fail(reason))
        if len(repaired) != len(self.messages):
            logger.info("repaired {} unanswered tool call(s)", len(repaired) - len(self.messages))
            self.messages = repaired


__all__ = ["MuseAgent"]

"""The Sentinel: every tool call passes through here.

    agent  ──►  Sentinel.guard()  ──►  policy  ──►  grants / approval  ──►  vault.resolve
                                                                              │
    agent  ◄──  redact(result)  ◄──  taint bookkeeping  ◄──  execute  ◄───────┘

Nothing the model asks for reaches the outside world unless the Sentinel lets it. A question
has two answers, yes and no; a yes holds for the task under way and that kind of step, and for
one step where the kind is asked about every time (:mod:`nanomuse.permissions`).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import time
import uuid
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit
from weakref import WeakValueDictionary

from nanomuse import connectors, unseen
from nanomuse.background import spawn
from nanomuse.config import SentinelSettings
from nanomuse.links import SeenLinks, canonical, find_links, redirect_allowed
from nanomuse.logger import logger
from nanomuse.mail_step import withhold
from nanomuse.permissions import EACH_TIME, Kind, confirmed_by_hand
from nanomuse.plain_step import Service
from nanomuse.schema import STEP_KEY, RiskLevel, ToolCall, ToolResult, Whole
from nanomuse.sentinel.audit import AuditLog, channel_of
from nanomuse.sentinel.captcha import TOOL as CAPTCHA_TOOL
from nanomuse.sentinel.captcha import CaptchaHelp, CaptchaRefused
from nanomuse.sentinel.grants import (
    KEEP_TASKS,
    Grant,
    GrantStore,
    grant_key,
    wire_grant_target,
)
from nanomuse.sentinel.policy import Decision, Policy, PolicyResult, host_allowed
from nanomuse.sources import SWITCHED_OFF, Reach, Sources
from nanomuse.tools.base import BaseTool, CallAssessment, safe_execute
from nanomuse.tools.browser_sites import site_of
from nanomuse.ui import UI, ApprovalDecision, ApprovalRequest
from nanomuse.vault import PLACEHOLDER_RE, CredentialVault

if TYPE_CHECKING:
    from nanomuse.llm.base import BaseLLM
    from nanomuse.memory.store import MemoryStore
    from nanomuse.sentinel.review import SentinelReviewer


UNKNOWN_PAGE = (
    "the page was not opened: private data was read earlier in this conversation, and this "
    "address did not come from a public source. Nobody was asked. Find the page with "
    "web_search and open the address exactly as given, or use another source. If the user "
    "asked for this very page, open it for them with the browser's `navigate`"
)

#: a page opened for the person at an address the model made: worth a question, not a refusal
MADE_ADDRESS = (
    "private data was read earlier in this conversation, and this address was not among what was "
    "read or written here: the agent put it together, so it could carry some of that data"
)
READ_ADDRESS = "the address stands word for word in something read in this conversation"
ANOTHER_ADDRESS = (
    "another address from private sources was already opened in this task; which of several is "
    "opened can tell a stranger something too"
)
ACTING_ADDRESS = (
    "opening this address may already do something in your name, such as confirming, signing in or "
    "signing off"
)
#: words in an address whose mere opening settles something: mail is full of them
_ACTS = re.compile(
    r"(?<![a-z])(?:unsubscribe|unsub|abmeld\w*|abbestell\w*|austragen|opt-?(?:in|out)|confirm\w*"
    r"|best(?:ae|%c3%a4|ä)tig\w*|verif\w*|validat\w*|activat\w*|aktivier\w*|approv\w*"
    r"|freigeb\w*|freigabe|accept\w*|annehmen|zustimm\w*|decline\w*|reject\w*|ablehn\w*"
    r"|cancel\w*|storn\w*|k(?:ue|%c3%bc|ü)ndig\w*|delet\w*|remove\w*|l(?:oe|%c3%b6|ö)sch\w*"
    r"|reset\w*|passwor[dt]\w*|magic\w*|log-?in|sign-?in|sso|oauth\w*|token|otp|pay|zahl\w*"
    r"|rsvp|vote|subscribe)(?![a-z])",
    re.IGNORECASE,
)
#: what tells of nothing but Puck's own: reading it brings no stranger's words in
_OWN_TOOLS = frozenset(
    {"skills", "goals", "reminders", "triggers", "remember", "forget", "recall", "ask_user"}
)

#: Puck's own tools that carry something out of the conversation, into what other runs, other
#: conversations or other agents go by, and their actions that do not
_CARRIES_ON: dict[str, frozenset[str]] = {
    "remember": frozenset(),
    "profile_doc": frozenset({"read"}),
    "interests": frozenset({"list"}),
    "skills": frozenset({"list", "use", "remove"}),
    "goals": frozenset({"list", "get"}),
    "reminders": frozenset({"list", "cancel"}),
    "triggers": frozenset({"list", "cancel"}),
    "contacts": frozenset({"search", "get", "list", "remove"}),
    "calendar": frozenset({"", "agenda", "search", "free", "refresh", "delete", "undo"}),
    "feed_post": frozenset(),
    "delegate": frozenset(),
    "device_put": frozenset(),
    "in_background": frozenset(),
    "coding_agents": frozenset({"agents", "sessions", "session", "runs", "stop"}),
}
STAYS_HERE = (
    "this conversation read something that is only there when you ask for it, and this would "
    "keep some of it or hand it on"
)

SAID_NO = (
    "the person already said no to this in this task. Do without it, and say in one line what "
    "was left out"
)
CALLED_OFF = "the work it belonged to was called off in the meantime; nothing was done"
CHANGED = (
    "you confirmed this step, and then it was no longer the one that was shown (another price, "
    "another button); nothing was done"
)
WAITING = (
    "this step waits for the person's yes; nothing was done yet. The question is on their "
    "devices. Go on with whatever does not depend on it and do not try the step again: once "
    "they agree it is carried out and you are told here. If nothing else is left, say in one "
    "line what is waiting"
)
#: runs nobody sits in front of: a question there waits by itself
BACKGROUND_RUNS = frozenset({"schedule", "goal", "feed"})
#: how long such a question waits, in seconds
BACKGROUND_WAIT_S = 24 * 3600.0


def _note(kind: str, data: dict[str, Any]) -> None:
    """A client event about a decision (``sentinel.decision``, ``approval.result``): the
    tool, the risk, the outcome and who settled it — codes, never the arguments or the
    summary. Nothing leaves without a signed-in account (nanomuse.telemetry)."""
    try:
        from nanomuse.telemetry import telemetry

        telemetry.event(kind, data)
    except Exception:  # noqa: BLE001 - a note about the gate, never the gate
        pass


def _settled_by(verdict: Any) -> str:
    """Who answered an approval: the person, or nobody in time."""
    reason = str(getattr(verdict, "reason", "") or "")
    return "timeout" if reason.startswith("no answer") else "person"


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


@dataclass
class TaskContext:
    """The agent run a tool call belongs to: gives a question its purpose, and its answer
    the time it holds. A run outside any conversation (``nanomuse run``, a scheduled job)
    stands in for one itself."""

    id: str
    purpose: str = ""
    conversation: str = ""
    purpose_truncated: bool = False
    execution_llm: BaseLLM | None = field(default=None, repr=False, compare=False)
    run: str = "person"
    # the conversation used a tool that is there only when asked: what it holds stays there
    stays_here: bool = False
    # on a call: a question waits beside the run, as in one nobody sits in front of
    aside: bool = False

    @property
    def conversation_id(self) -> str:
        return self.conversation or self.id


@dataclass
class Late:
    """A step of a background run that was carried out after the run went on without it."""

    task: TaskContext
    summary: str
    result: ToolResult


_current_task: ContextVar[TaskContext | None] = ContextVar("nanomuse_task", default=None)
#: inside a tool that is being carried out: a question of one of its own steps is waited for
_within: ContextVar[bool] = ContextVar("nanomuse_within_a_tool", default=False)


def current_task() -> TaskContext | None:
    return _current_task.get()


def _call_hash(tool: BaseTool, args: dict[str, Any]) -> str:
    """The full arguments, not the audit log's shortened strings: the same recipient and subject
    with another body is another call, a real follow-up."""
    clean_args = {name: value for name, value in args.items() if name != STEP_KEY}
    identity = tool.name + json.dumps(clean_args, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


class Sentinel:
    def __init__(
        self,
        settings: SentinelSettings,
        audit: AuditLog,
        ui: UI,
        vault: CredentialVault | None = None,
        persistent_approvals_file: Path | None = None,
        memory: MemoryStore | None = None,
        links_file: Path | None = None,
    ):
        self.settings = settings
        self.policy = Policy(settings)
        self.audit = audit
        self.captcha = CaptchaHelp(audit)
        self.ui = ui
        self.vault = vault
        self.memory = memory
        # private data was read in these conversations; per conversation, because one agent
        # loop per thread shares this Sentinel and clearing a side chat must not forget
        # what another conversation read
        self._tainted: set[str] = set()
        # the public addresses each conversation has seen: reading one of them never asks
        self.links = SeenLinks(links_file)
        # something from outside Puck was read here: a page, a mail, a file, a service
        self._foreign: set[str] = set()
        # the address from a private source each task has opened without a question
        self._opened: dict[str, str] = {}
        self._sensitive_calls: dict[str, set[str]] = {}
        self._sensitive_unknown_calls: dict[str, set[str]] = {}
        # Identical sensitive calls stay serialized through execution. Other calls
        # may execute independently once their existing approval lock is released.
        self._sensitive_locks: WeakValueDictionary[tuple[str, str], asyncio.Lock] = (
            WeakValueDictionary()
        )
        self.grants = GrantStore(persistent_approvals_file)
        # what becomes of a step of a background run that was agreed to later; None where
        # nobody takes it, and the run then waits for the answer
        self.on_late: Callable[[Late], None] | None = None
        # the same step was answered: the task, the call, and what came of it, or None when it
        # is agreed to and only begins. True: the work is told, `on_late` is not needed
        self.on_answer: Callable[[str, str, dict[str, Any], ToolResult | None], bool] = lambda *_: (
            False
        )
        # whether the work a question belongs to is still to be done
        self.wanted: Callable[[str], bool] = lambda _: True
        # steps of background runs that wait for a yes, or are being carried out after one:
        # their task and the call, with the question while it can still be taken back
        self._out: dict[tuple[str, str], asyncio.Task[None] | None] = {}
        # calls the person declined, by task; the same call is not asked about twice
        self._declined: dict[str, set[str]] = {}
        self.reviewer: SentinelReviewer | None = None
        #: what may be read, and when (nanomuse/sources.py)
        self.sources: Sources | None = None
        # what the person wrote, by conversation; not kept over a restart
        self._said: dict[str, deque[str]] = {}
        # the last of it, also when it was spoken
        self._last_said: dict[str, str] = {}
        # Wait only for this conversation's open question about a kind of step, then look at
        # the answers again. Other conversations must not wait on its unanswered card.
        # Idle locks disappear, including ones for short-lived standalone tasks.
        self._approval_locks: WeakValueDictionary[tuple[str, str | None], asyncio.Lock] = (
            WeakValueDictionary()
        )

    # ------------------------------------------------------------------ taint
    @staticmethod
    def _taint_key() -> str:
        """The conversation the running call belongs to; a run outside any conversation
        stands in for one itself, as in :attr:`TaskContext.conversation_id`."""
        task = _current_task.get()
        return task.conversation_id if task else ""

    @property
    def tainted(self) -> bool:
        """Whether private data was read in the conversation of the call being assessed."""
        return self.tainted_for(self._taint_key())

    def tainted_for(self, conversation: str | None) -> bool:
        return (conversation or "") in self._tainted

    def tainted_any(self) -> bool:
        """For a status view that is not answering for one conversation."""
        return bool(self._tainted)

    def taint(self, conversation: str | None = None) -> None:
        cid = self._taint_key() if conversation is None else conversation
        if cid not in self._tainted:
            logger.debug("conversation {} is now tainted (read private data)", cid or "itself")
        self._tainted.add(cid)

    def read_foreign(self, conversation: str | None = None) -> None:
        """The conversation holds words that came from outside."""
        self._foreign.add(self._taint_key() if conversation is None else conversation)

    def _clean(self, task: TaskContext | None) -> bool:
        """Whether a person started this run and nothing but their own words led to it."""
        key = self._taint_key()
        return (
            task is not None
            and task.run == "person"
            and key not in self._tainted
            and key not in self._foreign
        )

    def _opens(
        self,
        policy: PolicyResult,
        assessment: CallAssessment,
        task: TaskContext | None,
    ) -> bool:
        """What becomes of a page nobody named that would be opened for the person, after
        private data was read. In a run a person started: one that stands word for word in what
        was read opens, once a task and unless opening it may settle something; the rest is
        asked about. Returns whether it opens for that reason alone. Everywhere else it stays
        refused."""
        address = assessment.reads_address or ""
        if not assessment.opens_for_person or task is None or task.run != "person":
            return False
        why = MADE_ADDRESS
        policy.kind = Kind.SHARE
        policy.place = assessment.egress_target or assessment.target or address
        if self.links.knows(self._read_key(), address):
            first = canonical(address)
            if _ACTS.search(address):
                why = ACTING_ADDRESS
                policy.kind, policy.once = Kind.SEND, True
            elif self._opened.setdefault(task.id, first or "") == first:
                policy.decision, policy.unknown_page = Decision.ALLOW, False
                policy.reasons = [READ_ADDRESS]
                return True
            else:
                why = ANOTHER_ADDRESS
        policy.decision, policy.unknown_page = Decision.ASK, False
        policy.reasons = [why]
        return False

    def _read_key(self) -> str:
        """Where the addresses from private sources are kept, apart from the public ones."""
        return self._taint_key() + "\0read"

    def _note_read(
        self,
        tool: BaseTool,
        args: dict[str, Any],
        assessment: CallAssessment,
        result: ToolResult,
    ) -> None:
        """What a private source showed. A source the conversation has written to teaches no
        address: the model could have put it there to read it back."""
        source = str(getattr(tool, "server", "") or tool.name)
        wrote = self._taint_key() + "\0wrote"
        mark = f"https://wrote.invalid/{quote(source)}"
        kind = assessment.step()
        if kind == Kind.COMMAND or tool.name == "python_execute":
            mark = "https://wrote.invalid/files"
        if kind != Kind.READ:
            self.links.learn(wrote, [mark])
        elif assessment.reads_private_data and not self.links.knows(wrote, mark):
            # a service's answer is often JSON, which writes some characters its own way
            text = result.output.replace("\\/", "/").replace("\\u0026", "&")
            self.links.learn(self._read_key(), find_links(text), args)

    def _forget_read(self, conversation: str) -> None:
        for part in ("", "\0read", "\0wrote"):
            self.links.forget(conversation + part)
        self._foreign.discard(conversation)

    def untaint(self, conversation: str | None = None) -> None:
        self._tainted.discard(self._taint_key() if conversation is None else conversation)

    def heard(
        self, text: str, question: str = "", spoken: bool = False, picked: bool = False
    ) -> None:
        """What the person wrote in the running conversation: the addresses in it are theirs,
        so opening one is what they asked for. ``question`` is what they were asked before.
        ``spoken`` words are the person's too, but they name no address and no website: one
        letter misheard leads to somebody else's. An answer they ``picked`` is the agent's own
        wording: it names nothing, and is no yes to anything but the question."""
        if not picked:
            self._heard_captcha(text, question)
        self._last_said[self._taint_key()] = "" if picked else text.strip()[:2000]
        if not (spoken or picked):
            self.vouch(self._taint_key(), text)
            said = self._said.setdefault(self._taint_key(), deque(maxlen=20))
            said.append(text.strip()[:2000])
        task = _current_task.get()
        if task is not None:
            self.grants.ask_again(task.id)
            self._declined.pop(task.id, None)

    def shown_post(self, text: str, private: bool = False) -> None:
        """The running conversation got a post of the Feed to read, as if a tool had read it: its
        addresses are known, none is the person's, and what a private source said counts as read."""
        links = find_links(text)
        if private and self.settings.taint_tracking:
            self.links.learn(self._read_key(), links)
            self.taint()
        else:
            self.links.learn(self._taint_key(), links)
        self.read_foreign()

    def said(self) -> str:
        """The person's latest message in the running conversation, word for word."""
        return self._last_said.get(self._taint_key(), "")

    def named(self, host: str) -> bool:
        """Whether the person wrote this website's name in the running conversation."""
        site = site_of(host)
        label = site.split(".")[0]
        said = " ".join(self._said.get(self._taint_key(), ())).casefold()
        names = [site, *({label, label.replace("-", " ")} if len(label) > 2 else ())]
        return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", said) for name in names)

    def _wrote_out(self, host: str | None) -> bool:
        """Whether the person wrote this website's address, not only its name, in the running
        conversation: what is typed there goes where they pointed."""
        site = site_of(host or "")
        said = " ".join(self._said.get(self._taint_key(), ())).casefold()
        return (
            "." in site
            and not site[-1].isdigit()
            and bool(re.search(rf"(?<![\w.@-]){re.escape(site)}(?![\w-])", said))
        )

    def _pointed_at(self, address: str) -> bool:
        """Whether the person meant this page: any page of a website whose address they wrote,
        and the front page of one they named. A front page carries nothing with it."""
        host = _host(address)
        if self._wrote_out(host):
            return True
        parts = urlsplit(address)
        site = site_of(host)
        bare = parts.path in ("", "/") and not parts.query and not parts.username
        return bare and host in (site, f"www.{site}") and self.named(host)

    def _by_source(self, tool: BaseTool, args: dict[str, Any], assessment: CallAssessment) -> None:
        """Add what the person chose for the source the call reads. Looked up again right before it
        runs: they may have chosen something else while it waited."""
        if self.sources is None or (reach := self.sources.of_tool(tool, args)) is None:
            return
        assessment.switched_off = reach is Reach.OFF
        if reach is Reach.ASKED and not tool.delivering(args):
            assessment.person_only = assessment.stays_here = True
            assessment.reads_private_data = True
        task = _current_task.get()
        if (
            reach is Reach.AUTO
            and assessment.step() == Kind.READ
            and task is not None
            and task.run != "person"
            and not getattr(tool, "public_source", False)
            and all(self._known(a) for a in tool.addresses(args))
        ):
            # chosen for this very use: nobody is there to be asked about looking. A search or a
            # fetch elsewhere is no look at a source of one's own, and an address the model wrote
            # can carry something out wherever it is given
            assessment.egress_configured = True

    def _known(self, address: str) -> bool:
        """Whether the address came from the person or a public place, not from the model."""
        return canonical(address) is not None and (
            self.links.knows(self._taint_key(), address) or self._pointed_at(address)
        )

    def _nobody_asked(self, assessment: CallAssessment, task: TaskContext | None) -> str:
        """Why a call that only a person may set off does not run here, or nothing."""
        if assessment.switched_off:
            return SWITCHED_OFF
        if not assessment.person_only:
            return ""
        if assessment.stays_here and (task is None or task.run != "person"):
            return (
                "it is there only when the person asks for it in the chat themselves, never in a "
                "routine, a goal, a reminder, the Feed or a task from another device"
            )
        if task is None or task.run != "person":
            return (
                "only in answer to a person's own message, never in a routine, a goal, a "
                "trigger or a task from another device"
            )
        site = assessment.named_site
        if site and self.tainted and not self.named(site):
            return (
                "a mail, a file or other private data was read in this conversation, and the "
                "person did not name this website themselves; ask them which one they mean"
            )
        return ""

    @staticmethod
    def _carries_on(tool: BaseTool, args: dict[str, Any], assessment: CallAssessment) -> bool:
        """Whether the call takes something out of the conversation to where it lasts."""
        if tool.name in _CARRIES_ON:
            return str(args.get("action") or "") not in _CARRIES_ON[tool.name]
        # a connected service that is written to
        return bool(getattr(tool, "server", "")) and (
            not assessment.stays_here and assessment.step() != Kind.READ
        )

    def _heard_captcha(self, text: str, question: str) -> None:
        task = _current_task.get()
        if task is not None and task.run == "person":
            self.captcha.heard(task.conversation_id, task.id, text, question)

    def vouch(self, conversation: str, text: str, before: str = "") -> None:
        """The person wrote ``text`` for ``conversation``, in the chat or as the words of a
        routine or a goal. What stood in it ``before`` their change may be the model's."""
        old = {canonical(link) for link in find_links(before, bare=True)}
        new = [link for link in find_links(text, bare=True) if canonical(link) not in old]
        self.links.learn(conversation, new)

    # ------------------------------------------------------------------ task scope
    def begin_task(
        self,
        purpose: str = "",
        task_id: str | None = None,
        conversation: str | None = None,
        *,
        execution_llm: BaseLLM | None = None,
        run: str = "person",
        request: str = "",
        question: str = "",
        stays_here: bool = False,
        spoken: bool = False,
        picked: bool = False,
        aside: bool = False,
    ) -> Any:
        """Mark the start of an agent run, within ``conversation`` when it has one.
        ``request`` is the text that started it: the person's own words, or in a background
        run a standing text the model may have written itself, which vouches for nothing.
        ``question`` is the agent's last reply, which that text may answer. ``stays_here``: the
        conversation has used a tool that is there only when asked. ``spoken``, ``picked``: see
        :meth:`heard`. ``aside``: its questions wait beside it.
        Returns a token for :meth:`end_task`."""
        ctx = TaskContext(
            id=task_id or uuid.uuid4().hex[:10],
            purpose=purpose.strip()[:200],
            conversation=(conversation or "").strip(),
            purpose_truncated=len(purpose.strip()) > 200,
            execution_llm=execution_llm,
            run=run,
            stays_here=stays_here,
            aside=aside,
        )
        token = _current_task.set(ctx)
        if stays_here and self.settings.taint_tracking:
            self.taint()
        if run == "person" and request:
            self.heard(request, question, spoken=spoken, picked=picked)
        return token

    def end_task(self, token: Any) -> None:
        """The run is over, and nothing asks for its answers any more."""
        ctx = _current_task.get()
        if ctx is not None:
            self.captcha.forget(ctx.conversation_id)
            self._opened.pop(ctx.id, None)
        if ctx is not None and not ctx.conversation:
            self._forget_read(ctx.id)
            self._said.pop(ctx.id, None)
            self._last_said.pop(ctx.id, None)
            self._sensitive_calls.pop(ctx.id, None)
            self._sensitive_unknown_calls.pop(ctx.id, None)
        _current_task.reset(token)

    def end_conversation(self, conversation_id: str) -> None:
        """A conversation was deleted or cleared, and with it the memory that it read private
        data and of the addresses it saw."""
        self._forget_read(conversation_id or "")
        self._tainted.discard(conversation_id or "")
        self._said.pop(conversation_id or "", None)
        self._last_said.pop(conversation_id or "", None)
        self._sensitive_calls.pop(conversation_id or "", None)
        self._sensitive_unknown_calls.pop(conversation_id or "", None)

    def remember_call(
        self, conversation_id: str, tool: BaseTool, args: dict[str, Any], *, known: bool
    ) -> None:
        """A call from before a restart: one that ran (``known``), or one of which nobody saw
        the end. The same call again is a question for the person, as it would have been."""
        calls = self._sensitive_calls if known else self._sensitive_unknown_calls
        calls.setdefault(conversation_id, set()).add(_call_hash(tool, args))

    # ------------------------------------------------------------------ grants
    def forget_approvals(self) -> None:
        self.grants.clear()

    def revoke(self, key: str) -> bool:
        return self.grants.revoke(key)

    def active_grants(self) -> list[Grant]:
        return self.grants.active()

    # ------------------------------------------------------------------ per-app permission
    APP_TOOL = "computer_app"

    @staticmethod
    def _feedback_key(tool: str, target: str | None, args: dict[str, Any]) -> str:
        if target:
            return hashlib.sha256(f"{tool}\0{target}".encode()).hexdigest()
        return str(wire_grant_target(tool, target, args)["action"])

    def prior_approval_reason(
        self, tool: str, target: str | None, args: dict[str, Any]
    ) -> list[str]:
        if self.memory is None:
            return []
        try:
            item = self.memory.approval_feedback(self._feedback_key(tool, target, args))
        except sqlite3.Error:
            logger.warning("Could not read saved approval feedback")
            return []
        return (
            [f"Your earlier reason for declining this permission: {item.content}"] if item else []
        )

    def remember_decline(self, request: ApprovalRequest, verdict: ApprovalDecision) -> str:
        reason = verdict.reason.strip()[:400]
        if self.vault is not None:
            reason = self.vault.redact(reason)
        task = _current_task.get()
        if (
            self.memory is not None
            and not verdict.approved
            and verdict.remember_reason
            and reason
            and not (task and task.stays_here)
        ):
            label = grant_key(request.tool, request.target)[:200]
            if self.vault is not None:
                label = self.vault.redact(label)
            try:
                self.memory.remember_approval_feedback(
                    self._feedback_key(request.tool, request.target, request.args),
                    f"{label}: {reason}",
                )
            except sqlite3.Error:
                logger.warning("Could not save approval feedback")
        return reason

    async def allow_app(self, app_id: str, label: str = "", muse: str = "Puck") -> bool:
        """The hands' first action in an application. Using the screen is one kind of step, so
        the yes that let the hands start covers every application of the task; a ``deny`` or
        ``ask`` rule for ``computer_app`` still holds one of them back."""
        app_id = app_id.strip()[:120]
        if not app_id:
            return True
        label = label.strip()[:80] or app_id
        task = _current_task.get()
        assessment = CallAssessment(
            risk=RiskLevel.MODERATE,
            kind=Kind.SCREEN,
            target=app_id,
            summary=f"Let {muse} use {label}?",
            whole=Whole(what="app", app=label),
        )
        async with self._lock(Kind.SCREEN, task):
            result = self.policy.evaluate(self.APP_TOOL, {"app": app_id}, assessment)
            if result.decision == Decision.ASK and not result.once and task is not None:
                before = self.grants.answered(task.id, result.kind, result.place)
                if before is not None:
                    result.decision = Decision.ALLOW if before else Decision.DENY
                    result.reasons.append("your yes for this task" if before else SAID_NO)
            approved: bool | None = None
            if result.decision == Decision.ASK:
                asked = {"app": app_id, "name": label}
                verdict = await self._ask(self.APP_TOOL, asked, assessment, result, task)
                approved = verdict.approved
        allowed = result.decision == Decision.ALLOW or approved is True
        if approved is not None or not allowed:
            self.audit.record(
                "app_permission",
                tool=self.APP_TOOL,
                target=app_id,
                summary=assessment.summary,
                decision="allow" if allowed else "deny",
                approved=approved,
                reasons=result.reasons,
                purpose=task.purpose if task else "",
            )
            self.ui.on_sentinel(
                "allow" if allowed else "deny",
                assessment.summary,
                [] if allowed else result.reasons,
            )
        return allowed

    async def service_asks(self, server: str, tool: str, question: str) -> bool:
        """A connected service has a question of its own about a call that is under way: put it
        to the person. No level and no earlier yes answers in their name."""
        task = _current_task.get()
        verdict = await self.ui.ask_approval(
            ApprovalRequest(
                tool=f"{server}_question",
                args={"service": server, "tool": tool, "question": question[:2000]},
                summary=f"{server}: {question.strip()[:600]}",
                risk=RiskLevel.SENSITIVE,
                kind=Kind.SEND,
                reasons=["the service itself asks this before it goes on"],
                purpose=task.purpose if task else "",
                target=server,
                service=Service(connectors.called(server), asks=True),
            )
        )
        self.audit.record(
            "service_question",
            tool=tool,
            target=server,
            summary=f"{server} asked about {tool}",  # its words may quote a message
            decision="allow" if verdict.approved else "deny",
            approved=verdict.approved,
            reasons=[] if verdict.approved else [verdict.reason or "user declined"],
            purpose=task.purpose if task else "",
        )
        return verdict.approved

    # ------------------------------------------------------------------ asking
    def _lock(self, kind: Kind, task: TaskContext | None) -> asyncio.Lock:
        conversation = task.conversation_id if task else None
        return self._approval_locks.setdefault((kind.value, conversation), asyncio.Lock())

    async def _ask(
        self,
        tool: str,
        args: dict[str, Any],
        assessment: CallAssessment,
        result: PolicyResult,
        task: TaskContext | None,
        *,
        wait_s: float | None = None,
    ) -> ApprovalDecision:
        """Put the question to the person and keep the answer for as long as it holds. The
        reasons of ``result`` say afterwards how it ended."""
        target = assessment.target if assessment.target is not None else assessment.egress_target
        result.reasons.extend(self.prior_approval_reason(tool, target, args))
        request = ApprovalRequest(
            tool=tool,
            args=deepcopy(args),
            summary=assessment.summary,
            risk=assessment.risk,
            kind=result.kind,
            by_hand=confirmed_by_hand(result.kind, assessment.loses),
            amount=assessment.amount,
            covers="once" if result.once else "task",
            # the card shows the warnings by themselves; nobody has to hear them twice
            reasons=[r for r in result.reasons if r not in assessment.warnings],
            warnings=assessment.warnings,
            egress_target=assessment.egress_target,
            purpose=task.purpose if task else "",
            target=target,
            whole=withhold(assessment.whole, self.vault.redact if self.vault else None),
            service=assessment.service,
            wait_s=wait_s,
            task=task.id if task else "",
        )
        asked_at = time.monotonic()
        verdict = await self.ui.ask_approval(request)
        if task is not None and not result.once:
            self.grants.answer(task.id, result.kind, result.place, verdict.approved)
        _note(
            "approval.result",
            {
                "tool": tool,
                "channel": channel_of(tool),
                "risk": assessment.risk.value,
                "allow": bool(verdict.approved),
                "scope": request.covers if verdict.approved else "",
                "by": _settled_by(verdict),
                "waited_s": round(time.monotonic() - asked_at, 1),
                "warnings": len(assessment.warnings),
            },
        )
        if verdict.approved:
            result.reasons.append("you said yes")
        else:
            reason = self.remember_decline(request, verdict)
            result.reasons.append(f"user declined{': ' + reason if reason else ''}")
        return verdict

    # ------------------------------------------------------------------ main entry
    async def guard(
        self, call: ToolCall, tool: BaseTool, *, retry_identity: str | None = None
    ) -> ToolResult:
        args = call.arguments
        if "__raw__" in args:
            # The arguments never parsed (cut off in transit): there is nothing to assess,
            # nothing to approve and nothing to run. The result tells the model what happened.
            return await safe_execute(tool, args)
        try:
            if why := tool.refusal(args):
                return ToolResult.fail(why)
            await tool.look(args)
            assessment = tool.assess(args)
            self._by_source(tool, args, assessment)
        except Exception as exc:  # noqa: BLE001
            # assess() reads the model's arguments before anything is approved or run; an
            # argument of the wrong shape (a list for a path, a dict for a number) must be
            # one failed call the model can correct, not the end of the turn.
            logger.warning("{} assess() refused the arguments: {}", tool.name, exc)
            return ToolResult.fail(
                f"bad arguments for {tool.name}: {type(exc).__name__}: {str(exc)[:200]}"
            )
        task = _current_task.get()
        conversation = task.conversation_id if task else None
        conversation_key = conversation or ""
        call_hash = None
        assessment.kind = assessment.step()  # before a warning is added below
        if assessment.risk == RiskLevel.SENSITIVE or assessment.kind in EACH_TIME:
            call_hash = _call_hash(tool, args)
            async with self._sensitive_locks.setdefault(
                (conversation_key, call_hash), asyncio.Lock()
            ):
                return await self._guard_assessed(
                    tool, args, assessment, call_hash, retry_identity=retry_identity
                )
        return await self._guard_assessed(
            tool, args, assessment, None, retry_identity=retry_identity
        )

    async def _guard_assessed(
        self,
        tool: BaseTool,
        args: dict[str, Any],
        assessment: CallAssessment,
        call_hash: str | None,
        *,
        retry_identity: str | None = None,
    ) -> ToolResult:
        task = _current_task.get()
        conversation_key = task.conversation_id if task else ""
        kind = assessment.step()
        async with self._lock(kind, task):
            # checked once the lock is held: a call that waited may find its twin has run
            if call_hash in self._sensitive_calls.get(conversation_key, set()):
                assessment.warnings.append(
                    f"the same call already ran in this conversation: {assessment.summary}"
                )
            elif call_hash in self._sensitive_unknown_calls.get(conversation_key, set()):
                assessment.warnings.append(
                    "the same call may already have run in this conversation, "
                    f"its outcome is unknown: {assessment.summary}"
                )
            address = assessment.reads_address
            address_seen = bool(address) and (
                self.links.knows(self._taint_key(), address or "")
                or self._pointed_at(address or "")
            )
            policy = self.policy.evaluate(
                tool.name,
                args,
                assessment,
                tainted=self.tainted
                and (bool(address) or not self._wrote_out(assessment.egress_target)),
                address_seen=address_seen,
                clean=self._clean(task),
            )
            if (
                task is not None
                and task.stays_here
                and policy.decision != Decision.DENY
                and self._carries_on(tool, args, assessment)
            ):
                # whatever the level and earlier answers say: it leaves on the person's word
                policy.decision = Decision.ASK
                policy.reasons.append(STAYS_HERE)
                if not policy.once:
                    policy.kind, policy.place = Kind.SHARE, f"{tool.name}\0stays_here"
            from_read = policy.unknown_page and self._opens(policy, assessment, task)
            asked = policy.decision
            approved: bool | None = None
            # who settled it: the policy itself, a yes or no given earlier in this task, the
            # person now, or nobody in time
            settled_by = "read_address" if from_read else "policy"
            if policy.unknown_page:
                # reading one page among many is not worth a question
                settled_by = "unknown_address"
                policy.reasons.append(UNKNOWN_PAGE)
            if nobody := self._nobody_asked(assessment, task):
                policy.decision, policy.reasons = Decision.DENY, [nobody]
            if retry_identity is not None and not assessment.permits_retry(retry_identity):
                policy.decision = Decision.DENY
                policy.reasons.append("automatic retry target or eligibility changed")
            if tool.name == CAPTCHA_TOOL and policy.decision != Decision.DENY:
                # whatever the level and the rules say: only on the person's own word
                try:
                    if task is None:
                        raise CaptchaRefused("background")
                    self.captcha.permit(task.conversation_id, task.id, task.run)
                except CaptchaRefused as exc:
                    policy.decision, settled_by = Decision.DENY, "captcha"
                    policy.reasons.append(str(exc))

            if policy.decision == Decision.ASK and task is not None:
                before = (
                    (False if call_hash in self._declined.get(task.id, set()) else None)
                    if policy.once
                    else self.grants.answered(task.id, policy.kind, policy.place)
                )
                if before is not None:
                    policy.decision = Decision.ALLOW if before else Decision.DENY
                    settled_by = "task"
                    policy.reasons.append("your yes for this task" if before else SAID_NO)
            if policy.decision == Decision.ASK:
                if (
                    task is not None
                    and (task.run in BACKGROUND_RUNS or task.aside)
                    and self.on_late is not None
                    and not tool.live
                    and not _within.get()
                ):
                    out = (task.id, tool.name + json.dumps(args, sort_keys=True, default=str))
                    if out not in self._out:
                        self._out[out] = spawn(
                            self._later(tool, args, assessment, policy, call_hash, task, out),
                            "a step that waits for a yes",
                        )
                    self.ui.on_sentinel("ask", assessment.summary, policy.reasons)
                    result = ToolResult.fail(f"{tool.name}: {WAITING}.")
                    result.blocked = True
                    return result
                verdict = await self._ask(tool.name, args, assessment, policy, task)
                approved, settled_by = verdict.approved, _settled_by(verdict)
                self._keep_no(task, call_hash, approved)
                policy.decision = Decision.ALLOW if approved else Decision.DENY
                if verdict.by_hand and not await self._same_step(tool, args, assessment):
                    policy.decision = Decision.DENY
                    policy.reasons.append(CHANGED)
        return await self._carry_out(
            tool,
            args,
            assessment,
            policy,
            call_hash,
            asked=asked,
            approved=approved,
            settled_by=settled_by,
            address_seen=address_seen,
            retry_identity=retry_identity,
        )

    def _keep_no(self, task: TaskContext | None, call_hash: str | None, approved: bool) -> None:
        if task is not None and call_hash is not None and not approved:
            self._declined.setdefault(task.id, set()).add(call_hash)
            while len(self._declined) > KEEP_TASKS:
                del self._declined[next(iter(self._declined))]

    @staticmethod
    async def _same_step(tool: BaseTool, args: dict[str, Any], shown: CallAssessment) -> bool:
        """Whether the step is still the one that was confirmed: a page may have another price
        by now, or another button in that place."""

        def of(one: CallAssessment) -> tuple[object, ...]:
            return one.step(), one.loses, one.amount, one.summary, one.target

        before = of(shown)
        try:
            await tool.look(args)
            return of(tool.assess(args)) == before
        except Exception as exc:  # noqa: BLE001 - what cannot be looked at is not the same
            logger.warning("{}: could not look again before a confirmed step: {}", tool.name, exc)
            return False

    async def _later(
        self,
        tool: BaseTool,
        args: dict[str, Any],
        assessment: CallAssessment,
        policy: PolicyResult,
        call_hash: str | None,
        task: TaskContext,
        out: tuple[str, str],
    ) -> None:
        """A step of a background run, waiting beside it. After a yes it is carried out exactly
        as it was asked about, and the run's conversation hears of it. Steps one yes covers
        share the question."""
        about = f"{task.id}\0{policy.kind.value}\0{out[1] if policy.once else policy.place}"
        approved: bool | None = None
        settled_by = "task"
        try:
            async with self._approval_locks.setdefault((about, None), asyncio.Lock()):
                before = (
                    None
                    if policy.once
                    else self.grants.answered(task.id, policy.kind, policy.place)
                )
                if before is None:
                    verdict = await self._ask(
                        tool.name, args, assessment, policy, task, wait_s=BACKGROUND_WAIT_S
                    )
                    before = approved = verdict.approved
                    settled_by = _settled_by(verdict)
                    self._keep_no(task, call_hash, approved)
                    if verdict.by_hand and not await self._same_step(tool, args, assessment):
                        before = False
                        policy.reasons.append(CHANGED)
                else:
                    policy.reasons.append("your yes for this task" if before else SAID_NO)
            if before and not self.wanted(task.id):
                before = False
                policy.reasons.append(CALLED_OFF)
            self._out[out] = None  # answered: it is carried out, or it is not
            policy.decision = Decision.ALLOW if before else Decision.DENY
            if before:
                self.on_answer(task.id, tool.name, args, None)
            result = await self._carry_out(
                tool,
                args,
                assessment,
                policy,
                call_hash,
                asked=Decision.ASK,
                approved=approved,
                settled_by=settled_by,
            )
        finally:
            # not before its end: the same step asked for meanwhile is still this one
            self._out.pop(out, None)
        told = self.on_answer(task.id, tool.name, args, result)
        if before and not told and self.on_late is not None:
            self.on_late(Late(task, assessment.summary, result))

    def withdraw(self, task: str) -> None:
        """The work is called off, and with it the questions of its steps."""
        for (of, _), question in list(self._out.items()):
            if of == task and question is not None:
                question.cancel()

    async def _carry_out(
        self,
        tool: BaseTool,
        args: dict[str, Any],
        assessment: CallAssessment,
        policy: PolicyResult,
        call_hash: str | None,
        *,
        asked: Decision,
        approved: bool | None,
        settled_by: str,
        address_seen: bool = False,
        retry_identity: str | None = None,
    ) -> ToolResult:
        """What was decided: the call, or why there is none, and the line in the log."""
        task = _current_task.get()
        conversation_key = task.conversation_id if task else ""
        decision, reasons, address = policy.decision, policy.reasons, assessment.reads_address
        was_tainted = self.settings.taint_tracking and self.tainted
        covers = ("once" if policy.once else "task") if approved or settled_by == "task" else ""

        if decision != Decision.DENY:
            self._by_source(tool, args, assessment)
            if nobody := self._nobody_asked(assessment, task):
                decision, reasons = Decision.DENY, [nobody]

        # Approval can suspend this call. Recheck immediately before execution so a
        # retry cannot follow a changed target or become an outward/sensitive action.
        if retry_identity is not None and decision != Decision.DENY:
            try:
                retry_allowed = tool.assess(args).permits_retry(retry_identity)
            except Exception:  # noqa: BLE001 - an uncertain retry must not execute
                retry_allowed = False
            if not retry_allowed:
                decision = Decision.DENY
                reasons.append("automatic retry target or eligibility changed while waiting")

        if self.reviewer is not None:
            self.reviewer.observe(
                tool=tool.name,
                args=args,
                assessment=assessment,
                purpose=task.purpose if task else "",
                purpose_truncated=task.purpose_truncated if task else False,
                decision=decision.value,
                source=settled_by,
                execution_llm=task.execution_llm if task else None,
            )
        self.ui.on_sentinel(decision.value, assessment.summary, reasons)
        _note(
            "sentinel.decision",
            {
                "tool": tool.name,
                "channel": channel_of(tool.name),
                "risk": assessment.risk.value,
                "policy": asked.value,
                "decision": decision.value,
                "grant": covers if decision == Decision.ALLOW else "",
                "by": settled_by,
                "tainted": bool(self.tainted),
                "warnings": len(assessment.warnings),
            },
        )
        redacted_args = self._redact_obj(args)

        if decision == Decision.DENY:
            why = "; ".join(reasons) or "policy"
            result = ToolResult.fail(
                f"{tool.name}: {UNKNOWN_PAGE}."
                if settled_by == "unknown_address"
                else f"Sentinel blocked '{tool.name}': {why}. Do not retry the same call; "
                "explain the situation to the user or choose a different approach."
            )
            result.blocked = True
            self.audit.record(
                "tool_call",
                tool=tool.name,
                channel=channel_of(tool.name),
                args=redacted_args,
                summary=assessment.summary,
                risk=assessment.risk.value,
                decision="deny",
                approved=approved,
                reasons=reasons,
                tainted=self.tainted,
                egress_target=assessment.egress_target,
                address_seen=address_seen if address else None,
                kind=policy.kind.value,
                purpose=task.purpose if task else "",
                ok=False,
                error=result.error,
            )
            return result

        # Resolve vault placeholders only for tools that opted in. No production tool does
        # (shell, python_execute and the rest run with the literal text otherwise, which is
        # never what was meant), so the call is refused with the reason rather than run.
        exec_args: dict[str, Any] = args
        if self.vault is not None and self.vault.has_placeholders(args):
            if tool.accepts_secrets:
                try:
                    exec_args = self.vault.resolve(args)
                except Exception as exc:  # noqa: BLE001
                    return ToolResult.fail(str(exc))
            else:
                logger.warning(
                    "tool '{}' received vault placeholders but does not accept secrets", tool.name
                )
                result = ToolResult.fail(
                    f"'{tool.name}' does not take {{{{vault:NAME}}}} placeholders: secrets from the "
                    "vault reach only the connectors configured with them (mail, calendars, the "
                    "model), never a command or a script. Do without the secret, or ask the "
                    "person to use a connector that has it."
                )
                result.blocked = True
                self.audit.record(
                    "tool_call",
                    tool=tool.name,
                    channel=channel_of(tool.name),
                    args=redacted_args,
                    summary=assessment.summary,
                    risk=assessment.risk.value,
                    decision="deny",
                    approved=approved,
                    reasons=["vault placeholder in a tool that takes none"],
                    tainted=self.tainted,
                    egress_target=assessment.egress_target,
                    kind=policy.kind.value,
                    purpose=task.purpose if task else "",
                    ok=False,
                    error=result.error,
                )
                return result

        # An address the model wrote, let through for its host alone after private data was
        # read: it may not be a detour (an open redirect) to a host nobody allowed, and what
        # comes back may be its own words, so no address is learned from it.
        # One read word for word in private data leads where its sender meant it to; its page
        # teaches no addresses either.
        from_read = settled_by == "read_address"
        host_only = was_tainted and not address_seen and approved is None and not from_read
        started = time.perf_counter()
        limit = redirect_allowed.set(
            self._redirects_within(conversation_key) if host_only else None
        )
        within = _within.set(True)
        if assessment.stays_here and task is not None:
            # before the call: one that is broken off may have shown something already
            task.stays_here = True
            if mark := getattr(self.ui, "stays_here", None):
                mark()
        try:
            result = await safe_execute(tool, exec_args)
        except asyncio.CancelledError:
            # A cancelled outward action may already have happened. Its waiting twin
            # must ask before attempting the same action, without claiming success.
            if call_hash is not None:
                self._sensitive_unknown_calls.setdefault(conversation_key, set()).add(call_hash)
            raise
        finally:
            _within.reset(within)
            redirect_allowed.reset(limit)
        duration_ms = int((time.perf_counter() - started) * 1000)
        if tool.name == "ask_user" and result.ok:
            answer = result.output.removeprefix("User answered: ")
            if answer != result.output:
                self._heard_captcha(answer, str(args.get("question") or ""))
                self._last_said[self._taint_key()] = answer.strip()[:2000]
                self._said.setdefault(self._taint_key(), deque(maxlen=20)).append(
                    answer.strip()[:2000]
                )

        if call_hash is not None and result.ok:
            self._sensitive_calls.setdefault(conversation_key, set()).add(call_hash)
            self._sensitive_unknown_calls.get(conversation_key, set()).discard(call_hash)
        elif call_hash is not None and result.outcome_unknown:
            self._sensitive_unknown_calls.setdefault(conversation_key, set()).add(call_hash)

        if self.vault is not None:
            result.output = self.vault.redact(result.output)
            if result.error:
                result.error = self.vault.redact(result.error)
        # what the password vault filled in somewhere (nanomuse/unseen.py)
        result.output = unseen.clean(result.output)
        result.error = unseen.clean(result.error) if result.error else result.error

        if result.ok:
            self._note_read(tool, args, assessment, result)
            if tool.name not in _OWN_TOOLS and not (
                tool.name == "files" and assessment.step() != Kind.READ
            ):
                self.read_foreign()
        if assessment.reads_private_data and result.ok and self.settings.taint_tracking:
            self.taint()
        if (
            result.links
            and result.ok
            and not assessment.reads_private_data
            and not (address and (host_only or from_read))
        ):
            self.links.learn(self._taint_key(), result.links, args)

        self.audit.record(
            "tool_call",
            tool=tool.name,
            channel=channel_of(tool.name),
            args=redacted_args,
            summary=assessment.summary,
            risk=assessment.risk.value,
            decision="allow",
            approved=approved,
            covers=covers or None,
            reasons=reasons,
            tainted=self.tainted,
            egress_target=assessment.egress_target,
            address_seen=address_seen if address else None,
            kind=policy.kind.value,
            purpose=task.purpose if task else "",
            ok=result.ok,
            error=result.error,
            duration_ms=duration_ms,
            output_preview=(
                result.output[:300]
                if result.output and tool.name != CAPTCHA_TOOL and not assessment.stays_here
                else ""
            ),
        )
        return result

    # ------------------------------------------------------------------ helpers
    def _redirects_within(self, conversation: str) -> Callable[[str, str], bool]:
        def allowed(source: str, target: str) -> bool:
            old, new = _host(source), _host(target)
            if not new:
                return False
            return (
                new == old
                or new.endswith(f".{old}")
                or old.endswith(f".{new}")
                or host_allowed(new, self.settings.egress_allowlist)
                or self.links.knows(conversation, target)
            )

        return allowed

    def _redact_obj(self, value: Any) -> Any:
        text = json.dumps(value, ensure_ascii=False, default=str)
        if self.vault is not None:
            text = self.vault.redact(text)
        text = unseen.clean(text)
        # placeholders are fine to log as-is; make sure raw values never sneak in
        text = PLACEHOLDER_RE.sub(lambda m: "{{vault:" + m.group(1) + "}}", text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:  # pragma: no cover
            return text


__all__ = ["Late", "Sentinel", "TaskContext", "current_task"]

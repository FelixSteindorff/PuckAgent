"""Triggers (create / list / cancel): work that starts when something happens."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nanomuse.prompts import watch_text
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools.base import BaseTool, CallAssessment
from nanomuse.triggers.store import TriggerStore


class Triggers(BaseTool):
    name: str = "triggers"
    description: str = (
        "Do something whenever an event happens, on the user's behalf, the other half of "
        "`reminders`, which fire at a time. Kinds: kind=`mail`, a new mail whose sender or "
        "subject contains every word of `match` arrives (empty match: any mail); kind=`event`, "
        "a calendar event whose title or place contains every word of `match` is `lead_minutes` "
        "(default 30) from starting; kind=`watch`, any new mail and any event added, moved, "
        "called off or deleted, and what the user's iPhone tells by itself, as it happens (`match` narrows it; without `text` a sensible "
        "standing instruction is used: tell the user only what matters); kind=`hook`, a program calls the trigger's webhook URL "
        "(`match` is just a name for it; the URL with its key is in the result and in the app); "
        "kind=`device`, a device of the account comes online, its name or kind containing every "
        "word of `match` (empty: any device; this computer does not announce itself); kind=`phone`, "
        "a shortcut on the user's iPhone tells something with every word of `match` in it (they "
        "add the action *Tell Puck* to it there); kind=`arrive` and kind=`leave`, the iPhone comes "
        "to or leaves a place with a name, `match` is that name (empty: each of them; `phone_data` "
        "location `places` lists them, `remember` adds the one the iPhone is at). "
        "`text` is the standing instruction: what to do each time, in the user's words; when it "
        "fires you get the mail, event, arrival or request as context and you do that work. "
        "Actions: `create` (kind, text, match, lead_minutes), `list`, `cancel` (trigger_id). "
        "Mail triggers need the email connector, event triggers the calendar connector, device "
        "triggers this computer being on the hub. The app lists them "
        "with the repeating reminders as routines, under Tasks: call it a routine when you speak of it."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["create", "list", "cancel"]},
            "kind": {
                "type": "string",
                "enum": ["mail", "event", "watch", "hook", "device", "phone", "arrive", "leave"],
            },
            "match": {
                "type": "string",
                "description": (
                    "Words that must all appear in the sender/subject (mail), title/place "
                    "(event) or the device's name and kind (device); a name for a hook. Empty "
                    "matches everything."
                ),
            },
            "text": {"type": "string", "description": "What to do when it fires."},
            "lead_minutes": {
                "type": "integer",
                "minimum": 0,
                "maximum": 1440,
                "description": "event: how long before the start (default 30).",
            },
            "trigger_id": {"type": "string"},
        },
        "required": ["action"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    store: TriggerStore
    # which chat a new trigger reports to (the server sets this; the CLI has one chat)
    thread_of: Callable[[], str] = lambda: "main"
    # the server hooks this to tell the app and to start watching the inbox right away
    on_change: Callable[[], None] | None = None
    # the app's URL, so a new hook can be shown with its address ("" in the CLI)
    base_url: str = ""
    # the instruction of a `watch` trigger that was given none
    watch_text: Callable[[], str] = lambda: watch_text("en")
    # which kinds have their connector: {"mail": bool, "event": bool, "device": bool}
    available: Callable[[], dict[str, bool]] = lambda: {
        "mail": True,
        "event": True,
        "watch": True,
        "hook": True,
        "device": True,
        "phone": True,
        "arrive": True,
        "leave": True,
    }

    # the sources a kind waits for that may be read only when the user asks (nanomuse/sources.py)
    rests: Callable[[str], list[str]] = lambda _kind: []

    def _resting(self, kind: str) -> str:
        if not (off := self.rests(kind)):
            return ""
        return (
            f"\nIt does not hear of {' and '.join(off)} for now: the user set that to be read only "
            "on request, or switched it off, under Sources in the settings. Tell them."
        )

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        action = str(args.get("action") or "?")
        if action == "create":
            # a trigger is standing work: the model acts on it later, in a thread nobody
            # may be watching, so creating one changes state (strict mode asks)
            a.risk = RiskLevel.MODERATE
            detail = f"{args.get('kind') or '?'} “{args.get('match') or '*'}”: {str(args.get('text') or '')[:60]}"
        elif action == "cancel":
            # and taking one away is a change too: the standing work stops happening
            a.risk = RiskLevel.MODERATE
            detail = str(args.get("trigger_id") or "")
        else:
            detail = ""
        a.summary = f"triggers {action}" + (f": {detail}" if detail else "")
        return a

    async def execute(
        self,
        action: str = "",
        kind: str | None = None,
        match: str | None = None,
        text: str | None = None,
        lead_minutes: int | None = None,
        trigger_id: str | None = None,
        **_: Any,
    ) -> ToolResult:
        try:
            if action == "create":
                if kind == "watch" and not text:
                    text = self.watch_text()
                if not text:
                    return ToolResult.fail("`text` is required")
                if not kind:
                    return ToolResult.fail(
                        "`kind` is required: mail, event, watch, hook, device, phone, arrive or leave"
                    )
                have = self.available()
                if kind == "mail" and not have.get("mail", False):
                    return ToolResult.fail(
                        "the email connector is not set up; the user connects a mailbox under Connections first"
                    )
                if kind == "event" and not have.get("event", False):
                    return ToolResult.fail(
                        "the calendar connector is not set up; the user adds a calendar under Connections first"
                    )
                if kind == "watch":
                    if not have.get("watch", False):
                        return ToolResult.fail(
                            "neither a mailbox, a calendar nor an iPhone is connected; the user "
                            "connects one first"
                        )
                    if any(t.match == (match or "").strip() for t in self.store.standing("watch")):
                        return ToolResult.fail("this is there already, perhaps paused; see `list`")
                if kind == "device" and not have.get("device", False):
                    return ToolResult.fail(
                        "this computer is not on the hub, so no device can be watched; "
                        "the user joins the hub under Devices first"
                    )
                if kind in ("phone", "arrive", "leave") and not have.get("phone", False):
                    return ToolResult.fail(
                        "no iPhone is signed in to this server; the user signs in there first"
                    )
                item = self.store.create(
                    kind,
                    text,
                    match=match or "",
                    lead_minutes=30 if lead_minutes is None else lead_minutes,
                    thread=self.thread_of(),
                )
                self._changed()
                out = f"Trigger set.\n{item.render()}"
                if item.kind == "hook":
                    # the key stays out of the conversation (it would sit in the transcript,
                    # the logs and whatever the model repeats): the person copies the full
                    # address, key included, from the app
                    out += (
                        f"\nWebhook: POST {self.base_url}/api/hooks/{item.id} with any body, "
                        "and the hook's key (as `?key=` or the `X-Hook-Key` header). The key is "
                        "not shown here: the user copies the full address from the app under "
                        "Tasks, Routines."
                    )
                elif item.kind == "event":
                    out += (
                        "\nChecked every half minute; a matching event that is already inside "
                        "the lead window fires on the next check, so do not do that work here."
                    )
                elif item.kind == "device":
                    out += (
                        "\nIt fires when a device of the account comes online: once per "
                        "arrival, with the device's name as context. The devices already online "
                        "when the app started do not fire."
                    )
                elif item.kind in ("phone", "arrive", "leave"):
                    out += "\nIt fires when the iPhone tells it, and not for what comes late."
                elif item.kind == "watch":
                    out += (
                        "\nIt fires within about a minute of a mail or a change, with what came "
                        "in together as one run; what is there already is not replayed."
                    )
                else:
                    out += (
                        "\nNew mail is noticed at once, or within a few minutes where the mail server cannot "
                        "announce it; mail that "
                        "arrived before now is not replayed."
                    )
                return ToolResult(output=out + self._resting(item.kind))
            if action == "list":
                items = self.store.standing()
                if not items:
                    return ToolResult(output="No triggers.")
                return ToolResult(
                    output="\n".join(i.render() + self._resting(i.kind) for i in items)
                )
            if action == "cancel":
                if not trigger_id:
                    return ToolResult.fail("`trigger_id` is required")
                cancelled = self.store.cancel(trigger_id)
                if cancelled is None:
                    return ToolResult.fail(f"no active trigger {trigger_id}")
                self._changed()
                return ToolResult(output=f"Cancelled.\n{cancelled.render()}")
            return ToolResult.fail(f"unknown action {action!r}")
        except ValueError as exc:
            return ToolResult.fail(str(exc))

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

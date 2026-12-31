"""What Puck can do on a call and nowhere else (nanomuse/server/calls.py)."""

from __future__ import annotations

from typing import Any, Literal

from nanomuse.schema import ToolResult
from nanomuse.tools.base import BaseTool, CallAssessment


class InBackground(BaseTool):
    name: str = "in_background"
    on_call: Literal["too", "only", "never"] = "only"
    description: str = (
        "Hand over a piece of work that takes longer. It goes on in a chat of its own while you "
        "keep talking; this returns at once, and the person hears on the call when it is done. "
        "Do not wait for it and do not guess its result."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A few words, in the person's language."},
            "task": {
                "type": "string",
                "description": "All that is needed to do it. This conversation is not seen there.",
            },
        },
        "required": ["title", "task"],
    }
    calls: Any  # nanomuse.server.calls.Calls

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(risk=self.risk, summary=f"in the background: {args.get('title')}")

    async def execute(self, title: str = "", task: str = "", **_: Any) -> ToolResult:
        if not task.strip():
            return ToolResult.fail("task is empty")
        try:
            self.calls.in_background(title.strip()[:80], task.strip())
        except ValueError as exc:
            return ToolResult.fail(str(exc))
        return ToolResult(output="It has begun. Tell the person in a few words and go on.")


class WaitingStep(BaseTool):
    name: str = "waiting_step"
    on_call: Literal["too", "only", "never"] = "only"
    description: str = (
        "The step that waits for the person's yes: `read` all of it out and ask again, or `withdraw` it "
        "because they do not want it, or want it different. You cannot say yes for them."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": ["read", "withdraw"]}},
        "required": ["action"],
    }
    calls: Any

    async def execute(self, action: str = "", **_: Any) -> ToolResult:
        if action not in ("read", "withdraw"):
            return ToolResult.fail("action is `read` or `withdraw`")
        if not self.calls.waiting_step(action):
            return ToolResult.fail("nothing is waiting for a yes")
        return ToolResult(
            output="It is read out as soon as you are silent. Say nothing about it yourself."
            if action == "read"
            else "Withdrawn; it was not done."
        )


__all__ = ["InBackground", "WaitingStep"]

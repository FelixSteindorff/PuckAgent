"""Control tools: finish the task / ask the human."""

from __future__ import annotations

from typing import Any

from nanomuse.agent.ask import LONGEST, MOST, Ask
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools.base import BaseTool
from nanomuse.ui import UI

# what a run without a summary ends with
NO_SUMMARY = "Task finished with status: success"


class Terminate(BaseTool):
    name: str = "terminate"
    description: str = (
        "Finish the current task. Call this when the request is fully handled (status=success) "
        "or when you cannot make progress (status=failure). Put your final answer / summary for "
        "the user in `summary`."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": ["success", "failure"]},
            "summary": {"type": "string", "description": "Final message for the user."},
        },
        "required": ["status", "summary"],
    }
    risk: RiskLevel = RiskLevel.SAFE

    async def execute(self, status: str = "success", summary: str = "", **_: Any) -> ToolResult:
        if not (summary or "").strip():
            summary = f"Task finished with status: {status}"
        return ToolResult(output=summary, stop=True)


class AskUser(BaseTool):
    name: str = "ask_user"
    description: str = (
        "Ask the user a question you need answered to go on: the request is ambiguous, a decision "
        "is theirs, or something is missing (never guess credentials, addresses, amounts or "
        "dates). It ends your turn; the answer is their next message, perhaps days later. When "
        "the likely answers are few, offer them as `options`, which the user can tap; they can "
        "always answer in their own words instead."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "options": {
                "type": "array",
                "items": {"type": "string", "maxLength": LONGEST},
                "minItems": 2,
                "maxItems": MOST,
                "description": "Short answers to choose from.",
            },
        },
        "required": ["question"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    ui: Any = None  # UI protocol instance

    async def execute(self, question: str = "", options: Any = None, **_: Any) -> ToolResult:
        if self.ui is None:
            return ToolResult.fail("no UI available to ask the user")
        ui: UI = self.ui
        try:
            answer = await ui.ask_user(Ask.of(question, options))
        except ValueError as exc:
            return ToolResult.fail(str(exc))
        if isinstance(answer, ToolResult):
            return answer  # the question stands in a chat
        if answer is None or not str(answer).strip():
            return ToolResult(output="(the user did not answer)")
        return ToolResult(output=f"User answered: {answer}")


__all__ = ["AskUser", "Terminate"]

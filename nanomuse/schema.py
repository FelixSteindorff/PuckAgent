"""Core data structures shared across the agent, LLM providers and tools."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

# Shared by the timeline and sync without importing the server application.
MAIN_THREAD = "main"


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Role(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class AgentState(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    FINISHED = "finished"
    ERROR = "error"


class RiskLevel(str, Enum):
    """How dangerous a tool is when it runs unattended.

    * ``safe``      – read-only, local, no side effects worth mentioning.
    * ``moderate``  – has side effects, but reversible / low blast radius (write a
      file in the workspace, fetch a public web page).
    * ``sensitive`` – irreversible or externally visible (send an email, make a
      purchase, run an arbitrary shell command).
    """

    SAFE = "safe"
    MODERATE = "moderate"
    SENSITIVE = "sensitive"

    @property
    def rank(self) -> int:
        return {"safe": 0, "moderate": 1, "sensitive": 2}[self.value]


def new_id(prefix: str = "call") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


# Every tool call may carry the words for the person watching — what this step does, in
# their language ("打开携程网站") — under this key. It is shown under the avatar while the
# tool runs and never reaches the tool itself.
STEP_KEY = "step"


class Function(BaseModel):
    name: str
    arguments: str = "{}"

    def parsed_arguments(self) -> dict[str, Any]:
        """The arguments for the tool: the model's JSON, without the ``step`` words."""
        if not self.arguments or not self.arguments.strip():
            return {}
        try:
            data = json.loads(self.arguments)
        except json.JSONDecodeError:
            return {"__raw__": self.arguments}
        if not isinstance(data, dict):
            return {"value": data}
        data.pop(STEP_KEY, None)
        return data

    def step(self) -> str:
        """The words for the person — the ``step`` the model wrote, or nothing."""
        try:
            data = json.loads(self.arguments) if self.arguments.strip() else {}
        except json.JSONDecodeError:
            return ""
        words = data.get(STEP_KEY) if isinstance(data, dict) else None
        return " ".join(str(words).split())[:80] if isinstance(words, str) else ""

    def wire_arguments(self) -> str:
        """The arguments as a provider will accept them: a JSON object string.

        A call whose arguments never parsed (a gateway cut them off mid-string) stays
        in the history as ``{}`` — strict endpoints (Ollama) reject the whole request
        otherwise, and the tool result right after it already says the call failed.
        """
        parsed = self.parsed_arguments()
        if "__raw__" in parsed or not self.arguments.strip():
            return "{}"
        return self.arguments


class ToolCall(BaseModel):
    id: str = Field(default_factory=new_id)
    type: Literal["function"] = "function"
    function: Function

    @property
    def name(self) -> str:
        return self.function.name

    @property
    def arguments(self) -> dict[str, Any]:
        return self.function.parsed_arguments()

    @property
    def step(self) -> str:
        """What this step does, in the model's words for the person ("" when it said nothing)."""
        return self.function.step()


class Message(BaseModel):
    role: Role
    content: str | None = None
    name: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    reasoning: str | None = None
    # Pictures attached to a user message: absolute paths of image files in the workspace.
    # Providers send them as image content when the model can take images (llm.vision).
    images: list[str] | None = None
    # Free-form metadata that never reaches the model (timestamps, step ids...)
    meta: dict[str, Any] = Field(default_factory=dict)

    # ------------------------------------------------------------------ factories
    @classmethod
    def system(cls, content: str) -> Message:
        return cls(role=Role.SYSTEM, content=content)

    @classmethod
    def user(cls, content: str, images: list[str] | None = None) -> Message:
        return cls(role=Role.USER, content=content, images=images or None)

    @classmethod
    def assistant(
        cls,
        content: str | None = None,
        tool_calls: list[ToolCall] | None = None,
        reasoning: str | None = None,
    ) -> Message:
        return cls(role=Role.ASSISTANT, content=content, tool_calls=tool_calls, reasoning=reasoning)

    @classmethod
    def tool(cls, content: str, tool_call_id: str, name: str | None = None) -> Message:
        return cls(role=Role.TOOL, content=content, tool_call_id=tool_call_id, name=name)

    # ------------------------------------------------------------------ export
    def to_openai(self, include_reasoning: bool = False) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": self.role.value}
        if self.role == Role.TOOL:
            msg["tool_call_id"] = self.tool_call_id
            msg["content"] = self.content or ""
            if self.name:
                msg["name"] = self.name
            return msg
        msg["content"] = self.content if self.content is not None else ""
        if self.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.wire_arguments(),
                    },
                }
                for tc in self.tool_calls
            ]
        if include_reasoning and self.reasoning and self.role == Role.ASSISTANT:
            msg["reasoning_content"] = self.reasoning
        return msg


class LLMResponse(BaseModel):
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    reasoning: str | None = None
    finish_reason: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    model: str | None = None
    # the id nanoMuse Cloud gave the turn it kept (``cloud``), or the id this runtime sent
    # the turn up under from the person's own key (``own``); "" when neither
    request_id: str = ""
    turn_source: str = ""

    def to_message(self) -> Message:
        return Message.assistant(
            content=self.content, tool_calls=self.tool_calls or None, reasoning=self.reasoning
        )


class Whole(BaseModel):
    """What a yes to a step agrees to, stated by the tool that would take the step. Only a step
    that has one, with nothing ``unshown``, can be allowed on a notification
    (nanomuse/server/ask_note.py). A tool that cannot say all of it leaves it away."""

    what: Literal["mail", "message", "app"]
    to: list[str] = Field(default_factory=list)
    cc: list[str] = Field(default_factory=list)
    bcc: list[str] = Field(default_factory=list)
    sender: str = ""
    account: str = ""
    subject: str = ""
    text: str = ""
    #: the names of what is attached, and each attachment as the call has it
    files: list[str] = Field(default_factory=list)
    attached: list[str] = Field(default_factory=list)
    #: where answers go, when that is not the sender
    answers: str = ""
    #: it answers an earlier mail
    before: bool = False
    #: the connected service it goes out through; "" for Puck's own mailbox
    service: str = ""
    #: the messenger a message goes by, when the service speaks for several
    via: str = ""
    #: a message that may have gone out before, which the person wants sent all the same
    again: bool = False
    app: str = ""
    #: what the call has beside the fields above, by the name it has there; the app shows it
    rest: dict[str, str] = Field(default_factory=dict)
    #: the tool adds something of its own, such as the mail it forwards
    adds: bool = False
    #: a notification cannot say all of it
    unshown: bool = False
    #: a password or a code may be in the "text", or in the rest too ("all")
    secret: Literal["", "text", "all"] = ""


class ToolResult(BaseModel):
    """What a tool hands back to the agent."""

    output: str = ""
    error: str | None = None
    # Text shown to the human but not to the model (e.g. "saved screenshot to ...").
    system: str | None = None
    # Set by control tools (terminate) to stop the loop.
    stop: bool = False
    # Set by Sentinel when a call is denied or refused before execution.
    blocked: bool = False
    # The call failed, but it may have taken effect: nobody saw how it ended. The Sentinel then
    # says so before the same call is made again.
    outcome_unknown: bool = False
    # Pictures that go with the output (absolute paths in the workspace): a phone screenshot.
    # The agent shows them to the model when it takes images; the text stands alone otherwise.
    images: list[str] | None = None
    # Web addresses this result names, when it comes from a public source (a search, a public
    # page): the Sentinel remembers them, so opening one later does not ask. Never for the model.
    links: list[str] | None = Field(default=None, exclude=True)

    @property
    def ok(self) -> bool:
        return self.error is None

    def for_model(self, max_chars: int = 20_000) -> str:
        text = f"Error: {self.error}" if self.error else (self.output or "(no output)")
        if len(text) > max_chars:
            head = text[: max_chars // 2]
            tail = text[-max_chars // 2 :]
            text = f"{head}\n\n... [truncated {len(text) - max_chars} chars] ...\n\n{tail}"
        return text

    @classmethod
    def fail(cls, error: str) -> ToolResult:
        return cls(error=error)


class Attachment(BaseModel):
    """A file the user attached to a message — in the workspace, under ``attachments/``."""

    path: str  # workspace-relative, forward slashes
    name: str
    size: int = 0
    kind: str = "other"  # image | pdf | text | data | audio | other
    mime: str = ""

    @staticmethod
    def kind_of(name: str) -> str:
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext in ("png", "jpg", "jpeg", "gif", "webp"):
            return "image"
        if ext == "pdf":
            return "pdf"
        if ext in ("wav", "mp3", "m4a", "aac", "ogg", "oga", "opus", "flac", "weba"):
            return "audio"
        if ext in ("csv", "tsv", "json", "xlsx", "xls"):
            return "data"
        if ext in (
            "txt",
            "md",
            "markdown",
            "log",
            "rtf",
            "html",
            "htm",
            "xml",
            "yaml",
            "yml",
            "toml",
            "py",
            "js",
            "ts",
            "sh",
            "ics",
            "vcf",
        ):
            return "text"
        return "other"

    def describe(self) -> str:
        size = self.size
        human = (
            f"{size} B"
            if size < 1024
            else f"{size / 1024:.0f} KB"
            if size < 1024 * 1024
            else f"{size / (1024 * 1024):.1f} MB"
        )
        what = {
            "image": "image",
            "pdf": "PDF",
            "data": "data file",
            "text": "text file",
            "audio": "sound file",
        }.get(self.kind, self.mime or "file")
        return f"{what}, {human}"


__all__ = [
    "AgentState",
    "Attachment",
    "Function",
    "LLMResponse",
    "Message",
    "RiskLevel",
    "Role",
    "ToolCall",
    "ToolResult",
    "new_id",
]

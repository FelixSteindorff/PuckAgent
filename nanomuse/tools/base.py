"""Tool base classes.

Every capability the agent has is a :class:`BaseTool`. Besides the JSON schema
the model sees, a tool declares *how dangerous it is* so the Sentinel can decide
whether to run it, ask the user, or refuse:

* ``risk`` – static default risk level (see :class:`~nanomuse.schema.RiskLevel`)
* ``reads_private_data`` – executing it exposes the user's private data to the
  model (emails, files, memories). Once that happened the session is *tainted*.
* ``egress`` – it can send data out of the machine (network, email...).
* ``accepts_secrets`` – ``{{vault:NAME}}`` placeholders in its arguments are
  resolved to real secrets right before execution (the model never sees them).

Tools may refine these per call by overriding :meth:`assess`.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nanomuse.logger import logger
from nanomuse.permissions import EACH_TIME, Kind
from nanomuse.plain_step import Service
from nanomuse.schema import STEP_KEY, RiskLevel, ToolResult, Whole

if TYPE_CHECKING:
    from nanomuse.sources import Sources


class CallAssessment(BaseModel):
    """Per-call risk assessment handed to the Sentinel."""

    risk: RiskLevel = RiskLevel.SAFE
    # What kind of step this is, which is what the levels go by (nanomuse/permissions.py);
    # unset, it follows from the risk (:meth:`step`).
    kind: Kind | None = None
    # Known to delete for good something in an account or on a device of the person's, by what
    # the page, the screen, the service or the command says, not by what the model says.
    loses: bool = False
    # For a purchase: the sum the page or the screen names, "" when it names none.
    amount: str = ""
    reads_private_data: bool = False
    egress: bool = False
    # Network destination (hostname) if known, e.g. "example.com". ``None`` with
    # ``egress=True`` means "unknown destination" (shell, python...).
    egress_target: str | None = None
    # The destination was set by the owner in the settings (the search provider, the
    # mail server), not chosen by the model: taint tracking treats it like the allowlist.
    egress_configured: bool = False
    # The full address, when the call only reads it (a plain GET): one this conversation has
    # already seen in a public place is opened without a question (nanomuse/links.py).
    reads_address: str | None = None
    # Opens that address for the person to see (a browser, a device), rather than to read one
    # source among many: worth a question where a page to read is passed over.
    opens_for_person: bool = False
    # Writes an instruction later runs go by (a skill): free only while the person started the
    # run and nothing from outside was read in the conversation.
    standing: bool = False
    # What a standing approval for this call should be bound to: a host, a recipient, a
    # program name. Defaults to ``egress_target``; ``None`` means "the whole tool".
    target: str | None = None
    # One-line, human-readable description shown in approval prompts / audit log.
    summary: str = ""
    # All of it, not cut and nothing left out; None when the tool cannot say that.
    whole: Whole | None = None
    # The connected service whose tool it is, for a sentence about it (nanomuse/plain_step.py).
    service: Service | None = None
    # True only for idempotent writes inside the workspace/sandbox that may be
    # retried up to a small bound on transient execution failure.
    idempotent_sandbox_write: bool = False
    # Stable identity of the target and its parent directories, not just its spelling.
    # A retry cannot follow a replacement file or a path that changed after failure.
    retry_identity: str | None = None
    # Extra warnings ("command contains rm -rf", ...).
    warnings: list[str] = Field(default_factory=list)
    # Runs only in answer to a person's own message, in no routine, goal, trigger or task from
    # another device, whatever the rules, grants and modes say.
    person_only: bool = False
    # Its source is switched off: it runs for nobody.
    switched_off: bool = False
    # What it returns stays in the conversation (`only_when_asked`): from here on nothing of
    # that conversation is learned, posted or handed on unless the person says so.
    stays_here: bool = False
    # The website it is for: after private data was read (a mail, a file), the person has to have
    # named it themselves.
    named_site: str | None = None

    def step(self) -> Kind:
        """The kind, also for a tool that names none: what it warns about or calls sensitive
        may be one of the steps that are always asked about."""
        if self.kind is not None:
            return self.kind
        if self.warnings:
            return Kind.DESTROY
        if self.risk == RiskLevel.SENSITIVE:
            return Kind.SEND
        return Kind.READ if self.risk == RiskLevel.SAFE else Kind.CHANGE

    def permits_retry(self, identity: str | None) -> bool:
        return bool(
            identity
            and self.idempotent_sandbox_write
            and self.retry_identity == identity
            and self.risk != RiskLevel.SENSITIVE
            and self.step() not in EACH_TIME
            and not self.egress
            and not self.warnings
        )


def for_model(parameters: dict[str, Any]) -> dict[str, Any]:
    """The schema as Puck's own model sees it, in every tool of every request. ``step`` is named
    as needed there, because a small model leaves it out otherwise; a call without it runs all
    the same. The system prompt says what it is for."""
    schema = with_step(parameters, {"type": "string"})
    if schema is parameters:
        return schema
    return {**schema, "required": [*(parameters.get("required") or []), STEP_KEY]}


def with_step(parameters: dict[str, Any], step: dict[str, Any] | None = None) -> dict[str, Any]:
    """The tool's schema with the shared ``step`` words added (a copy; the tool's own stays)."""
    props = parameters.get("properties")
    if not isinstance(props, dict) or STEP_KEY in props:
        return parameters
    return {**parameters, "properties": {**props, STEP_KEY: step or STEP_PARAM}}


def short_json(args: dict[str, Any], limit: int = 200) -> str:
    text = json.dumps(args, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def number_arg(value: Any, default: float, low: float, high: float) -> float:
    """A number the model passed (``"30"``, ``30``, ``None``, ``"ten"``), clamped to
    ``[low, high]``; anything that is not a number is the default. Models write numbers as
    strings often enough that a raw ``float(value)`` is a crash waiting to happen."""
    if value is None or isinstance(value, bool):
        n = float(default)
    elif isinstance(value, int | float):
        n = float(value)
    else:
        try:
            n = float(str(value).strip())
        except ValueError:
            n = float(default)
    if n != n:  # NaN
        n = float(default)
    return max(low, min(n, high))


def int_arg(value: Any, default: int, low: int, high: int) -> int:
    """:func:`number_arg` for whole numbers."""
    return int(number_arg(value, default, low, high))


# The one argument every tool shares, for the person rather than the tool: see ``STEP_KEY``.
STEP_PARAM: dict[str, Any] = {
    "type": "string",
    # for who takes the tools over MCP and does not know Puck's own instructions
    "description": "What this call does, in the user's language",
}


class BaseTool(ABC, BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})

    risk: RiskLevel = RiskLevel.SAFE
    reads_private_data: bool = False
    # runs only when a person asked in the chat (an MCP server's `only_when_asked`)
    only_when_asked: bool = False
    #: what it reads for the person (nanomuse/sources.py); "" for nothing of the kind
    source: str = ""
    egress: bool = False
    accepts_secrets: bool = False
    # Acts on what is on a screen at this moment: a question about it is waited for, since the
    # step would mean something else later.
    live: bool = False
    # Whether it runs on a call: as everywhere, nowhere else, or not, because it stops the
    # talk or its questions cannot wait (nanomuse/server/calls.py).
    on_call: Literal["too", "only", "never"] = "too"

    async def __call__(self, **kwargs: Any) -> ToolResult:
        return await self.execute(**kwargs)

    @abstractmethod
    async def execute(self, **kwargs: Any) -> ToolResult:
        """Run the tool. Must not raise for expected failures – return ``ToolResult.fail``."""

    def to_param(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": for_model(self.parameters),
            },
        }

    def out_of_place(self, call: bool) -> str:
        """Why it does not run here, or nothing. ``call``: the person is on the phone."""
        if call and self.on_call == "never":
            return (
                f"{self.name} does not run on a call, it would stop the talk. Trying again changes "
                "nothing: hand the work to `in_background`, or say that it has to wait."
            )
        if not call and self.on_call == "only":
            return (
                f"{self.name} is for calls, and nobody is on the phone here. Trying again changes "
                "nothing: do the work yourself in this run."
            )
        return ""

    def source_of(self, args: dict[str, Any]) -> str:
        return self.source

    def source_parts(self) -> dict[str, str]:
        """For a tool that speaks for several sources: what the model calls each, and its id."""
        return {}

    def addresses(self, args: dict[str, Any]) -> list[str]:
        """The web addresses a call to a connected service passes on."""
        return []

    def delivering(self, args: dict[str, Any]) -> bool:
        """Whether the call only sends, which is asked about every time, or is a step of that."""
        return False

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(
            risk=self.risk,
            reads_private_data=self.reads_private_data,
            egress=self.egress,
            summary=f"{self.name}({short_json(args)})",
        )

    async def look(self, args: dict[str, Any]) -> None:
        """Look at what the call would act on, before :meth:`assess` judges it: what the button
        says, for one. Changes nothing; most calls say it all themselves."""
        return None

    def refusal(self, args: dict[str, Any]) -> str:
        """Why this call cannot work, whatever the person says; empty when it may. Known before
        anything is asked, so nobody is asked about a step that fails anyway."""
        return ""

    async def cleanup(self) -> None:  # pragma: no cover - default no-op
        return None


async def safe_execute(tool: BaseTool, args: dict[str, Any] | None = None) -> ToolResult:
    """Run a tool, converting every failure into a :class:`ToolResult` error."""
    args = args or {}
    if "__raw__" in args:
        raw = str(args["__raw__"])
        hint = (
            " The JSON stops mid-way, so the arguments were probably cut off in transit: "
            "call the tool again with less content at a time (write the file in parts with "
            "`append`, or generate it with python_execute)."
            if len(raw) > 1000
            else ""
        )
        return ToolResult.fail(
            f"arguments for {tool.name} were not valid JSON ({len(raw)} chars): "
            f"...{raw[-120:]}{hint}"
        )
    try:
        result = await tool.execute(**args)
    except TypeError as exc:
        # raised by the call itself (an unknown or missing argument): the traceback has
        # this frame only; a TypeError from inside the tool is a crash like any other
        tb = exc.__traceback__
        if tb is not None and tb.tb_next is None:
            return ToolResult.fail(f"bad arguments for {tool.name}: {exc}")
        logger.exception("tool {} crashed", tool.name)
        return ToolResult.fail(f"TypeError: {exc}")
    except Exception as exc:  # noqa: BLE001 – tools must never crash the loop
        logger.exception("tool {} crashed", tool.name)
        return ToolResult.fail(f"{type(exc).__name__}: {exc}")
    if not isinstance(result, ToolResult):
        # third-party tools do not always honour the signature
        result = ToolResult(output=str(result))  # type: ignore[unreachable]
    return result


class ToolCollection:
    """An ordered, name-addressable set of tools."""

    def __init__(self, *tools: BaseTool):
        self.tools: list[BaseTool] = []
        self.tool_map: dict[str, BaseTool] = {}
        #: what may be read: a source that is off is not offered at all
        self.sources: Sources | None = None
        self.add(*tools)

    def add(self, *tools: BaseTool) -> ToolCollection:
        for tool in tools:
            if tool.name in self.tool_map:
                logger.warning("tool '{}' already registered; replacing", tool.name)
                self.tools = [t for t in self.tools if t.name != tool.name]
            self.tools.append(tool)
            self.tool_map[tool.name] = tool
        return self

    def remove(self, name: str) -> None:
        self.tool_map.pop(name, None)
        self.tools = [t for t in self.tools if t.name != name]

    def get(self, name: str) -> BaseTool | None:
        return self.tool_map.get(name)

    def to_params(self) -> list[dict[str, Any]]:
        """The same for every run of a chat, because a provider keeps what it has read only as far
        as requests begin alike. What a run may not use is refused when it is called: by
        :meth:`BaseTool.out_of_place` and by the Sentinel."""
        if self.sources is None:
            return [t.to_param() for t in self.tools]
        params = []
        for tool in self.tools:
            if (note := self.sources.note(tool)) is not None:
                param = tool.to_param()
                param["function"]["description"] += note
                params.append(param)
        return params

    async def execute(self, name: str, args: dict[str, Any] | None = None) -> ToolResult:
        tool = self.get(name)
        if tool is None:
            return ToolResult.fail(f"unknown tool: {name}")
        return await safe_execute(tool, args)

    async def cleanup(self) -> None:
        for tool in self.tools:
            try:
                await tool.cleanup()
            except Exception as exc:  # noqa: BLE001
                logger.warning("cleanup of {} failed: {}", tool.name, exc)

    def __iter__(self):
        return iter(self.tools)

    def __len__(self) -> int:
        return len(self.tools)

    def __contains__(self, name: object) -> bool:
        return name in self.tool_map


__all__ = [
    "STEP_PARAM",
    "BaseTool",
    "CallAssessment",
    "ToolCollection",
    "for_model",
    "int_arg",
    "number_arg",
    "safe_execute",
    "short_json",
    "with_step",
]

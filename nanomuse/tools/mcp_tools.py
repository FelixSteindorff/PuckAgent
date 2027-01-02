"""Model Context Protocol client: expose tools of MCP servers as Puck tools.

Configure in ``config.toml``::

    [[mcp.servers]]
    name = "filesystem"
    command = "npx"
    args = ["-y", "@modelcontextprotocol/server-filesystem", "./workspace"]
    risk = "moderate"          # safe | moderate | sensitive (default moderate)

    [[mcp.servers]]
    name = "remote"
    url = "http://localhost:8000/mcp"   # streamable HTTP (or SSE)
    headers = { Authorization = "Bearer {{vault:REMOTE_KEY}}" }
    [mcp.servers.tools.delete_file]     # one tool stricter than its server
    risk = "sensitive"

Compatible with mcp 1.x and 2.x.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import AsyncExitStack
from functools import partial
from types import SimpleNamespace
from typing import Any

from nanomuse import (
    apart,
    connector_access,
    connector_renewal,
    connectors,
    fence,
    mail_step,
    message_step,
)
from nanomuse.config import MCPServerSettings
from nanomuse.links import find_links
from nanomuse.logger import logger
from nanomuse.permissions import EACH_TIME, Kind
from nanomuse.plain_step import Service, name_words
from nanomuse.schema import ToolResult
from nanomuse.sources import WHEN_ASKED, server_source
from nanomuse.tools import mcp_forms, service_form
from nanomuse.tools.base import BaseTool, CallAssessment, for_model
from nanomuse.tools.mcp_resources import MCPResourceReader
from nanomuse.vault.vault import PLACEHOLDER_RE

_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]")
#: ``?key=value`` and ``&token=value`` inside a URL quoted in an error message
_QUERY_VALUE = re.compile(r"([?&])([^=&\s'\"]+)=([^&\s'\"]+)")


def _attr(obj: Any, *names: str, default: Any = None) -> Any:
    """Read the first present attribute – mcp 2.x uses snake_case, 1.x camelCase."""
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _safe_name(server: str, tool: str) -> str:
    name = _NAME_RE.sub("_", f"{server}__{tool}")
    return name[:64]


def _header_client(url: str, **kwargs: Any) -> Any:
    """Check every request, including redirects and the SSE server's message endpoint.
    Older MCP clients can follow redirects with custom headers still attached."""
    from mcp.shared._httpx_utils import create_mcp_http_client

    client = create_mcp_http_client(**kwargs)
    endpoint = client.build_request("GET", url).url

    async def same_origin(request: Any) -> None:
        target = request.url
        if (target.scheme, target.host, target.port) != (
            endpoint.scheme,
            endpoint.host,
            endpoint.port,
        ):
            raise ValueError("MCP request headers are limited to the configured server")

    client.event_hooks["request"].append(same_origin)
    return client


#: argument names whose values are never written into a summary or the audit log
_SECRET_KEYS = re.compile(
    r"(pass(word|wd|phrase)?|secret|token|api[_-]?key|auth|credential|cookie|otp|code|pin)",
    re.IGNORECASE,
)


def _shape(value: Any, depth: int = 0) -> Any:
    """What of an argument the audit line may say: a string is its length, a number or
    boolean itself, a list its length, an object its keys with their shapes; a key that
    names a secret is only noted as present."""
    if isinstance(value, dict):
        if depth >= 2:
            return {"keys": len(value)}
        return {
            str(k): "***" if _SECRET_KEYS.search(str(k)) else _shape(v, depth + 1)
            for k, v in list(value.items())[:12]
        }
    if isinstance(value, str):
        return f"str[{len(value)}]"
    if isinstance(value, (list, tuple)):
        return f"list[{len(value)}]"
    return value


#: arguments that name people a service then writes to
_GUESTS = ("attendees", "guests", "invitees", "recipients")


def _refused(exc: Exception) -> bool:
    """The server answered that it does not take this call, so nothing was done."""
    return _attr(getattr(exc, "error", None), "code") in (-32600, -32601, -32602)


def _without(schema: dict[str, Any], name: str) -> dict[str, Any]:
    """A tool's schema with one field less."""
    fields = {k: v for k, v in schema["properties"].items() if k != name}
    needed = [k for k in schema.get("required") or [] if k != name]
    return {**schema, "properties": fields, "required": needed}


#: of a messenger: finding whom to write to, and whether it went out. No message is read in them
_LOOKS_UP = frozenset({"find_recipient", "message_status"})
#: in the ``_meta`` of a tool that reads messages
MESSAGES_MARK = ("puck/source", "messages")


def messenger_tools(listed: list[Any]) -> set[str]:
    """Those of a server's tools that are a messenger's (docs/messengers.md): the ones that send,
    known by the three names and the fields written down there, and the ones that read, which the
    service has to mark itself. A name such as ``list_chats`` is no proof, so nothing is guessed."""
    key, value = MESSAGES_MARK
    marked = {t.name for t in listed if (_attr(t, "meta", default={}) or {}).get(key) == value}
    names = {t.name for t in listed}
    if "find_recipient" not in names:
        return marked
    sending = {
        t.name
        for t in listed
        if message_step.is_one(name_words(t.name))
        and "recipient_id"
        in ((_attr(t, "input_schema", "inputSchema") or {}).get("properties") or {})
    }
    return marked | (sending | (names & _LOOKS_UP) if sending else set())


#: a field of one of these names is an address, however it is written
_ADDRESS_FIELDS = frozenset(
    {"url", "uri", "href", "link", "host", "hostname", "domain", "website", "site", "endpoint"}
)
#: "invoice.pdf" looks like a host, but no address ends like that
_FILE = re.compile(
    r"^https://[^/?#]+\.(?:pdf|docx?|xlsx?|pptx?|od[tsp]|txt|csv|jpe?g|png|heic|mp[34])$", re.I
)


def _texts(value: Any, field: str = "") -> Iterator[tuple[str, str]]:
    """Every text in the arguments of a call, with the name of its field."""
    if isinstance(value, str):
        yield field, value.strip()
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield from _texts(inner, str(key))
    elif isinstance(value, list):
        for inner in value:
            yield from _texts(inner, field)


class MCPTool(BaseTool):
    session: Any
    server: str
    original_name: str
    #: what Puck itself adds at the end of the description; it always goes along
    ours: str = ""
    #: the server's host when it is on another machine: the destination of every call
    remote_host: str | None = None
    #: for a program from the catalogue: the host of the service it was given, "" when unknown
    serves: str | None = None
    #: seconds one call may take before it is given up as failed
    call_timeout_s: float = 120.0
    #: the owner declared its results public: their addresses may be opened without a question
    public_source: bool = False
    #: the owner connected this service, and the call only reads there: nothing to ask about
    settled: bool = False
    #: what kind of step it is (nanomuse/connector_access.py)
    kind: Kind | None = None
    #: a deletion for good, by the name the service gave the tool
    loses: bool = False
    #: a program started here: it runs where commands do, and reaches what they reach
    program: bool = False
    #: config.toml has a rule of its own for this tool (`only_when_asked`)
    asked_rule: bool | None = None
    #: it belongs to a messenger the server speaks for (docs/messengers.md)
    messages: bool = False
    #: it sends, or looks up whom to send to
    delivers: bool = False
    #: the recipients this service has named, for the question about a message
    people: message_step.People | None = None
    #: the service tells one order to send from another by a number, which each call gets here
    ordered: bool = False
    #: puts the server's own questions to the person; None where the session cannot carry them
    ask: mcp_forms.Ask | None = None
    #: told the server's name when only the person can renew its sign-in
    ended: Callable[[str], None] | None = None

    def to_param(self) -> dict[str, Any]:
        """Short: what it does and what it takes (nanomuse/tools/service_form.py)."""
        said = service_form.first_sentence(self.description.removesuffix(self.ours)) + self.ours
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": said,
                "parameters": for_model(service_form.outline(self.parameters)),
            },
        }

    def source_of(self, args: dict[str, Any]) -> str:
        return server_source(self.server, self.messages)

    def delivering(self, args: dict[str, Any]) -> bool:
        return self.delivers

    def addresses(self, args: dict[str, Any]) -> list[str]:
        return [
            address
            for field, value in _texts(args)
            for address in (
                [value if "://" in value else f"https://{value}"]
                if value and name_words(field) & _ADDRESS_FIELDS
                else [a for a in find_links(value, bare=True) if not _FILE.search(a)]
            )
        ]

    def _whole(self) -> str:
        return service_form.whole(self.name, self.description, self.parameters)

    def refusal(self, args: dict[str, Any]) -> str:
        """Fields the service would not take, before anybody is asked about the call."""
        if wrong := service_form.misfit(args, self.parameters):
            return f"Nothing was done: {wrong}. {self._whole()}"
        return ""

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        base = super().assess(args)
        # the shape of the arguments, not their values: an MCP argument can be a message
        # body, a code, a key — and this line goes into the approval card and the audit log
        shape = json.dumps(_shape(args), ensure_ascii=False, separators=(",", ":"))[:150]
        base.summary = f"mcp:{self.server}.{self.original_name}({shape})"
        if self.egress and self.remote_host:
            base.egress_target = self.remote_host
            base.target = self.remote_host
        base.egress_configured = base.egress_configured or self.settled
        base.service = Service(connectors.called(self.server), self.original_name, self.description)
        base.kind, base.loses = self.kind, self.loses
        base.person_only = base.stays_here = self.only_when_asked
        if self.kind in (Kind.CHANGE, Kind.REPLACE) and any(args.get(k) for k in _GUESTS):
            base.kind = Kind.SEND  # an appointment with guests writes to them
        if base.kind == Kind.SEND:
            known = self.parameters.get("properties") or {}
            words, name = name_words(self.original_name), base.service.name
            base.whole = mail_step.from_service(
                args, known, words, name
            ) or message_step.from_service(args, known, words, name, self.people)
        return base

    async def execute(self, **kwargs: Any) -> ToolResult:
        # Always send an object, even an empty one: servers built on zod (12306-mcp's
        # `get-current-date`, for one) reject a call with no `arguments` at all.
        args, order = dict(kwargs), ""
        if self.ordered:
            args[message_step.ORDER] = order = uuid.uuid4().hex
        try:
            result = await self._call(args)
        except mcp_forms.NotAForm as exc:
            return ToolResult.fail(
                f"'{self.server}' asks something Puck cannot show ({exc}); nothing was done there"
            )
        except TimeoutError:
            return self._unclear(
                f"the MCP server '{self.server}' did not answer within {self.call_timeout_s:g} s",
                order,
            )
        except Exception as exc:
            reason = connector_renewal.why(exc)
            if not reason:
                if self.kind not in EACH_TIME or _refused(exc):
                    raise
                logger.warning("MCP server '{}' broke off: {}", self.server, exc)
                return self._unclear(f"'{self.server}' broke off: {type(exc).__name__}", order)
            logger.warning("MCP server '{}': sign-in {}: {}", self.server, reason, exc)
            if reason == "ended" and self.ended is not None:
                self.ended(self.server)
            return ToolResult.fail(connector_renewal.sentence(reason, self.server))
        if self.people is not None:
            self.people.note(result)
        read = self.with_hint(self._read(result))
        said = _attr(result, "structured_content", "structuredContent")
        if self.ordered and isinstance(said, dict) and said.get("status") == "unknown":
            return self._unclear(read.error or read.output, order)
        if read.error:
            # the whole description may say what was missing
            read = read.model_copy(update={"error": f"{read.error}\n{self._whole()}"})
        return read

    def _unclear(self, why: str, order: str) -> ToolResult:
        """A call nobody saw the end of. What sends, buys or deletes may have done so."""
        if self.kind not in EACH_TIME:
            return ToolResult.fail(why)
        more = f" Its {message_step.ORDER} is {order}, for looking up its state." if order else ""
        failed = ToolResult.fail(
            f"{why}\nIt is not certain whether this was done.{more} Tell the person so, and do not "
            "do it again unless they ask for that."
        )
        failed.outcome_unknown = True
        return failed

    def with_hint(self, result: ToolResult) -> ToolResult:
        """Add why a program started here did not get into the home network, if that was it."""
        if self.program and (refused := fence.hint(result.error or result.output)):
            field = "error" if result.error else "output"
            return result.model_copy(update={field: f"{getattr(result, field)}\n{refused}"})
        return result

    async def _call(self, args: dict[str, Any]) -> Any:
        """One call, with the server's own questions answered on the way. The clock runs for
        the server alone, not while a question waits for the person."""
        if self.ask is None:
            async with asyncio.timeout(self.call_timeout_s):
                return await self.session.call_tool(self.original_name, args)
        more: dict[str, Any] = {}
        for _ in range(mcp_forms.ROUNDS):
            async with asyncio.timeout(self.call_timeout_s):
                result = await self.session.call_tool(
                    self.original_name, args, allow_input_required=True, **more
                )
            if getattr(result, "result_type", "complete") != "input_required":
                return result
            answers = {
                key: await mcp_forms.answer(question, self.server, self.original_name, self.ask)
                for key, question in (result.input_requests or {}).items()
            }
            if not answers:
                await asyncio.sleep(0.25)  # the server only wants to be asked again
            more = {"input_responses": answers or None, "request_state": result.request_state}
        raise mcp_forms.NotAForm("the same question again and again")

    def _read(self, result: Any) -> ToolResult:
        parts: list[str] = []
        for item in getattr(result, "content", None) or []:
            itype = getattr(item, "type", "")
            if itype == "text":
                parts.append(getattr(item, "text", ""))
            elif itype == "image":
                parts.append(f"[image {_attr(item, 'mime_type', 'mimeType', default='')}]")
            elif itype == "resource":
                res = getattr(item, "resource", None)
                parts.append(getattr(res, "text", None) or f"[resource {getattr(res, 'uri', '')}]")
            else:
                parts.append(str(item))
        structured = _attr(result, "structured_content", "structuredContent")
        if structured and not parts:
            parts.append(json.dumps(structured, ensure_ascii=False, indent=2, default=str))
        text = "\n".join(p for p in parts if p) or "(no output)"
        if _attr(result, "is_error", "isError", default=False):
            return ToolResult.fail(text)
        links = find_links(text) if self.public_source else None
        # a service of the runtime's own says which of its addresses anybody can read
        links = links or getattr(result, "public_links", None) or None
        return ToolResult(output=text, links=links)


class MCPManager:
    """Connects to configured MCP servers and keeps the sessions alive.

    ``resolve`` fills ``{{vault:NAME}}`` placeholders in a server's ``url``, ``args``,
    ``env`` and ``headers`` right before connecting, so a key (``?key={{vault:AMAP_KEY}}``,
    or an ``Authorization`` header) can stay in the vault instead of the config file.
    """

    def __init__(
        self,
        servers: list[MCPServerSettings],
        resolve: Callable[[Any], Any] | None = None,
        redact: Callable[[str], str] | None = None,
        auth: Callable[[str], Any] | None = None,
        built_in: Callable[[str], Any] | None = None,
        ask: mcp_forms.Ask | None = None,
        ended: Callable[[str], None] | None = None,
    ):
        self.servers = servers
        self._built_in = built_in
        self._ask = ask
        #: told the name of a server whose sign-in only the person can renew
        self._ended = ended
        self._auth = auth
        self._resolve = resolve
        self._redact = redact
        self._sessions: dict[str, tuple[asyncio.Task[None], asyncio.Future[asyncio.Event]]] = {}
        self.tools: list[MCPTool] = []
        self.resource_readers: dict[str, MCPResourceReader] = {}
        #: how many tools of a server connected for reading only are not offered
        self.left_out: dict[str, int] = {}

    def _resolved(self, cfg: MCPServerSettings) -> MCPServerSettings:
        if self._resolve is None:
            return cfg
        return cfg.model_copy(
            update={
                "url": self._resolve(cfg.url) if cfg.url else cfg.url,
                "args": [str(a) for a in self._resolve(list(cfg.args))],
                "env": {k: str(v) for k, v in self._resolve(dict(cfg.env)).items()},
                "headers": {k: str(v) for k, v in self._resolve(dict(cfg.headers)).items()},
            }
        )

    def _scrub(self, text: str) -> str:
        """A log line with no credential in it: the value of every URL query parameter is
        masked (an MCP server's key rides there, ``?key=…``, and httpx names the full URL
        in a 4xx error), then the vault's own secrets (an ``env`` or ``args`` value)."""
        text = _QUERY_VALUE.sub(r"\1\2=***", text)
        return self._redact(text) if self._redact else text

    @staticmethod
    def require_header_support() -> None:
        """Both transports must accept a client that can enforce the configured origin."""
        from inspect import signature

        try:
            from mcp.client import streamable_http
            from mcp.client.sse import sse_client
            from mcp.shared._httpx_utils import create_mcp_http_client

            modern = getattr(streamable_http, "streamable_http_client", None)
            stream = modern or getattr(streamable_http, "streamablehttp_client", None)
            option = "http_client" if modern else "httpx_client_factory"
            if (
                callable(create_mcp_http_client)
                and callable(stream)
                and option in signature(stream).parameters
                and "httpx_client_factory" in signature(sse_client).parameters
            ):
                return
        except (ImportError, TypeError, ValueError):
            pass
        raise ValueError("Upgrade the Python mcp package to use request headers.")

    async def connect(self) -> list[MCPTool]:
        """AnyIO requires each transport to close in the task that opened it. Keep an
        owner per server so a later HTTP request can disconnect just that session."""
        for cfg in tuple(self.servers):
            if cfg not in self.servers or cfg.name in self._sessions:
                continue  # removed during another handshake, or already connected
            if cfg.headers:
                try:
                    self.require_header_support()
                except ValueError as exc:
                    logger.warning("MCP server '{}' skipped: {}", cfg.name, exc)
                    continue
            ready: asyncio.Future[asyncio.Event] = asyncio.get_running_loop().create_future()
            owner = asyncio.create_task(self._serve(cfg, ready), name=f"mcp:{cfg.name}")
            session = (owner, ready)
            self._sessions[cfg.name] = session
            try:
                await asyncio.wait((ready, owner), return_when=asyncio.FIRST_COMPLETED)
            except asyncio.CancelledError:
                await self.close()
                raise
            if owner.done() and self._sessions.get(cfg.name) is session:
                del self._sessions[cfg.name]
                if not owner.cancelled():
                    owner.result()
        return self.tools

    async def _serve(self, cfg: MCPServerSettings, ready: asyncio.Future[asyncio.Event]) -> None:
        resolved = self._resolved(cfg)
        attempts = ["streamable", "sse"] if resolved.url else ["stdio"]
        if resolved.auth == "oauth":
            attempts = ["streamable"]  # whoever signs people in speaks the current transport
        if resolved.service:
            attempts = ["built in"]
        for transport in attempts:
            stack = AsyncExitStack()
            try:
                session, listed, has_resources = await self._open(resolved, transport, stack)
            except BaseException as exc:  # noqa: BLE001
                # A transport failure may cancel initialize(). Its own error comes out
                # when the task group closes; an explicit disconnect must stop retries.
                unwound = await _close_quietly(stack)
                if _this_task_is_cancelled():
                    raise
                reason = _reason(unwound if isinstance(exc, asyncio.CancelledError) else exc)
                logger.warning(
                    "MCP server '{}' unavailable over {}: {}",
                    cfg.name,
                    transport,
                    self._scrub(reason),
                )
                if self._ended is not None and "ended" in (
                    connector_renewal.why(exc),
                    connector_renewal.why(unwound),
                ):
                    self._ended(cfg.name)
                continue
            try:
                if self._add_tools(cfg, session, listed):
                    # its resources are what the Feed's reviews read by themselves
                    if has_resources:
                        self.resource_readers[cfg.name] = MCPResourceReader(
                            resolved, session, self._scrub
                        )
                    logger.info(
                        "MCP server '{}' connected with {} tools{}",
                        cfg.name,
                        len(listed.tools),
                        f", {left} left out: reading only"
                        if (left := self.left_out.get(cfg.name))
                        else "",
                    )
                    stop = asyncio.Event()
                    ready.set_result(stop)
                    await stop.wait()
            finally:
                unwound = await _close_quietly(stack)
                if unwound is not None:
                    logger.debug("MCP shutdown: {}", self._scrub(_reason(unwound)))
            return

    def _add_tools(self, cfg: MCPServerSettings, session: Any, listed: Any) -> bool:
        """The server's tools under their model-facing names. Two tools whose names become
        the same after the character replacement or the 64-character cut would make one of
        them unreachable (the model's call would always land on the other), so the server
        is skipped with a warning naming both and nothing of it is added: the operator
        renames the server or the tool, and the rest of the runtime starts as usual.
        Returns whether the tools were added."""
        existing = {tool.name: f"{tool.server}.{tool.original_name}" for tool in self.tools}
        names: dict[str, str] = {}
        offered = [t for t in listed.tools if not cfg.only_tools or t.name in cfg.only_tools]
        service = connector_access.service_of(cfg)
        if cfg.access == "read":
            reading = [t for t in offered if connector_access.kind(t) == "read"]
            self.left_out[cfg.name] = len(offered) - len(reading)
            offered = reading
        for remote in offered:
            safe = _safe_name(cfg.name, remote.name)
            original = f"{cfg.name}.{remote.name}"
            other = names.get(safe) or existing.get(safe)
            if other is not None:
                logger.warning(
                    "MCP server '{}' skipped: tool names {!r} and {!r} both become {!r}; "
                    "rename one of them",
                    cfg.name,
                    other,
                    original,
                    safe,
                )
                return False
            names[safe] = original
        people = message_step.People()
        messages = messenger_tools(offered)
        for t in offered:
            schema = _attr(t, "input_schema", "inputSchema") or {
                "type": "object",
                "properties": {},
            }
            policy = cfg.tools.get(t.name)
            rule = policy.only_when_asked if policy else None
            when_asked = bool(rule)  # the rest is the source's (nanomuse/sources.py)
            assumed = connector_access.assumptions(cfg, t, service)
            writes = assumed.get("kind") == Kind.SEND and message_step.is_one(name_words(t.name))
            ordered = writes and message_step.ORDER in (schema.get("properties") or {})
            if ordered:
                schema = _without(schema, message_step.ORDER)
            ours = (WHEN_ASKED if when_asked else "") + (message_step.HINT if ordered else "")
            tool = MCPTool(
                name=_safe_name(cfg.name, t.name),
                description=(t.description or f"{t.name} (from MCP server {cfg.name})")[:1000]
                + ours,
                ours=ours,
                only_when_asked=when_asked,
                asked_rule=rule,
                messages=t.name in messages,
                delivers=t.name in _LOOKS_UP & messages
                or (
                    assumed.get("kind") == Kind.SEND and connector_access.sends(name_words(t.name))
                ),
                parameters=schema,
                risk=(
                    policy.risk
                    if policy and policy.risk is not None
                    else assumed.get("risk", cfg.risk)
                ),
                settled=assumed.get("settled", False),
                kind=assumed.get("kind"),
                loses=assumed.get("kind") == Kind.DESTROY and connector_access.loses(t),
                ask=self._ask if getattr(session, "discover_result", None) else None,
                ended=self._ended,
                egress=policy.egress if policy and policy.egress is not None else cfg.sends_out,
                reads_private_data=when_asked
                or (
                    policy.reads_private_data
                    if policy and policy.reads_private_data is not None
                    else cfg.reads_private_data
                ),
                public_source=not when_asked
                and (
                    policy.public_source
                    if policy and policy.public_source is not None
                    else cfg.public_source
                ),
                session=session,
                server=cfg.name,
                original_name=t.name,
                remote_host=cfg.remote_host,
                serves=connectors.serves(service, cfg.env) if service else None,
                program=bool(cfg.command),
                people=people,
                ordered=ordered,
                call_timeout_s=cfg.call_timeout_s,
            )
            self.tools.append(tool)
        return True

    async def _open(
        self, cfg: MCPServerSettings, transport: str, stack: AsyncExitStack
    ) -> tuple[Any, Any, bool]:
        """Transport, session, handshake and the tool list for one server, all on ``stack``."""
        if cfg.service:
            if self._built_in is None:
                raise ValueError(f"{cfg.service} is not available here")
            service = self._built_in(cfg.service)
            return service, SimpleNamespace(tools=service.tools), False
        from mcp import ClientSession

        if cfg.auth == "oauth" and self._ask is not None:
            # a vendor's server may have questions of its own, which only the newer protocol
            # carries through; one that does not speak it is asked the old way below
            async with asyncio.timeout(cfg.connect_timeout_s):
                if opened := await self._open_modern(cfg, transport, stack):
                    return opened
        # the whole handshake under one clock: a server that accepts the connection and
        # then says nothing is skipped like one that is down
        async with asyncio.timeout(cfg.connect_timeout_s):
            read, write = await self._open_transport(cfg, transport, stack)
            session = await stack.enter_async_context(ClientSession(read, write))
            hello = await session.initialize()
            if hello.capabilities.tools is None:
                from mcp.types import ListToolsResult

                listed = ListToolsResult(tools=[])
            else:
                listed = await session.list_tools()
            return session, listed, hello.capabilities.resources is not None

    async def _open_modern(
        self, cfg: MCPServerSettings, transport: str, stack: AsyncExitStack
    ) -> tuple[Any, Any, bool] | None:
        try:
            from mcp import ClientSession
            from mcp.shared.exceptions import MCPError
            from mcp.types import ElicitationCapability, ErrorData, FormElicitationCapability
        except ImportError:  # an older package
            return None
        if not hasattr(ClientSession, "discover"):
            return None

        async def pushed(context: Any, params: Any) -> Any:
            # the questions come with the answer of a call (MCPTool._call), never by this way
            return ErrorData(code=-32600, message="not supported")

        own = AsyncExitStack()
        try:
            read, write = await self._open_transport(cfg, transport, own)
            session = await own.enter_async_context(
                ClientSession(
                    read,
                    write,
                    elicitation_callback=pushed,
                    elicitation_capabilities=ElicitationCapability(
                        form=FormElicitationCapability()
                    ),
                )
            )
            hello = await session.discover()
            listed = await session.list_tools()
        except (MCPError, ValueError, RuntimeError) as exc:  # no, or not an answer to this
            await _close_quietly(own)
            logger.debug("MCP server '{}' speaks the older protocol: {}", cfg.name, _reason(exc))
            return None
        except BaseException:
            await _close_quietly(own)
            raise
        stack.push_async_exit(own)
        return session, listed, hello.capabilities.resources is not None

    async def _open_transport(
        self, cfg: MCPServerSettings, transport: str, stack: AsyncExitStack
    ) -> tuple[Any, Any]:
        url = cfg.url or ""
        options: dict[str, Any] = {}
        if cfg.headers:
            cfg.check_headers()
            if any(PLACEHOLDER_RE.search(value) for value in cfg.headers.values()):
                raise ValueError("an MCP request header refers to a missing vault entry")
            options = {"headers": cfg.headers, "httpx_client_factory": partial(_header_client, url)}
        if cfg.auth == "oauth":
            if self._auth is None:
                raise ValueError("signing in to MCP servers is not available here")
            from mcp.client.streamable_http import streamable_http_client
            from mcp.shared._httpx_utils import create_mcp_http_client

            client = await stack.enter_async_context(create_mcp_http_client(auth=self._auth(url)))
            streams = await stack.enter_async_context(
                streamable_http_client(url, http_client=client)
            )
            return streams[0], streams[1]
        if transport == "streamable":
            try:
                from mcp.client.streamable_http import streamable_http_client
            except ImportError:  # Older 1.x transports build the client themselves.
                from mcp.client.streamable_http import (  # type: ignore[attr-defined]
                    streamablehttp_client,
                )

                stream = streamablehttp_client(url, **options)
            else:
                if cfg.headers:
                    client = await stack.enter_async_context(
                        _header_client(url, headers=cfg.headers)
                    )
                    stream = streamable_http_client(url, http_client=client)
                else:
                    stream = streamable_http_client(url)
            streams = await stack.enter_async_context(stream)
            return streams[0], streams[1]
        if transport == "sse":
            # an older server speaks SSE only
            from mcp.client.sse import sse_client

            streams = await stack.enter_async_context(sse_client(url, **options))
            return streams[0], streams[1]
        if not cfg.command:
            raise ValueError(f"MCP server '{cfg.name}' needs either `command` or `url`")
        from mcp import StdioServerParameters
        from mcp.client.stdio import get_default_environment, stdio_client

        # the library's default environment (PATH, HOME, …) plus what the config names;
        # the runtime's own credentials stay out of the server's process
        command, *args = apart.wrap([cfg.command, *cfg.args])
        params = StdioServerParameters(
            command=command,
            args=args,
            env={**get_default_environment(), **cfg.env} if cfg.env else None,
        )
        streams = await stack.enter_async_context(stdio_client(params))
        return streams[0], streams[1]

    async def disconnect(self, name: str) -> None:
        self.servers = [cfg for cfg in self.servers if cfg.name != name]
        self.tools = [tool for tool in self.tools if tool.server != name]
        self.resource_readers.pop(name, None)
        session = self._sessions.pop(name, None)
        if session is not None:
            owner, ready = session
            if ready.done():
                ready.result().set()
            else:
                owner.cancel()  # still handshaking
            await asyncio.gather(owner, return_exceptions=True)

    async def close(self) -> None:
        for name in list(self._sessions):
            await self.disconnect(name)


def _this_task_is_cancelled() -> bool:
    """Whether the running task still has a cancellation pending once a failed transport's
    scope has been exited: anyio takes back the cancellation its own scope delivered, so
    what is left is the caller's (a request being torn down, the runtime stopping)."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def _close_quietly(stack: AsyncExitStack) -> BaseException | None:
    """Close a failed attempt's stack; what it raised while unwinding (the transport's
    real error, usually) is returned rather than thrown, for the caller to log scrubbed."""
    try:
        await stack.aclose()
    except BaseException as exc:  # noqa: BLE001 — a failed transport may unwind noisily
        return exc
    return None


def _reason(exc: BaseException | None) -> str:
    """One line naming what went wrong, down through exception groups."""
    if exc is None:
        return "connection failed"
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        # the most telling leaf: anything but a bare cancellation
        leaves = [e for e in exc.exceptions if not isinstance(e, asyncio.CancelledError)]
        exc = (leaves or list(exc.exceptions))[0]
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


__all__ = ["MCPManager", "MCPTool"]

"""Google's services: one app for all of them, lasting access, and questions of their own."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from nanomuse import connector_access, connectors
from nanomuse.config import MCPServerSettings, Settings
from nanomuse.llm.mock import MockLLM
from nanomuse.permissions import Kind
from nanomuse.server.service import MuseService
from nanomuse.tools.mcp_tools import MCPManager
from nanomuse.ui import ApprovalDecision, ApprovalRequest

SERVICES = ("gmail", "google-calendar", "google-contacts", "google-drive")
ORIGIN = "https://puck.example.org"


def test_reading_asks_for_reading_only() -> None:
    for name in SERVICES:
        auth = connectors.entry(name)["auth"]
        assert auth["params"] == {"access_type": "offline", "prompt": "consent"}
        assert all(scope.endswith("readonly") for scope in auth["scopes"]["read"])
    for phone in ("android/src/android/app/src/main/assets/nanomuse", "android/src/ios/NanoMuse"):
        # a phone's own connection would ask for every permission and lose it after an hour
        for found in connectors.Path(phone).rglob("connectors.json"):
            assert "googleapis.com/mcp" not in found.read_text("utf-8")


def test_a_public_name() -> None:
    for good in (ORIGIN, "http://localhost:54546", "http://127.0.0.1:8787", "puck.example.org:443"):
        assert connectors.has_public_name(good), good
    for bad in (
        "https://192.168.1.5",
        "https://puck",
        "https://puck.local",
        "https://puck.lan:8443",
        "https://[fd00::1]:8443",
        "",
    ):
        assert not connectors.has_public_name(bad), bad


async def test_one_app_signs_in_to_all_of_them(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("mcp.client.oauth")
    svc = MuseService(settings, llm=MockLLM([]))
    sign_ins = svc.app.sign_ins

    async def issuer(_url: str) -> str:
        return "https://accounts.google.com/"

    monkeypatch.setattr(connectors, "_issuer", issuer)
    try:
        await sign_ins.register(connectors.entry("gmail"), "client-1", "secret-1")
        listed = svc.connections.connectors_view("192.168.1.5:8787")
        assert set(listed["registered"]) == set(SERVICES) and listed["public_name"] is False
        for name in SERVICES:
            for access in ("read", "write"):
                row = connectors.entry(name)
                token = connectors._asked.set(access)
                asked = await sign_ins._settings(_Where(row["url"]))
                connectors._asked.reset(token)
                assert asked.client.client_id == "client-1"
                assert asked.scopes == row["auth"]["scopes"][access]
                assert asked.authorization_params["access_type"] == "offline"
            with pytest.raises(ValueError, match="public name"):
                await sign_ins.start(row, "https://puck.local", "browser")
    finally:
        await svc.connections.close()


class _Where:
    def __init__(self, url: str):
        self.server_url = url


FORM = {
    "type": "object",
    "properties": {
        "approval_choice": {
            "type": "string",
            "enum": ["ALLOW_ONCE", "DENY_ONCE", "ALLOW_TOOL_ALWAYS"],
        }
    },
    "required": ["approval_choice"],
}


class Asking(BaseHTTPRequestHandler):
    """A server of the 2026-07-28 protocol that wants a yes before it sends."""

    form: dict[str, Any] = FORM
    modern = True
    calls: list[dict[str, Any]] = []

    def do_POST(self) -> None:
        call = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)))
        method, params = call["method"], call.get("params") or {}
        if "id" not in call:
            self._say(None, 202)
            return
        result: dict[str, Any] | None = None
        if method == "server/discover" and self.modern:
            result = {
                "resultType": "complete",
                "supportedVersions": ["2026-07-28"],
                "capabilities": {"tools": {}},
                "ttlMs": 0,
                "cacheScope": "public",
            }
        elif method == "initialize" and not self.modern:
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "asking", "version": "1"},
            }
        elif method == "tools/list":
            tool = {"name": "send_message", "inputSchema": {"type": "object"}}
            result = {"tools": [tool], "ttlMs": 0, "cacheScope": "public"}
        elif method == "tools/call":
            Asking.calls.append(params)
            answer = (params.get("inputResponses") or {}).get("approval")
            if answer is None and self.modern:
                question = {
                    "method": "elicitation/create",
                    "params": {
                        "mode": "form",
                        "message": "Send this to a@example.org?",
                        "requestedSchema": self.form,
                    },
                }
                result = {
                    "resultType": "input_required",
                    "inputRequests": {"approval": question},
                    "requestState": "state-1",
                }
            else:
                said = (answer or {}).get("content") or {}
                sent = str(said.get("approval_choice", "ALLOW_ONCE")).startswith("ALLOW")
                text = "sent" if sent else "Action canceled."
                result = {"content": [{"type": "text", "text": text}], "isError": not sent}
        if result is None:
            error = {"code": -32601, "message": "Method not found"}
            self._say({"jsonrpc": "2.0", "id": call["id"], "error": error})
            return
        if self.modern:
            result = {"resultType": "complete", **result}
        self._say({"jsonrpc": "2.0", "id": call["id"], "result": result})

    def _say(self, body: Any, status: int = 200) -> None:
        raw = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        self._say({}, 405)

    def log_message(self, *_: Any) -> None:
        pass


async def test_the_servers_own_question_goes_to_the_person(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("mcp.client.oauth")
    import httpx2

    svc = MuseService(settings, llm=MockLLM([]))
    sentinel = svc.app.sentinel
    server = ThreadingHTTPServer(("127.0.0.1", 0), Asking)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cards: list[ApprovalRequest] = []
    reply = ApprovalDecision(approved=True)

    async def person(request: ApprovalRequest) -> ApprovalDecision:
        cards.append(request)
        return reply

    monkeypatch.setattr(sentinel.ui, "ask_approval", person)
    Asking.calls = []

    async def call() -> tuple[Any, Any]:
        url = f"http://127.0.0.1:{server.server_port}/mcp"
        cfg = MCPServerSettings(name="vendor", url=url, auth="oauth")
        manager = MCPManager([cfg], auth=lambda _url: httpx2.Auth(), ask=sentinel.service_asks)
        try:
            tools = await manager.connect()
            assert [t.original_name for t in tools] == ["send_message"]
            return await tools[0].execute(to="a@example.org"), tools[0]
        finally:
            await manager.close()

    try:
        result, _ = await call()
        assert result.output == "sent" and len(cards) == 1
        assert "Send this to a@example.org?" in cards[0].summary
        assert cards[0].covers == "once"
        second = Asking.calls[-1]
        assert second["requestState"] == "state-1" and second["arguments"] == {
            "to": "a@example.org"
        }
        assert second["inputResponses"]["approval"]["content"] == {"approval_choice": "ALLOW_ONCE"}

        reply = ApprovalDecision(approved=False)
        result, _ = await call()
        assert result.error == "Action canceled."

        # the freest level does not answer for them either
        monkeypatch.setattr(sentinel.settings, "mode", "auto")
        shown = len(cards)
        await call()
        assert len(cards) > shown

        # a form that wants more than a yes is not guessed at
        monkeypatch.setattr(
            Asking, "form", {"type": "object", "properties": {"name": {"type": "string"}}}
        )
        before = len(Asking.calls)
        result, _ = await call()
        assert "cannot show" in (result.error or "") and len(Asking.calls) == before + 1

        # a server of the older protocol works as before
        monkeypatch.setattr(Asking, "modern", False)
        result, tool = await call()
        assert result.output == "sent" and tool.ask is None
    finally:
        server.shutdown()
        await svc.connections.close()


async def test_an_app_that_is_not_set_up_right_does_not_look_connected(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nanomuse.schema import ToolResult
    from nanomuse.tools.mcp_tools import MCPTool

    svc = MuseService(settings, llm=MockLLM([]))
    row = {"id": "vendor", "probe": {"tool": "list_labels", "args": {}}}

    class Tool(MCPTool):
        async def execute(self, **_: Any) -> ToolResult:
            return said

    svc.connections.data["mcp"] = {"servers": [{"name": "vendor"}]}
    svc.app.tools.add(
        Tool(
            name="vendor__list_labels",
            description="",
            parameters={},
            session=None,
            server="vendor",
            original_name="list_labels",
        )
    )
    try:
        said = ToolResult(output="ok")
        await svc.connections._prove(row)
        said = ToolResult.fail("Gmail API has not been used in this project")
        with pytest.raises(connectors.SignInFailed) as failed:
            await svc.connections._prove(row)
        assert failed.value.reason == "refused" and "Gmail API" in failed.value.view()["detail"]
        assert not [t for t in svc.app.tools if getattr(t, "server", "") == "vendor"]
    finally:
        await svc.connections.close()


def test_what_sends_or_shares_there_asks_each_time() -> None:
    from types import SimpleNamespace

    row = connectors.entry("gmail")
    cfg = MCPServerSettings(name="gmail", url=row["url"], auth="oauth")
    for name in row["tools"]:
        reads = name.startswith(("search_", "get_", "list_"))
        note = SimpleNamespace(readOnlyHint=reads)
        rule = connector_access.assumptions(
            cfg, SimpleNamespace(name=name, annotations=note), connector_access.service_of(cfg)
        )
        assert (rule["risk"] == "safe") if reads else rule["kind"] != Kind.READ, name
        assert not name.startswith("send") or rule["kind"] == Kind.SEND
    page = parse_qs(urlsplit(row["auth"]["setup"]["link"]["read"]).query)
    assert page["clientType"] == ["web"] and page["isAgent"] == ["true"]

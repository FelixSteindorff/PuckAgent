"""Tool servers shared by the account's devices."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from nanomuse.cloud import CloudError
from nanomuse.config import MCPServerSettings, Settings
from nanomuse.llm import MockLLM
from nanomuse.server import create_app
from nanomuse.server import service as service_module
from nanomuse.server.service import MuseService
from nanomuse.tools.base import BaseTool, ToolResult
from nanomuse.tools.mcp_tools import MCPManager

BOX = "https://box.example/mcp"
KEYED = {"name": "mail", "url": BOX, "headers": {"Authorization": "Bearer k-1"}}


class FakeRelay:
    api_key = ""
    base_url = "https://relay.example"

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.share_new = False
        self.status = 0

    async def _request(
        self, method: str, path: str, body: Any = None, token: Any = None, headers: Any = None
    ) -> dict[str, Any]:
        if self.status:
            raise CloudError(self.status, "x", "x")
        name = path.rsplit("/", 1)[-1]
        if method == "GET":
            assert path.endswith("?kind=computer")
            rows = list(self.rows.values())
            return {"connectors": rows, "can_share": True, "share_new": self.share_new}
        if method == "DELETE":
            return {"deleted": self.rows.pop(name, None) is not None}
        device = headers["X-Nanomuse-Device"]
        self.rows[name] = {"name": name, **body, "shared": True, "device": device}
        return {"ok": True}


class Search(BaseTool):
    server: str = "mail"

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(output="")


@pytest.fixture()
def pair(settings: Settings, monkeypatch: Any) -> tuple[MuseService, FakeRelay]:
    async def connect(self: MCPManager) -> list[BaseTool]:
        server = self.servers[0].name
        return [Search(name=f"mcp__{server}__search", description="search", server=server)]

    monkeypatch.setattr(MCPManager, "connect", connect)
    settings.server.token = "secret-token"
    svc = MuseService(settings, llm=MockLLM([]))
    svc.app.vault.set(service_module.CLOUD_KEY, "nm_test")
    relay = FakeRelay()
    svc.hub.cloud = relay  # type: ignore[assignment]
    return svc, relay


def _here(svc: MuseService) -> dict[str, dict[str, Any]]:
    return {m["name"]: m for m in svc.connections.view()["mcp"] if not m["builtin"]}


async def test_a_shared_server_arrives_changes_and_leaves(pair: Any) -> None:
    svc, relay = pair
    relay.rows["mail"] = {**KEYED, "shared": True, "device": "phone-1"}
    assert await svc.hub.connectors.sync()
    assert _here(svc)["mail"]["connected"] and _here(svc)["mail"]["everywhere"]
    server = svc.settings.mcp.servers[0]
    assert "k-1" not in str(server.headers)  # the key sits in the vault
    assert svc.app.vault.resolve(server.headers["Authorization"]) == "Bearer k-1"

    relay.rows["mail"]["headers"] = {"Authorization": "Bearer k-2"}
    await svc.hub.connectors.sync()
    server = svc.settings.mcp.servers[0]
    assert svc.app.vault.resolve(server.headers["Authorization"]) == "Bearer k-2"

    del relay.rows["mail"]
    await svc.hub.connectors.sync()
    assert _here(svc) == {}
    assert not [n for n in svc.app.vault.names() if n.startswith("MCP_")]


async def test_removed_here_stays_removed_here_alone(pair: Any) -> None:
    svc, relay = pair
    relay.rows["mail"] = {**KEYED, "shared": True, "device": "phone-1"}
    await svc.hub.connectors.sync()
    assert await svc.connections.remove_mcp("mail")
    await svc.hub.connectors.sync()
    assert _here(svc) == {} and "mail" in relay.rows


async def test_the_persons_own_server_is_never_replaced(pair: Any) -> None:
    svc, relay = pair
    own = MCPServerSettings(name="house", url=BOX, headers={"Authorization": "Bearer own"})
    svc.settings.mcp.servers.append(own)
    relay.rows["mail"] = {**KEYED, "url": BOX + "/?key=1", "shared": True, "device": "phone-1"}
    relay.rows["house"] = {"name": "house", "url": "https://other.example", "shared": True}
    relay.rows["ref"] = {"name": "ref", "url": "https://x.example?k={{vault:LLM_API_KEY}}"}
    relay.rows["local"] = {"name": "local", "url": "http://127.0.0.1:1/mcp"}
    await svc.hub.connectors.sync()
    assert list(_here(svc)) == ["house"]
    assert svc.settings.mcp.servers == [own]


async def test_sharing_and_stopping(pair: Any) -> None:
    svc, relay = pair
    await svc.connections.add_mcp(dict(KEYED))
    assert relay.rows == {}  # the account does not share new ones by itself
    await svc.connections.share_mcp("mail", True)
    assert relay.rows["mail"]["headers"] == {"Authorization": "Bearer k-1"}
    assert _here(svc)["mail"]["everywhere"]
    await svc.connections.share_mcp("mail", False)
    assert relay.rows == {} and not _here(svc)["mail"]["everywhere"]

    # a new one is shared as the account shares model providers; removing it here ends that
    relay.share_new = True
    await svc.hub.connectors.sync()
    await svc.connections.remove_mcp("mail")
    await svc.connections.add_mcp(dict(KEYED))
    assert "mail" in relay.rows
    await svc.connections.remove_mcp("mail")
    assert relay.rows == {}
    await svc.connections.add_mcp({**KEYED, "share": False})
    assert relay.rows == {}


async def test_a_received_one_can_be_kept_when_sharing_stops(pair: Any) -> None:
    svc, relay = pair
    relay.rows["mail"] = {**KEYED, "shared": True, "device": "phone-1"}
    await svc.hub.connectors.sync()
    await svc.connections.share_mcp("mail", False)
    assert relay.rows == {} and "mail" in _here(svc)


async def test_what_cannot_be_shared(pair: Any) -> None:
    svc, _ = pair
    svc.settings.mcp.servers += [
        MCPServerSettings(name="cmd", command="npx"),
        MCPServerSettings(name="signin", url=BOX, auth="oauth"),
        MCPServerSettings(name="local", url="http://localhost:1/mcp"),
        MCPServerSettings(name="lost", url=BOX, headers={"X": "{{vault:GONE}}"}),
    ]
    for name in ("cmd", "signin", "local", "lost", "nobody"):
        with pytest.raises(ValueError):
            await svc.connections.share_mcp(name, True)


async def test_leaves_with_the_account_and_an_older_relay(pair: Any) -> None:
    svc, relay = pair
    relay.rows["mail"] = {**KEYED, "shared": True, "device": "phone-1"}
    await svc.hub.connectors.sync()
    await svc.hub.connectors.leave_account()
    assert _here(svc) == {} and "mail" in relay.rows
    relay.status = 404
    assert not await svc.hub.connectors.sync()
    assert svc.hub.connectors.unsupported


def test_the_route(pair: Any) -> None:
    svc, relay = pair
    client = TestClient(create_app(svc.settings, svc))
    client.headers["Authorization"] = "Bearer secret-token"
    svc.settings.mcp.servers.append(MCPServerSettings(name="mail", url=BOX))
    path = "/api/connections/mcp/mail/share"
    assert client.put(path, json={"on": True}).status_code == 200
    assert "mail" in relay.rows
    assert client.put("/api/connections/mcp/x/share", json={"on": True}).status_code == 400
    relay.status = 500
    assert client.put(path, json={"on": False}).status_code == 502

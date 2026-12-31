"""The connectors catalogue on the server: addresses, keys, programs and signing in."""

from __future__ import annotations

import json
import re
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from nanomuse import connectors
from nanomuse.config import MCPServerSettings, Settings
from nanomuse.llm import MockLLM
from nanomuse.server.api import create_app
from nanomuse.server.service import MuseService


@pytest.fixture
def world(settings: Settings) -> Iterator[tuple[MuseService, TestClient]]:
    settings.server.token = "secret-token"
    svc = MuseService(settings, llm=MockLLM([]))
    with TestClient(create_app(settings, svc), base_url="https://puck.test") as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield svc, client


def test_every_entry_makes_a_valid_server() -> None:
    listed = connectors.catalogue()
    rows = [*listed["selfHosted"], *listed["connectors"]]
    assert len({r["id"] for r in rows}) == len(rows)
    for row in rows:
        body = connectors.server_body(row, "192.168.1.5:80", "some-key")
        body.pop("secret", None)
        if "npm" in row:
            body["command"] = "node"
            assert re.fullmatch(r"\d+\.\d+\.\d+", row["npm"]["version"]), "an exact version"
        MCPServerSettings.model_validate(body).check_headers()


def test_addresses_and_keys() -> None:
    row = connectors.entry("home-assistant")
    body = connectors.server_body(row, " homeassistant.local:8123/ ", "abc")
    assert body["url"] == "http://homeassistant.local:8123/api/mcp/assist"
    assert body["headers"] == {"Authorization": "Bearer abc"}
    for bad in ("", "ftp://x", "http://user:pw@x", "http://x/?a=1"):
        with pytest.raises(ValueError):
            connectors.server_body(row, bad, "abc")
    with pytest.raises(ValueError):
        connectors.server_body(row, "http://x", " ")
    # a key that rides in the address goes through the vault
    body = connectors.server_body(connectors.entry("amap"), key="abc")
    assert "abc" not in body["url"] and body["secret"] == ("MCP_AMAP_KEY", "abc")


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in for npm is a shell script")
async def test_a_program_is_installed_once_and_kept_in_its_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = connectors.entry("miniflux")
    spec = row["npm"]
    npm = tmp_path / "npm"
    npm.write_text(
        '#!/bin/sh\necho "$@" >> "$0.log"\nenv >> "$0.env"\n'
        f"mkdir -p node_modules/{spec['package']}/dist\n"
        f"touch node_modules/{spec['package']}/{spec['main']}\n"
    )
    npm.chmod(0o755)
    monkeypatch.setattr(connectors.shutil, "which", lambda name: str(tmp_path / name))
    monkeypatch.setenv("SOME_API_KEY", "do-not-pass-on")
    for _ in range(2):
        command, args = await connectors.install(row, tmp_path / "programs")
    calls = (tmp_path / "npm.log").read_text().splitlines()
    assert len(calls) == 1 and "--ignore-scripts" in calls[0]
    assert calls[0].endswith(f"{spec['package']}@{spec['version']}")
    assert "do-not-pass-on" not in (tmp_path / "npm.env").read_text()
    folder = tmp_path / "programs" / "miniflux"
    assert command == str(tmp_path / "node")
    assert args[:2] == ["--permission", f"--allow-fs-read={folder}"]
    monkeypatch.setattr(connectors.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="Node"):
        await connectors.install(row, tmp_path / "programs")


def test_the_api_lists_and_refuses(world: tuple[MuseService, TestClient]) -> None:
    _, client = world
    listed = client.get("/api/connectors").json()
    assert {"home-assistant", "opentodo", "paperless"} <= {r["id"] for r in listed["selfHosted"]}
    assert listed["added"] == []
    assert client.post("/api/connectors/nope", json={}).status_code == 404
    assert client.post("/api/connectors/paperless", json={"address": "x"}).status_code == 400
    assert client.post("/api/connectors/asana", json={}).status_code == 400  # wants an own app
    del client.headers["Authorization"]
    assert client.get("/api/connectors").status_code == 401


class Vendor(BaseHTTPRequestHandler):
    """An MCP server with a sign-in, as small as it gets."""

    seen: list[str] = []

    def _json(self, body: Any, status: int = 200, **headers: str) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(raw)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"  # type: ignore[attr-defined]

    def do_GET(self) -> None:
        if "oauth-protected-resource" in self.path:
            self._json({"resource": self.base + "/mcp", "authorization_servers": [self.base]})
        elif "oauth-authorization-server" in self.path or "openid-configuration" in self.path:
            self._json(
                {
                    "issuer": self.base,
                    "authorization_endpoint": self.base + "/authorize",
                    "token_endpoint": self.base + "/token",
                    "registration_endpoint": self.base + "/register",
                    "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"],
                }
            )
        else:
            self._json({}, 405)

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
        if self.path == "/register":
            self._json({**json.loads(raw), "client_id": "client-1"}, 201)
        elif self.path == "/token":
            form = parse_qs(raw)
            if form["code"] != ["good"]:
                bad = {"error": "invalid_client", "error_description": "no such client"}
                self._json(bad, 400)
                return
            self._json({"access_token": "tok-1", "token_type": "Bearer", "expires_in": 3600})
        elif self.headers.get("authorization") != "Bearer tok-1":
            where = f'Bearer resource_metadata="{self.base}/.well-known/oauth-protected-resource"'
            self._json({}, 401, WWW_Authenticate=where)
        else:
            call = json.loads(raw)
            Vendor.seen.append(call["method"])
            if "id" not in call:
                self._json({}, 202)
                return
            result: dict[str, Any] = {
                "protocolVersion": call.get("params", {}).get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "vendor", "version": "1"},
            }
            if call["method"] == "tools/list":
                tool = {"name": "find", "inputSchema": {"type": "object"}}
                names = ("rarely_needed", "send_message")
                result = {"tools": [tool, *({**tool, "name": n} for n in names)]}
            elif call["method"] == "tools/call":
                result = {"content": [{"type": "text", "text": "found"}]}
            self._json({"jsonrpc": "2.0", "id": call["id"], "result": result})

    def log_message(self, *_: Any) -> None:
        pass


def test_signing_in_connects_the_service(
    world: tuple[MuseService, TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("mcp.client.oauth")
    svc, client = world
    server = ThreadingHTTPServer(("127.0.0.1", 0), Vendor)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    row = {
        "id": "vendor",
        "name": "Vendor",
        "url": f"http://127.0.0.1:{server.server_port}/mcp",
        "auth": {"kind": "oauth"},
        "tools": ["find"],
    }
    monkeypatch.setattr(connectors, "entry", lambda _id: row)
    try:
        plain = {"Origin": "http://puck.test"}
        refused = client.post("/api/connectors/vendor", json={}, headers=plain)
        assert refused.status_code == 400 and "https://" in refused.json()["detail"]
        started = client.post(
            "/api/connectors/vendor", json={}, headers={"Origin": "https://puck.test"}
        )
        assert started.status_code == 200, started.text
        page = urlsplit(started.json()["sign_in"])
        asked = {k: v[0] for k, v in parse_qs(page.query).items()}
        back = urlsplit(asked["redirect_uri"])
        assert page.path == "/authorize" and back.netloc == "puck.test"
        del client.headers["Authorization"]  # the vendor's redirect carries only the cookie
        returned = {
            "code": "good",
            "state": asked["state"],
            "iss": f"http://127.0.0.1:{server.server_port}",
        }
        cookies = dict(client.cookies)
        client.cookies.clear()
        stranger = client.get(back.path, params=returned, follow_redirects=False)
        assert "connector=failed" in stranger.headers["location"]
        client.headers["Authorization"] = "Bearer secret-token"
        assert client.get("/api/connectors").json()["failure"]["why"] == "session"
        for name, value in cookies.items():
            client.cookies.set(name, value)
        done = client.get(back.path, params=returned, follow_redirects=False)
        assert done.headers["location"] == "/?connector=vendor#connections"
        client.headers["Authorization"] = "Bearer secret-token"
        assert client.get("/api/connectors").json()["added"] == ["vendor"]
        names = [t.original_name for t in svc.app.tools if getattr(t, "server", "") == "vendor"]
        assert names == ["find"]
        kept = (svc.data_dir / "app-settings.json").read_text() + str(svc.app.vault.names())
        assert "tok-1" not in kept
        assert client.get("/api/connectors").json()["reading_only"] == ["vendor"]
        assert client.get("/api/connectors").json()["failure"] is None

        # once more, with more allowed: now what sends is there too
        del row["tools"]  # type: ignore[arg-type]
        origin = {"Origin": "https://puck.test"}
        for code, extra in (
            ("bad", {}),
            ("", {"error": "access_denied"}),
            ("good", {}),
        ):
            started = client.post(
                "/api/connectors/vendor", json={"access": "write"}, headers=origin
            )
            page = parse_qs(urlsplit(started.json()["sign_in"]).query)
            back = urlsplit(page["redirect_uri"][0])
            answer = {**returned, "code": code, "state": page["state"][0], **extra}
            client.get(back.path, params=answer, follow_redirects=False)
            why = (client.get("/api/connectors").json()["failure"] or {}).get("why")
            assert why == {"bad": "credentials", "": "cancelled", "good": None}[code]
            if code != "good":  # what was connected before is still there
                assert client.get("/api/connectors").json()["reading_only"] == ["vendor"]
        listed = client.get("/api/connectors").json()
        assert listed["reading_only"] == [] and listed["added"] == ["vendor"]
        names = [t.original_name for t in svc.app.tools if getattr(t, "server", "") == "vendor"]
        assert names == ["find", "rarely_needed", "send_message"]
    finally:
        server.shutdown()


async def test_a_phone_connects_a_service_for_the_server(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("mcp.client.oauth")
    svc = MuseService(settings, llm=MockLLM([]))
    monkeypatch.setattr(type(svc.hub.chats), "offered", property(lambda _self: True))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Vendor)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    row = {"id": "vendor", "name": "Vendor", "url": base + "/mcp", "auth": {"kind": "oauth"}}
    monkeypatch.setattr(connectors, "entry", lambda _id: row)

    async def ask(action: str, sender: str = "phone-1", **args: Any) -> tuple[str, Any]:
        out: list[tuple[str, Any]] = []

        async def result(body: Any) -> None:
            out.append(("ok", body))

        async def fail(code: str, message: str = "") -> None:
            out.append((code, message))

        call = SimpleNamespace(
            action=action, args=args, sender_id=sender, sender_name="Phone", result=result
        )
        call.fail = fail
        await svc.hub.on_call(call)  # type: ignore[arg-type]
        return out[0]

    phone = "http://localhost:54546"
    try:
        assert "connector.start" in svc.hub._extra_actions()
        for elsewhere in ("https://elsewhere.example", "http://localhost:54546.example.org"):
            code, _ = await ask("connector.start", id="vendor", origin=elsewhere)
            assert code == "failed"
        _, started = await ask("connector.start", id="vendor", origin=phone)
        asked = {k: v[0] for k, v in parse_qs(urlsplit(started["sign_in"]).query).items()}
        assert asked["redirect_uri"].startswith(phone + "/")
        back = f"{asked['redirect_uri']}?code=good&state={asked['state']}&iss={base}"
        code, _ = await ask("connector.finish", "phone-2", url=back)
        assert code.startswith("sign_in_")
        assert await ask("connector.finish", url=back) == ("ok", {"connected": "vendor"})
        _, listed = await ask("connector.list")
        assert listed["added"] == ["vendor"] and listed["reading_only"] == ["vendor"]
        assert "tok-1" not in json.dumps(listed)
        assert await ask("connector.remove", id="vendor") == ("ok", {"removed": True})
    finally:
        server.shutdown()
        await svc.connections.close()


def test_the_web_app_has_every_reason_in_its_languages() -> None:
    folder = Path(__file__).parent.parent / "web" / "src" / "i18n"
    for name in ("de.ts", "zh-CN.ts", "ja.ts"):
        text = (folder / name).read_text("utf-8")
        for sentence in connectors.SIGN_IN_WHY.values():
            assert json.dumps(sentence) + ":" in text, (name, sentence)

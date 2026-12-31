"""An access that runs out: renewed with one's own app at the vendor, or said plainly."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from nanomuse import connectors
from nanomuse.config import Settings
from nanomuse.llm.mock import MockLLM
from nanomuse.server.service import MuseService
from tests.test_connectors import Vendor


class Hourglass(Vendor):
    """Like GitHub: the secret in the body and nowhere else, refusals with status 200, a new
    refresh token with every renewal, and no word about client registration."""

    asked: list[dict[str, str]] = []
    valid = "ref-0"
    refuse: dict[str, str] | None = None
    down = False

    def do_POST(self) -> None:
        cls = Hourglass
        if self.path != "/token":
            token = (self.headers.get("authorization") or "").removeprefix("Bearer ")
            if token == cls.valid.replace("ref", "tok"):
                self.headers.replace_header("authorization", "Bearer tok-1")
            super().do_POST()
            return
        raw = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
        form = {k: v[0] for k, v in parse_qs(raw).items()}
        cls.asked.append({**form, "header": self.headers.get("authorization") or ""})
        if cls.down:
            self._json({}, 503)
        elif form.get("client_secret") != "secret-1":
            self._json({"error": "incorrect_client_credentials"})
        elif cls.refuse:
            self._json(cls.refuse)
        elif form["grant_type"] == "refresh_token" and form["refresh_token"] != cls.valid:
            self._json({"error": "bad_refresh_token"})
        else:
            n = int(cls.valid[4:]) + 1
            cls.valid = f"ref-{n}"
            self._json(
                {
                    "access_token": f"tok-{n}",
                    "token_type": "bearer",
                    "expires_in": 1,  # over in a moment, as eight hours are at GitHub
                    "refresh_token": cls.valid,
                }
            )


@pytest.fixture()
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    pytest.importorskip("mcp.client.oauth")
    Hourglass.asked, Hourglass.valid = [], "ref-0"
    Hourglass.refuse, Hourglass.down = None, False
    server = ThreadingHTTPServer(("127.0.0.1", 0), Hourglass)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    row = {
        "id": "vendor",
        "name": "Vendor",
        "url": f"http://127.0.0.1:{server.server_port}/mcp",
        "auth": {"kind": "oauth", "clientIdRequired": True},
    }
    monkeypatch.setattr(connectors, "entry", lambda _id: row)
    yield row
    server.shutdown()


async def _connected(settings: Settings, row: dict[str, Any]) -> MuseService:
    svc = MuseService(settings, llm=MockLLM([]))
    begun = await svc.connections.connect_service(
        "vendor",
        client_id="client-1",
        client_secret="secret-1",
        access="write",
        origin="https://puck.test",
        session="browser",
    )
    state = parse_qs(urlsplit(begun["sign_in"]).query)["state"][0]
    back = f"https://puck.test{connectors.FIXED_CALLBACK}?code=good&state={state}"
    await svc.connections.finish_sign_in(f"{back}&iss={row['url'][:-4]}", "browser")
    return svc


def _tool(svc: MuseService) -> Any:
    return next(t for t in svc.app.tools if getattr(t, "original_name", "") == "find")


async def test_an_access_is_renewed_with_the_app_of_ones_own(
    settings: Settings, vendor: dict[str, Any]
) -> None:
    svc = await _connected(settings, vendor)
    try:
        before = len(Hourglass.asked)
        for _ in range(2):
            await asyncio.sleep(1.1)
            assert (await _tool(svc).execute()).error is None
        renewals = Hourglass.asked[before:]
        assert len(renewals) >= 2
        for form in Hourglass.asked:
            assert form["client_id"] == "client-1" and form["client_secret"] == "secret-1"
            assert form["header"] == ""  # client_secret_post, never Basic
        used = [f["refresh_token"] for f in Hourglass.asked if f["grant_type"] == "refresh_token"]
        assert len(used) == len(set(used))  # each one is good for one renewal only
    finally:
        await svc.connections.close()


@pytest.mark.parametrize("code", ["bad_refresh_token", "invalid_grant", "invalid_client"])
async def test_an_ended_sign_in_is_said_in_words(
    settings: Settings, vendor: dict[str, Any], monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    svc = await _connected(settings, vendor)
    told: list[tuple[str, str]] = []
    monkeypatch.setattr(svc.push, "notify", lambda title, body, **_: told.append((title, body)))
    try:
        assert (await svc.connections.connectors_list())["ended"] == []
        Hourglass.refuse = {"error": code}
        await asyncio.sleep(1.1)
        for _ in range(2):
            said = (await _tool(svc).execute()).error or ""
            assert "has ended" in said and "Connectors" in said and code not in said
        assert (await svc.connections.connectors_list())["ended"] == ["vendor"]
        assert len(told) == 1 and "Vendor" in told[0][0]  # once, not with every call
    finally:
        await svc.connections.close()
    # and after a restart, when the service does not even open
    again = MuseService(settings, llm=MockLLM([]))
    monkeypatch.setattr(again.push, "notify", lambda title, body, **_: told.append((title, body)))
    try:
        assert again.app.mcp is not None and await again.app.mcp.connect() == []
        assert (await again.connections.connectors_list())["ended"] == ["vendor"]
        assert len(told) == 2
    finally:
        await again.app.mcp.close()
        await again.connections.close()


async def test_a_service_that_is_down_keeps_the_sign_in(
    settings: Settings, vendor: dict[str, Any]
) -> None:
    svc = await _connected(settings, vendor)
    try:
        Hourglass.down = True
        await asyncio.sleep(1.1)
        assert "Try again in a few minutes" in ((await _tool(svc).execute()).error or "")
        assert (await svc.connections.connectors_list())["ended"] == []
    finally:
        await svc.connections.close()

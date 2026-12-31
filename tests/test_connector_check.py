"""Asking a service before it is connected (nanomuse/connector_check.py)."""

from __future__ import annotations

import ssl
from typing import Any

import httpx
import pytest

from nanomuse import connector_check, connectors
from nanomuse.connector_check import ConnectFailed


async def ask(service: str, address: str, answer: Any, key: str = "k") -> dict[str, Any]:
    row = connectors.entry(service)
    body = connectors.server_body(row, address, key)
    await connector_check.check(row, body, transport=httpx.MockTransport(answer))
    return body


async def why(service: str, answer: Any) -> str:
    with pytest.raises(ConnectFailed) as failed:
        await ask(service, "http://home:1", answer)
    assert failed.value.text == connector_check.WHY[failed.value.reason]
    return failed.value.reason


@pytest.mark.parametrize("service", ["paperless", "miniflux", "audiobookshelf", "opentodo"])
async def test_what_a_refusal_means(service: str) -> None:
    def no(status: int) -> Any:
        return lambda request: httpx.Response(status)

    assert await why(service, no(401)) == "key"
    assert await why(service, no(403)) == "key"
    assert await why(service, no(404)) == "missing"
    assert await why(service, no(502)) == "trouble"

    def silent(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nobody there")

    def distrusted(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no") from ssl.SSLCertVerificationError("self-signed")

    assert await why(service, silent) == "unreachable"
    assert await why(service, distrusted) == "certificate"


async def test_the_key_rides_the_way_each_service_wants_it() -> None:
    seen: list[httpx.Request] = []

    def yes(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    await ask("paperless", "http://home:8000", yes)
    await ask("miniflux", "http://home:8080/rss", yes)
    await ask("opentodo", "http://home:8080", yes)
    assert seen[0].headers["authorization"] == "Token k"
    assert seen[1].headers["x-auth-token"] == "k" and seen[1].url.path == "/rss/v1/me"
    assert (seen[2].method, seen[2].url.path) == ("POST", "/mcp")


async def test_an_older_home_assistant_and_a_whole_address() -> None:
    def older(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if request.url.path == "/api/mcp" else 404, json={})

    assert (await ask("home-assistant", "home:8123", older))["url"] == "http://home:8123/api/mcp"

    def newer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    body = await ask("home-assistant", "home:8123", newer)
    assert body["url"] == "http://home:8123/api/mcp/assist"
    # somebody copied the address of everything Home Assistant offers
    body = await ask("home-assistant", "http://home:8123/api/mcp", newer)
    assert body["url"] == "http://home:8123/api/mcp"


async def test_a_proxy_that_moves_to_https_and_one_that_moves_elsewhere() -> None:
    keys: list[str] = []

    def proxy(to: str) -> Any:
        def answer(request: httpx.Request) -> httpx.Response:
            keys.append(request.url.host)
            if request.url.scheme == "https":
                return httpx.Response(200, json={})
            return httpx.Response(301, headers={"location": f"https://{to}{request.url.path}"})

        return answer

    body = await ask("opentodo", "http://todo.example.org", proxy("todo.example.org"))
    assert body["url"] == "https://todo.example.org/mcp"
    with pytest.raises(ConnectFailed):
        await ask("opentodo", "http://todo.example.org", proxy("other.example.org"))
    assert "other.example.org" not in keys, "the key goes to no other host"


async def test_a_vendor_that_dislikes_the_question_is_still_connected() -> None:
    row = next(r for r in connectors.catalogue()["connectors"] if r["auth"]["kind"] == "key")
    await ask(row["id"], "", lambda request: httpx.Response(406))
    with pytest.raises(ConnectFailed):
        await ask(row["id"], "", lambda request: httpx.Response(401))

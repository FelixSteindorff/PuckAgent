"""Is the service there, and does it take the key? Asked once before anything is saved.

Without this a wrong key looked like a connection: the programs that speak for Paperless or
Miniflux start and list their tools whatever the key is, and the first question in the chat
failed. An endpoint that did not answer was one sentence about the server's log. So the
address is asked first, with the key, and what came back is put into words with a way out.
Nothing is changed before the answer is good, so a connection that works stays as it is.
"""

from __future__ import annotations

import ssl
from typing import Any
from urllib.parse import urlsplit

import httpx

WHY = {
    "unreachable": (
        "Nothing answers at this address. Check the address and the port, and whether the "
        "service is running. Your Puck server must be able to reach it itself; names that end in "
        ".local often work only on your own devices, so use the number address then."
    ),
    "certificate": (
        "Your Puck server does not trust the certificate of this address. In your own network "
        "you can use the address with http, otherwise the service needs a trusted certificate."
    ),
    "key": (
        "The service does not accept this key. Copy it again completely, or create a new one there."
    ),
    "missing": (
        "Something answers at this address, but not what Puck needs. Check the address, and "
        "whether access for assistants is switched on there."
    ),
    "trouble": "The service answers, but reports an error of its own. Please try again later.",
    "tools": (
        "The service accepts the key, but the connection did not come about. Please try again; "
        "if it stays that way, the server's log says more."
    ),
}
TIMEOUT = 12.0
_HELLO = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "puck", "version": "1"},
    },
}


class ConnectFailed(RuntimeError):
    """A connection that came to nothing; ``reason`` is a key of :data:`WHY`."""

    def __init__(self, reason: str, message: str = ""):
        super().__init__(message[:300])
        self.reason = reason

    @property
    def text(self) -> str:
        return WHY[self.reason]


def _is_certificate(exc: BaseException | None) -> bool:
    while exc is not None:
        if isinstance(exc, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY" in str(exc):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _refusal(status: int) -> str:
    """The word for an answer that is no good, or nothing."""
    if status in (401, 403):
        return "key"
    if status >= 500:
        return "trouble"
    return "missing" if status >= 300 else ""


def _moved(asked: str, answer: httpx.Response) -> str:
    """The same host's other address for the same page: a proxy that sends http to https."""
    if not answer.is_redirect or "location" not in answer.headers:
        return ""
    there = str(answer.url.join(answer.headers["location"]))
    old, new = urlsplit(asked), urlsplit(there)
    same = old.hostname == new.hostname and old.path == new.path
    return there if same and (old.scheme, new.scheme) == ("http", "https") else ""


async def _ask(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], hello: bool
) -> tuple[int, str]:
    """The status and the address that gave it. Only the head is read: an endpoint may answer
    with a stream that stays open."""
    for _ in range(2):
        request = client.build_request(
            "POST" if hello else "GET", url, headers=headers, json=_HELLO if hello else None
        )
        answer = await client.send(request, stream=True)
        try:
            if other := _moved(url, answer):
                url = other
                continue
            status = answer.status_code
            if session := answer.headers.get("mcp-session-id"):
                # this was a question, not a visit
                await _leave(client, url, {**headers, "mcp-session-id": session})
            return status, url
        finally:
            await answer.aclose()
    return 310, url


async def _leave(client: httpx.AsyncClient, url: str, headers: dict[str, str]) -> None:
    try:
        await client.delete(url, headers=headers)
    except httpx.HTTPError:
        pass


async def check(
    row: dict[str, Any], body: dict[str, Any], *, transport: httpx.AsyncBaseTransport | None = None
) -> None:
    """Ask the service of ``body`` (from :func:`connectors.server_body`) and correct its address
    where the service itself names the right one. Raises :class:`ConnectFailed`."""
    at_home = "auth" not in row
    mcp = {"Accept": "application/json, text/event-stream"}
    async with httpx.AsyncClient(
        timeout=TIMEOUT, transport=transport, trust_env=not at_home
    ) as client:
        try:
            if "npm" in row:
                spec = row["npm"]
                env, probe = spec["env"], spec["check"]
                key = {probe["header"]: probe["prefix"] + body["env"][env["key"]]}
                asked = body["env"][env["address"]] + probe["path"]
                status, url = await _ask(client, asked, key, hello=False)
                body["env"][env["address"]] = url.removesuffix(probe["path"])
            else:
                url = body["url"]
                if secret := body.get("secret"):
                    url = url.replace("{{vault:" + secret[0] + "}}", secret[1])
                headers = {**mcp, **(body.get("headers") or {})}
                status, found = await _ask(client, url, headers, hello=True)
                older = row.get("olderPath")
                if status == 404 and older and url.endswith(row["path"]):
                    url = found.removesuffix(row["path"]) + older
                    status, found = await _ask(client, url, headers, hello=True)
                if at_home:
                    body["url"] = found
        except httpx.InvalidURL as exc:
            raise ConnectFailed("unreachable", str(exc)) from exc
        except httpx.HTTPError as exc:
            why = "certificate" if _is_certificate(exc) else "unreachable"
            raise ConnectFailed(why, type(exc).__name__) from exc
    why = _refusal(status)
    # a vendor's own endpoint may not like this short question; only a clear no counts there
    if why and (at_home or why == "key"):
        raise ConnectFailed(why, f"HTTP {status}")


__all__ = ["WHY", "ConnectFailed", "check"]

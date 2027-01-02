"""Tool servers shared by the account's devices (``/v1/me/connectors``, Hub ``connectors`` frames).

A connection set up on one device can be shared with all of them: the relay keeps its address
and key encrypted, and every device of the account connects to it, also one that is installed
anew. A server the relay's operator set up for a kind of device comes the same way.

Shared are HTTP servers with a key or none. Not shared: a command (it runs on this machine
alone), a server on this machine's loopback address, and an OAuth sign-in, whose refresh token
changes with every use, so that two holders would sign each other out.

What the person has here themselves stays theirs: a server of the same name or address is
never replaced, and one they changed or removed stays that way until it is shared anew.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING, Any

from nanomuse.cloud import CloudError
from nanomuse.hub.provider_sync import AccountSync, is_loopback, normalized
from nanomuse.logger import logger

if TYPE_CHECKING:
    from nanomuse.config import MCPServerSettings
    from nanomuse.hub.service import HubService

PATH = "/v1/me/connectors"
STATE_KEY = "connector_sync"


def address(url: str) -> str:
    """The server without its query, where a key may ride."""
    try:
        return normalized(url.split("#")[0].split("?")[0])
    except ValueError:
        return url


def shared_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._")[:64] or "server"


class ConnectorSync(AccountSync):
    LABEL = "connector-sync"

    def __init__(self, hub: HubService) -> None:
        super().__init__(hub)
        self.rows: list[dict[str, Any]] = []
        self.can_share = False
        self.share_new = False

    @property
    def connections(self) -> Any:
        return self.hub.svc.connections

    def _applied(self) -> dict[str, str]:
        """Name here → what was last taken from the account under it. No key is in it."""
        applied: dict[str, str] = self.hub.data.setdefault(STATE_KEY, {})
        return applied

    def forget(self) -> None:
        self.unsupported = self.can_share = self.share_new = False
        self.rows = []
        if self.hub.data.pop(STATE_KEY, None) is not None:
            self.hub._save()

    async def leave_account(self) -> None:
        """Signed out: the account's servers and their keys leave with it."""
        self._applying = True
        try:
            for name in list(self.hub.data.get(STATE_KEY) or {}):
                await self.connections.remove_mcp(name)
        finally:
            self._applying = False
        self.forget()

    # ------------------------------------------------------------------ what is here
    def _url(self, server: MCPServerSettings) -> str:
        return str(self.hub.svc.app.vault.resolve(server.url or "", strict=False) or "")

    def shareable(self, server: MCPServerSettings) -> bool:
        url = self._url(server)
        # only an address and its headers travel: another device would not know the tool is
        # there only when asked
        here_alone = server.auth == "oauth" or bool(server.service) or server.asks_apart
        here_alone = here_alone or not all(
            self.hub.svc.app.sources.automatic(s.id)
            for s in self.hub.svc.app.sources.all()
            if s.server == server.name
        )
        return bool(url) and not here_alone and not is_loopback(url)

    def is_shared(self, server: MCPServerSettings) -> bool:
        return self._row(server) is not None

    def _row(self, server: MCPServerSettings) -> dict[str, Any] | None:
        here = address(self._url(server))
        return next((r for r in self.rows if r.get("shared") and address(r["url"]) == here), None)

    # ------------------------------------------------------------------ sharing
    async def share(self, name: str, on: bool) -> None:
        """Share a server of this device with the others, or stop it."""
        server = next((m for m in self.hub.settings.mcp.servers if m.name == name), None)
        if server is None:
            raise ValueError("no such server")
        await self.sync()
        if not self.can_share:
            raise ValueError("sharing needs a signed-in account and a relay that supports it")
        row = self._row(server)
        if on:
            if not self.shareable(server):
                raise ValueError("this server works on this device alone and cannot be shared")
            vault = self.hub.svc.app.vault
            headers = {k: str(vault.resolve(v, strict=False)) for k, v in server.headers.items()}
            if any(vault.has_placeholders(v) for v in [self._url(server), *headers.values()]):
                raise ValueError("the key of this server cannot be read right now")
            key = str(row["name"]) if row else self._free_name(shared_name(name))
            body = {"url": self._url(server), "headers": headers, "label": name}
            await self._request("PUT", f"{PATH}/{key}", body)
        elif row:
            # it stays here as a server of this device's own
            self._applied().pop(name, None)
            self.hub._save()
            await self._request("DELETE", f"{PATH}/{row['name']}")
        await self.sync()

    def _free_name(self, name: str) -> str:
        taken = {r["name"] for r in self.rows}
        free, n = name, 2
        while free in taken:
            free, n = f"{name[:60]}-{n}", n + 1
        return free

    async def removed(self, server: MCPServerSettings) -> None:
        """Removed here by the person: shared from this device, it leaves the others too."""
        row = self._row(server)
        if row and self.hub.signed_in and row.get("device") == self.hub.device_id:
            await self._request("DELETE", f"{PATH}/{row['name']}")
            self.rows.remove(row)

    # ------------------------------------------------------------------ one round
    async def sync(self) -> bool:
        async with self._lock:
            if self.unsupported or not self.hub.signed_in:
                return False
            try:
                reply = await self._request("GET", f"{PATH}?kind=computer")
            except CloudError as exc:
                if exc.status == 404:  # a relay without it
                    self.unsupported = True
                    return False
                raise
            self.rows = [
                r
                for r in reply.get("connectors") or []
                if isinstance(r, dict) and isinstance(r.get("url"), str) and r.get("name")
            ]
            self.can_share = bool(reply.get("can_share"))
            self.share_new = bool(reply.get("share_new"))
            self._applying = True
            try:
                await self._take()
            finally:
                self._applying = False
            self.hub.svc.connections._publish()
            return True

    async def _take(self) -> None:
        applied = self._applied()
        vault = self.hub.svc.app.vault
        names: set[str] = set()
        for row in self.rows:
            name, url = str(row["name"]), str(row["url"])
            headers = {str(k): str(v) for k, v in (row.get("headers") or {}).items()}
            names.add(name)
            mark = hashlib.sha256(json.dumps([url, headers], sort_keys=True).encode()).hexdigest()
            if applied.get(name) == mark:
                continue
            # a reference would be filled in from this device's own vault
            if is_loopback(url) or any(vault.has_placeholders(v) for v in [url, *headers.values()]):
                continue
            servers = self.hub.settings.mcp.servers
            others = [m for m in servers if name not in applied or m.name != name]
            if any(m.name == name or address(self._url(m)) == address(url) for m in others):
                continue  # the person's own
            applied[name] = mark
            self.hub._save()
            try:
                await self.connections.add_mcp({"name": name, "url": url, "headers": headers})
            except (ValueError, RuntimeError) as exc:
                logger.warning("the shared connection {} is not there yet: {}", name, exc)
        for name in [n for n in applied if n not in names]:
            del applied[name]
            self.hub._save()
            await self.connections.remove_mcp(name)

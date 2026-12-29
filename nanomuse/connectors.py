"""The connectors catalogue on the server: services to connect with a button instead of a URL.

``connectors.json`` is written from the desktop's catalogue (``scripts/connectors-json.mjs``).
Three kinds of entry end up as an ordinary MCP server in the settings:

- a vendor's hosted server, open or with a key, or signed in to over OAuth in the web app;
- a service of the person's own whose MCP endpoint is part of it (``path`` below its address);
- a service of the person's own without one: a small published Node program (``npm``, always an
  exact version) that this runtime installs and starts, with the address and the key in its
  environment. It is installed without running package scripts and may read nothing but its own
  folder, so it does not get to the vault or the workspace next to it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from nanomuse.logger import logger
from nanomuse.vault import CredentialVault

STORE_KEY = "MCP_OAUTH_STORE_KEY"
CALLBACK = "/api/connectors/oauth/{issuer_hash}/callback"
FIXED_CALLBACK = "/api/connectors/oauth/callback"
USER = "owner"
INSTALL_TIMEOUT = 180.0


@lru_cache(maxsize=1)
def catalogue() -> dict[str, Any]:
    raw = Path(__file__).with_name("connectors.json").read_text("utf-8")
    return dict(json.loads(raw))


def entry(connector_id: str) -> dict[str, Any]:
    for row in [*catalogue()["selfHosted"], *catalogue()["connectors"]]:
        if row["id"] == connector_id:
            return dict(row)
    raise KeyError(connector_id)


def clean_address(value: str) -> str:
    """The base address of a service of the person's own, without a slash at the end."""
    text = value.strip().rstrip("/")
    if text and "://" not in text:
        text = "http://" + text
    parts = urlsplit(text)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
    ):
        raise ValueError("The address must look like http://192.168.1.10:8080")
    return text


def server_body(row: dict[str, Any], address: str = "", key: str = "") -> dict[str, Any]:
    """The MCP server settings for one entry. ``npm`` entries still need :func:`install`."""
    key = key.strip()
    body: dict[str, Any] = {"name": row["id"], "reads_private_data": True}
    if row.get("tools"):
        body["only_tools"] = list(row["tools"])
    if "npm" in row:
        if not key:
            raise ValueError("This service needs a key")
        env = row["npm"]["env"]
        body["env"] = {
            env["address"]: clean_address(address),
            env["key"]: key,
            **(env.get("extra") or {}),
        }
        return body
    if "path" in row:
        if not key:
            raise ValueError("This service needs a key")
        body["url"] = clean_address(address) + row["path"]
        body["headers"] = {"Authorization": f"Bearer {key}"}
        return body
    auth = row["auth"]
    body["url"] = row["url"]
    if auth["kind"] == "key":
        if not key:
            raise ValueError("This service needs a key")
        if auth.get("query"):
            # the address is kept in plain sight; the key is not
            body["secret"] = (f"MCP_{row['id'].upper().replace('-', '_')}_KEY", quote(key))
            mark = "&" if "?" in row["url"] else "?"
            body["url"] += f"{mark}{auth['query']}={{{{vault:{body['secret'][0]}}}}}"
        else:
            body["headers"] = {auth.get("header") or "Authorization": auth.get("prefix", "") + key}
    elif auth["kind"] == "oauth":
        body["auth"] = "oauth"
    elif auth["kind"] == "none":
        body["reads_private_data"] = False
    return body


async def install(row: dict[str, Any], root: Path) -> tuple[str, list[str]]:
    """Put the entry's program under ``root`` and return the command that starts it."""
    npm, node = shutil.which("npm"), shutil.which("node")
    if npm is None or node is None:
        raise ValueError("This connector needs Node.js 24 or newer on the server")
    spec = row["npm"]
    folder = (root / row["id"]).resolve()
    main = folder / "node_modules" / spec["package"] / spec["main"]
    marker = folder / "installed"
    wanted = f"{spec['package']}@{spec['version']}"
    if not (main.is_file() and marker.is_file() and marker.read_text("utf-8") == wanted):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        # the runtime's own environment holds credentials; npm gets none of it
        keep = ("PATH", "LANG", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "https_proxy", "http_proxy")
        env = {k: v for k in keep if (v := os.environ.get(k))}
        process = await asyncio.create_subprocess_exec(
            npm,
            *("install", "--prefix", str(folder), "--cache", str(folder / ".npm")),
            *("--ignore-scripts", "--omit=dev", "--no-audit", "--no-fund", "--save-exact", wanted),
            cwd=folder,
            env={**env, "HOME": str(folder)},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, err = await asyncio.wait_for(process.communicate(), INSTALL_TIMEOUT)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise RuntimeError(f"Installing {wanted} took too long") from None
        if process.returncode or not main.is_file():
            logger.warning("npm install {}: {}", wanted, err.decode("utf-8", "replace")[-800:])
            raise RuntimeError(f"{wanted} could not be installed (see the server log)")
        shutil.rmtree(folder / ".npm", ignore_errors=True)
        marker.write_text(wanted, "utf-8")
    return node, ["--permission", f"--allow-fs-read={folder}", str(main)]


class SignIns:
    """OAuth for MCP servers: starting a sign-in from the web app, finishing it on the way back
    and handing the connection its token afterwards. Tokens are kept encrypted beside the vault;
    the key for them is in the vault."""

    def __init__(self, data_dir: Path, vault: CredentialVault):
        self.vault = vault
        self.folder = data_dir / "mcp-oauth"
        self._app: Any = None

    @property
    def supported(self) -> bool:
        try:
            import mcp.client.oauth  # noqa: F401
        except ImportError:
            return False
        return True

    def _client_name(self, url: str) -> str:
        host = re.sub(r"[^A-Z0-9]", "_", (urlsplit(url).hostname or "").upper())
        return f"MCP_OAUTH_CLIENT_{host}"

    def registered(self, url: str) -> bool:
        return self._client_name(url) in self.vault.names()

    async def _settings(self, context: Any) -> Any:
        """The app the person registered with the vendor, where the vendor wants one."""
        from mcp.client.oauth import RegisteredClient, ServerSettings

        name = self._client_name(context.server_url)
        if name not in self.vault.names():
            return None
        saved = json.loads(self.vault.get(name) or "{}")
        return ServerSettings(
            client=RegisteredClient(
                issuer=saved["issuer"],
                client_id=saved["client_id"],
                client_secret=saved.get("client_secret") or None,
            ),
            allow_fixed_redirect_uri=True,
        )

    @property
    def app(self) -> Any:
        if self._app is None:
            if not self.supported:
                raise ValueError("Upgrade the Python mcp package to sign in to this service.")
            from mcp.client.oauth import FileOAuthStore, OAuthApp

            if STORE_KEY not in self.vault.names():
                self.vault.set(STORE_KEY, secrets.token_hex(32))
            self._app = OAuthApp(
                "Puck",
                store=FileOAuthStore(self.folder, encryption_key=self.vault.get(STORE_KEY)),
                server_settings=self._settings,
            )
        return self._app

    def auth(self, url: str) -> Any:
        """What signs the requests to ``url``; raises when nobody signed in there yet."""
        return self.app.auth(url, user_id=USER)

    async def register(self, row: dict[str, Any], client_id: str, client_secret: str) -> None:
        issuer = row["auth"].get("issuer") or await _issuer(row["url"])
        self.vault.set(
            self._client_name(row["url"]),
            json.dumps({"issuer": issuer, "client_id": client_id, "client_secret": client_secret}),
        )

    async def start(self, row: dict[str, Any], origin: str, session: str) -> str:
        """The vendor's sign-in page for this entry."""
        where = urlsplit(origin)
        if where.scheme != "https" and where.hostname not in ("localhost", "127.0.0.1", "::1"):
            # the code that comes back is worth an account; vendors insist on this as well
            raise ValueError("To sign in, open Puck at an address that starts with https://")
        request = await self.auth(row["url"]).start_authorization(
            session_id=session,
            data={"id": row["id"]},
            redirect_uri=origin + (FIXED_CALLBACK if self.registered(row["url"]) else CALLBACK),
        )
        return str(request.url)

    async def finish(self, callback_url: str, session: str) -> str:
        """Trade the code for a token; returns the id of the connector it was for."""
        done = await self.app.finish_authorization(callback_url, user_id=USER, session_id=session)
        return str(done.data["id"])


async def _issuer(url: str) -> str:
    """Who signs people in for an MCP server (RFC 9728), for an app registered by hand."""
    import httpx

    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}/.well-known/oauth-protected-resource"
    async with httpx.AsyncClient(timeout=15) as client:
        for address in (base + parts.path.rstrip("/"), base):
            reply = await client.get(address)
            if reply.status_code == 200:
                servers = reply.json().get("authorization_servers") or []
                if servers:
                    return str(servers[0])
    raise ValueError("The service does not say where to sign in")


__all__ = ["CALLBACK", "FIXED_CALLBACK", "SignIns", "catalogue", "entry", "install", "server_body"]

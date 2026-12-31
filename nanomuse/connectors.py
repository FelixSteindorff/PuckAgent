"""The connectors catalogue on the server: services to connect with a button instead of a URL.

``connectors.json`` is written from the desktop's catalogue (``scripts/connectors-json.mjs``).
Four kinds of entry end up as an MCP server in the settings:

- a vendor's hosted server, open or with a key, or signed in to over OAuth in the web app;
- a service of the person's own whose MCP endpoint is part of it (``path`` below its address);
- a service of the person's own without one: a small published Node program (``npm``, always an
  exact version) that this runtime installs and starts, with the address and the key in its
  environment. It is installed without running package scripts and may read nothing but its own
  folder, so it does not get to the vault or the workspace next to it;
- Mastodon and Bluesky (``service``), which have no MCP server: the runtime brings their tools
  itself (:mod:`nanomuse.social`).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx

from nanomuse import apart, connector_renewal
from nanomuse.logger import logger
from nanomuse.social.signin import SocialSignIns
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
    listed = catalogue()
    for row in [*listed["selfHosted"], *listed["builtIn"], *listed["connectors"]]:
        if row["id"] == connector_id:
            return dict(row)
    raise KeyError(connector_id)


def called(server: str) -> str:
    """The name to show for a server: the catalogue's, else the one the owner gave it."""
    try:
        return str(entry(server).get("name") or server)
    except KeyError:
        return server


def serves(row: dict[str, Any], env: dict[str, str]) -> str | None:
    """The host of the service a program of the catalogue works for; "" when its settings do not
    say it, None for a row that starts no program."""
    if "npm" not in row:
        return None
    try:
        return urlsplit(str(env.get(row["npm"]["env"]["address"]) or "")).hostname or ""
    except ValueError:
        return ""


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


def endpoint_root(row: dict[str, Any]) -> str:
    """The part of the path every endpoint of a service at home has."""
    return str(row.get("olderPath") or row["path"])


def server_body(row: dict[str, Any], address: str = "", key: str = "") -> dict[str, Any]:
    """The MCP server settings for one entry. ``npm`` entries still need :func:`install`."""
    key = key.strip()
    body: dict[str, Any] = {"name": row["id"], "reads_private_data": True}
    if "service" in row:
        # the account is in the vault already; the address says where it lives
        return {**body, "service": row["service"], "url": address}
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
        base = clean_address(address)
        # somebody who copied the whole address of the endpoint means exactly that one
        whole = endpoint_root(row) in urlsplit(base).path
        body["url"] = base if whole else base + row["path"]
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
        command = [npm, "install", "--prefix", str(folder), "--cache", str(folder / ".npm")]
        command += ["--ignore-scripts", "--omit=dev", "--no-audit", "--no-fund", "--save-exact"]
        process = await asyncio.create_subprocess_exec(
            *apart.wrap([*command, wanted], share=folder),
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


#: what to tell the person, with the way out; the web app has these in its languages
SIGN_IN_WHY = {
    "cancelled": "The sign-in was cancelled at the service. Nothing was connected.",
    "expired": "The sign-in took too long or was already used. Please start it again.",
    "session": (
        "The sign-in came back in another browser than it was started in, or more than half an "
        "hour later. Please start it again and stay in one browser."
    ),
    "address": (
        "The redirect address in your app at the service is a different one. Copy the address "
        "from here into the app's settings there and sign in again."
    ),
    "credentials": (
        "The service does not accept the client ID or the client secret. Copy both again; if in "
        "doubt, create a new secret there."
    ),
    "permission": (
        "The service does not grant your app these permissions. Check the permissions in the "
        "app's settings there."
    ),
    "unavailable": "The service cannot be reached right now. Please try again later.",
    "refused": (
        "The sign-in worked, but the service did not let Puck in afterwards. Check there whether "
        "your app is installed and allowed."
    ),
    "account": (
        "No account or server was found under this name. Check the spelling. For Mastodon the "
        "name of your server is enough, such as mastodon.social."
    ),
    "password": (
        "The service does not accept this name with this app password. Copy the app password "
        "again, or create a new one there. Your normal password does not belong here."
    ),
    "public": (
        "Bluesky could not open your Puck from the internet, which it needs for this way of "
        "signing in. Use an app password, or sign in from the iPhone app."
    ),
    "code": (
        "This code does not fit. Look at it again in the browser. It is shown there once the "
        "sign-in at the service is done."
    ),
    "tries": "Too many wrong codes. Please start the sign-in again.",
    "other": "The sign-in did not work. Please try again.",
}


class SignInFailed(RuntimeError):
    """A sign-in that came to nothing. ``reason`` is one of a few words the apps put into a
    sentence with the way out; the message is what the vendor said, untrusted and for the
    curious:

    ``cancelled``, ``expired``, ``session`` (another browser), ``address`` (the redirect address
    is not the registered one), ``credentials`` (client ID or secret), ``permission`` (the vendor
    does not grant what was asked for), ``unavailable``, ``refused`` (signed in, but the service
    did not answer afterwards), ``account`` (nobody by that name), ``password`` (an app password
    that is not accepted), ``public`` (Bluesky cannot open this Puck) and ``other``.
    """

    def __init__(self, reason: str, message: str = "", connector_id: str = ""):
        super().__init__(message[:300])
        self.reason = reason
        self.connector_id = connector_id

    @property
    def text(self) -> str:
        return SIGN_IN_WHY.get(self.reason, SIGN_IN_WHY["other"])

    def view(self) -> dict[str, str]:
        return {
            "why": self.reason,
            "text": self.text,
            "detail": str(self),
            "id": self.connector_id,
        }


_REASONS = {
    "access_denied": "cancelled",
    "expired": "expired",
    "unknown_state": "expired",
    "wrong_session": "session",
    "wrong_user": "session",
    "redirect_uri_mismatch": "address",
    "invalid_redirect_uri": "address",
    "client_rejected": "credentials",
    "invalid_client": "credentials",
    "unauthorized_client": "credentials",
    "incorrect_client_credentials": "credentials",
    "invalid_client_id": "credentials",
    "bad_client_secret": "credentials",
    "invalid_grant": "expired",
    "invalid_code": "expired",
    "bad_verification_code": "expired",
    "invalid_scope": "permission",
    "insufficient_scope": "permission",
    "no_account": "account",
    "password": "password",
    "unavailable": "unavailable",
    "invalid_client_metadata": "public",
}


def sign_in_failed(exc: Exception) -> SignInFailed:
    """What went wrong, read from the OAuth library's error and the vendor's own code."""
    code, reason = getattr(exc, "error_code", None), getattr(exc, "reason", "")
    code = code or getattr(exc, "code", None)
    if isinstance(exc, httpx.HTTPError):
        code = "unavailable"
    response = getattr(exc, "response", None)
    why = _REASONS.get(code or "") or _REASONS.get(reason)
    if why is None and getattr(response, "status_code", None) == 404:
        why = "credentials"  # GitHub knows no app by this client ID
    if why is None:
        down = "Unavailable" in type(exc).__name__
        why = "unavailable" if down else "other"
    text = str(getattr(exc, "description", None) or exc)
    return SignInFailed(why, text, str((getattr(exc, "data", None) or {}).get("id", "")))


#: the access a running sign-in asks for; outside one, what the last finished sign-in chose
_asked: ContextVar[str | None] = ContextVar("connector_access_asked", default=None)


class SignIns:
    """OAuth for MCP servers: starting a sign-in from the web app, finishing it on the way back
    and handing the connection its token afterwards. Tokens are kept encrypted beside the vault;
    the key for them is in the vault."""

    def __init__(self, data_dir: Path, vault: CredentialVault):
        self.vault = vault
        self.folder = data_dir / "mcp-oauth"
        self.social = SocialSignIns(vault)
        self._app: Any = None
        #: state → the access asked for and the session that began
        self._under_way: dict[str, tuple[str, str]] = {}

    @property
    def _choices(self) -> dict[str, str]:
        """Address of a service → the access it was signed in with."""
        try:
            return dict(json.loads((self.folder / "access.json").read_text("utf-8")))
        except (OSError, ValueError):
            return {}

    @property
    def supported(self) -> bool:
        try:
            import mcp.client.oauth  # noqa: F401
        except ImportError:
            return False
        return True

    def _client_name(self, url: str) -> str:
        # one app of one's own opens all the services of a vendor like Google
        if provider := _auth_of(url).get("provider"):
            return f"MCP_OAUTH_CLIENT_{provider['id'].upper()}"
        host = re.sub(r"[^A-Z0-9]", "_", (urlsplit(url).hostname or "").upper())
        return f"MCP_OAUTH_CLIENT_{host}"

    def registered(self, url: str) -> bool:
        return self._client_name(url) in self.vault.names()

    async def _settings(self, context: Any) -> Any:
        """The app the person registered with the vendor, where the vendor wants one, and the
        permissions to ask for, where the catalogue names them."""
        from mcp.client.oauth import RegisteredClient, ServerSettings

        name = self._client_name(context.server_url)
        access = _asked.get() or self._choices.get(context.server_url)
        wanted = _scopes(context.server_url, access) if access else None
        params = _auth_of(context.server_url).get("params") or {}
        if name not in self.vault.names():
            return ServerSettings(scopes=wanted, authorization_params=params)
        saved = json.loads(self.vault.get(name) or "{}")
        secret = saved.get("client_secret") or None
        return ServerSettings(
            client=RegisteredClient(
                issuer=saved["issuer"],
                client_id=saved["client_id"],
                client_secret=secret,
                # GitHub says nothing about it in its metadata and takes only this one
                token_endpoint_auth_method="client_secret_post" if secret else "none",
            ),
            scopes=wanted,
            authorization_params=params,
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

    async def over(self, url: str) -> bool:
        """Whether the sign-in at ``url`` has ended and only the person can renew it."""
        if not self.supported or STORE_KEY not in self.vault.names():
            return False
        try:
            return connector_renewal.is_over(await self.auth(url).status())
        except Exception as exc:  # noqa: BLE001 - a list of services is not the place to fail
            logger.debug("sign-in at {}: {}", urlsplit(url).hostname, exc)
            return False

    async def register(self, row: dict[str, Any], client_id: str, client_secret: str) -> None:
        issuer = row["auth"].get("issuer") or await _issuer(row["url"])
        self.vault.set(
            self._client_name(row["url"]),
            json.dumps({"issuer": issuer, "client_id": client_id, "client_secret": client_secret}),
        )

    async def start(
        self, row: dict[str, Any], origin: str, session: str, access: str = "read"
    ) -> str:
        """The vendor's sign-in page for this entry."""
        where = urlsplit(origin)
        if where.scheme != "https" and where.hostname not in ("localhost", "127.0.0.1", "::1"):
            # the code that comes back is worth an account; vendors insist on this as well
            raise ValueError("To sign in, open Puck at an address that starts with https://")
        if (row["auth"].get("setup") or {}).get("publicName") and not has_public_name(origin):
            raise ValueError(NO_PUBLIC_NAME)
        from mcp.client.oauth import OAuthError

        app = self.auth(row["url"])
        asked = _asked.set(access)
        try:
            request = await app.start_authorization(
                session_id=session,
                data={"id": row["id"], "access": access},
                redirect_uri=origin + (FIXED_CALLBACK if self.registered(row["url"]) else CALLBACK),
            )
        except OAuthError as exc:
            raise sign_in_failed(exc) from exc
        finally:
            _asked.reset(asked)
        self._under_way[request.state] = (access, session)
        return str(request.url)

    def session_of(self, callback_url: str) -> str:
        """The session that began the sign-in this address belongs to, or ``""``."""
        state = parse_qs(urlsplit(callback_url).query).get("state", [""])[0]
        return self._under_way.get(state, ("", ""))[1] or self.social.session_of(state)

    async def finish(self, callback_url: str, session: str) -> tuple[str, str]:
        """Trade the code for a token; returns the connector's id and the access it has."""
        from mcp.client.oauth import OAuthError

        state = parse_qs(urlsplit(callback_url).query).get("state", [""])[0]
        asked = _asked.set(self._under_way.get(state, (None, ""))[0])
        try:
            done = await self.app.finish_authorization(
                callback_url, user_id=USER, session_id=session
            )
        except OAuthError as exc:
            raise sign_in_failed(exc) from exc
        finally:
            _asked.reset(asked)
        self._under_way.pop(state, None)
        row, access = entry(str(done.data["id"])), str(done.data.get("access") or "write")
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "access.json").write_text(
            json.dumps({**self._choices, row["url"]: access}), "utf-8"
        )
        return row["id"], access


def _auth_of(url: str) -> dict[str, Any]:
    """How the catalogue's service at this address signs people in."""
    rows = catalogue()["connectors"]
    return next((dict(row["auth"]) for row in rows if row["url"] == url), {})


def _scopes(url: str, access: str) -> list[str] | None:
    wanted = _auth_of(url).get("scopes")
    return list(wanted[access]) if wanted else None


NO_PUBLIC_NAME = (
    "This service sends people back only to an address with a public name, such as "
    "https://puck.example.org, not to a number or a name like puck.local. Open Puck at such an "
    "address, or connect the service in the iPhone app."
)
_PRIVATE_ENDINGS = (
    "local localhost localdomain lan home internal intranet private corp test example invalid"
).split()


def has_public_name(origin: str) -> bool:
    """Whether a vendor that wants a public name sends people back to ``origin``. This very
    machine counts too; whether an unusual ending is a public one, only the vendor knows."""
    host = (urlsplit(origin if "//" in origin else "//" + origin).hostname or "").rstrip(".")
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    ending = host.rpartition(".")[2]
    return (
        "." in host and ":" not in host and not ending.isdigit() and ending not in _PRIVATE_ENDINGS
    )


async def _issuer(url: str) -> str:
    """Who signs people in for an MCP server (RFC 9728), for an app registered by hand."""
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


__all__ = [
    "CALLBACK",
    "FIXED_CALLBACK",
    "SignInFailed",
    "SignIns",
    "catalogue",
    "entry",
    "has_public_name",
    "install",
    "server_body",
]

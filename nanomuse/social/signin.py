"""Connecting an account at Mastodon or Bluesky, and keeping it.

Mastodon has as many sign-in servers as it has servers: the person names theirs, and Puck
introduces itself there each time it asks (``POST /api/v1/apps``), with just the permissions it
is about to ask for. Bluesky is in :mod:`nanomuse.social.atproto`. What comes out is one entry
in the vault per service, which the model never sees.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from nanomuse.logger import logger
from nanomuse.social import atproto, mastodon
from nanomuse.social.bluesky import Bluesky
from nanomuse.social.common import TIMEOUT, Service, at_home, safe_base

if TYPE_CHECKING:
    from nanomuse.vault.vault import CredentialVault

HALF_AN_HOUR = 1800
APP_KEY = "BLUESKY_APP"
CALLBACK = "/api/connectors/oauth/callback"


def _entry(service: str) -> str:
    return f"{service.upper()}_ACCOUNT"


@dataclass
class _Begun:
    service: str
    session: str
    access: str
    at: float
    what: dict[str, Any]


class SocialSignIns:
    def __init__(self, vault: CredentialVault, transport: httpx.AsyncBaseTransport | None = None):
        self.vault = vault
        self.transport = transport
        self._begun: dict[str, _Begun] = {}

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=self.transport)

    def _saved(self, name: str) -> dict[str, Any]:
        return dict(json.loads(self.vault.get(name) or "{}"))

    def _save(self, service: str, account: dict[str, Any]) -> None:
        self.vault.set(_entry(service), json.dumps(account))

    # ------------------------------------------------------------------ this Puck at Bluesky
    def _app(self, origin: str = "") -> dict[str, Any]:
        """The key by which this Puck proves who it is, and the addresses it goes by."""
        app = self._saved(APP_KEY)
        if not app:
            app = {"key": atproto.new_key(), "origins": []}
        elif not origin or origin in app["origins"]:
            return app
        if origin:
            app["origins"] = [*app["origins"], origin][-5:]
        self.vault.set(APP_KEY, json.dumps(app))
        return app

    def metadata(self, host: str) -> dict[str, Any] | None:
        """What Bluesky reads about this Puck, at an address somebody signed in from."""
        if APP_KEY not in self.vault.names():
            return None
        app = self._app()
        origin = f"https://{host}"
        if origin not in app["origins"]:
            return None
        return atproto.metadata(origin, origin + CALLBACK, app["key"])

    # ------------------------------------------------------------------ signing in
    async def start(self, service: str, typed: str, origin: str, session: str, access: str) -> str:
        """The page to continue at."""
        where = urlsplit(origin)
        if where.scheme != "https" and not at_home_browser(where.hostname or ""):
            raise ValueError("To sign in, open Puck at an address that starts with https://")
        async with self._http() as http:
            if service == "mastodon":
                begun = await _mastodon_start(http, typed, origin + CALLBACK, access)
            else:
                # the protocol knows this machine only by its number
                origin = origin.replace("//localhost", "//127.0.0.1")
                app = self._app(origin if where.scheme == "https" else "")
                begun = await atproto.start(
                    http,
                    typed,
                    origin=origin,
                    back=origin + CALLBACK,
                    access=access,
                    app_key=app["key"],
                )
        now = time.monotonic()
        self._begun = {k: b for k, b in self._begun.items() if now - b.at < HALF_AN_HOUR}
        self._begun[begun["state"]] = _Begun(service, session, access, now, begun)
        return str(begun["url"])

    def owns(self, callback: str) -> bool:
        return _state(callback) in self._begun

    def session_of(self, state: str) -> str:
        begun = self._begun.get(state)
        return begun.session if begun else ""

    async def finish(self, callback: str, session: str) -> tuple[str, str]:
        """The service and the access it was connected with."""
        begun = self._begun.get(_state(callback))
        if begun is None or time.monotonic() - begun.at > HALF_AN_HOUR:
            raise atproto.Refused("expired")
        if not secrets.compare_digest(begun.session, session):
            raise atproto.Refused("wrong_session")
        del self._begun[_state(callback)]
        async with self._http() as http:
            if begun.service == "mastodon":
                account = await _mastodon_finish(http, begun.what, callback)
            else:
                account = await atproto.finish(http, begun.what, callback, self._app()["key"])
        await self.forget(begun.service)
        self._save(begun.service, account)
        return begun.service, begun.access

    async def with_password(self, service: str, typed: str, password: str) -> None:
        if service != "bluesky":
            raise ValueError("This service has no app passwords")
        async with self._http() as http:
            account = await atproto.with_password(http, typed, password)
        await self.forget(service)
        self._save(service, account)

    # ------------------------------------------------------------------ using it
    def open(self, service: str) -> Service:
        account = self._saved(_entry(service))
        if not account:
            raise ValueError(f"nobody is signed in to {service}")
        if service == "mastodon":
            return mastodon.Mastodon(account, self.transport)
        return Bluesky(
            atproto.Caller(
                account,
                lambda fresh: self._save(service, fresh),
                self._app()["key"],
                self.transport,
            )
        )

    def address(self, service: str) -> str:
        """The server the account lives on, shown with the connection."""
        account = self._saved(_entry(service))
        return str(account.get("base") or account.get("pds") or "")

    async def forget(self, service: str) -> None:
        """Hand the token back and drop it. A server out of reach does not keep it here."""
        account = self._saved(_entry(service))
        if not account:
            return
        self.vault.delete(_entry(service))
        try:
            async with self._http() as http:
                if service == "mastodon":
                    form = {k: account[k] for k in ("client_id", "client_secret")}
                    await http.post(
                        account["base"] + "/oauth/revoke",
                        data={**form, "token": account["access_token"]},
                    )
                elif "key" in account:
                    where = account["token_endpoint"].rsplit("/", 1)[0] + "/revoke"
                    form = {"client_id": account["client_id"], "token": account["refresh"]}
                    await atproto._ask(
                        http, where, account["key"], account["issuer"], self._app()["key"], form
                    )
                else:
                    await http.post(
                        f"{account['pds']}/xrpc/com.atproto.server.deleteSession",
                        headers={"Authorization": f"Bearer {account['refresh']}"},
                    )
        except (httpx.HTTPError, atproto.Refused) as exc:
            logger.info("{}: the old sign-in was not handed back: {}", service, type(exc).__name__)


def at_home_browser(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1")


def _state(callback: str) -> str:
    return parse_qs(urlsplit(callback).query).get("state", [""])[0]


# ---------------------------------------------------------------------- Mastodon
def mastodon_base(typed: str) -> str:
    """The server from what people type: ``mastodon.social``, ``@me@mastodon.social`` or the
    address of their profile."""
    text = typed.strip().rstrip("/")
    if "://" not in text:
        text = "https://" + text.rsplit("@", 1)[-1]
    try:
        base = safe_base(text)
    except ValueError as exc:
        raise atproto.Refused("no_account", typed[:80]) from exc
    host = urlsplit(base).hostname or ""
    if not at_home(host) and not re.fullmatch(r"([\w-]+\.)+[\w-]{2,}", host):
        raise atproto.Refused("no_account", typed[:80])
    return base.lower()


async def _mastodon_start(
    http: httpx.AsyncClient, typed: str, back: str, access: str
) -> dict[str, Any]:
    base = mastodon_base(typed)
    wanted = mastodon.WRITE if access == "write" else mastodon.READ
    form = {"client_name": "Puck", "redirect_uris": back, "scopes": wanted}
    try:
        reply = await http.post(f"{base}/api/v1/apps", data=form)
    except httpx.ConnectError as exc:
        raise atproto.Refused("no_account", base) from exc
    try:
        app = reply.json()
    except ValueError:
        app = {}
    if reply.status_code >= 500:
        raise atproto.Refused("unavailable", f"HTTP {reply.status_code}")
    if reply.status_code != 200 or not isinstance(app, dict) or "client_id" not in app:
        # a website, but none that speaks this language
        raise atproto.Refused("no_account", f"{base}: HTTP {reply.status_code}")
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    query = {
        "client_id": app["client_id"],
        "redirect_uri": back,
        "response_type": "code",
        "scope": wanted,
        "state": state,
        "code_challenge": digest.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    }
    return {
        "url": f"{base}/oauth/authorize?{urlencode(query)}",
        "state": state,
        "base": base,
        "back": back,
        "verifier": verifier,
        "client_id": app["client_id"],
        "client_secret": app["client_secret"],
    }


async def _mastodon_finish(
    http: httpx.AsyncClient, begun: dict[str, Any], callback: str
) -> dict[str, Any]:
    said = {k: v[0] for k, v in parse_qs(urlsplit(callback).query).items()}
    if said.get("error") or not said.get("code"):
        raise atproto.Refused(said.get("error", "other"), said.get("error_description", ""))
    app = {k: begun[k] for k in ("client_id", "client_secret")}
    reply = await http.post(
        begun["base"] + "/oauth/token",
        data={
            **app,
            "grant_type": "authorization_code",
            "code": said["code"],
            "redirect_uri": begun["back"],
            "code_verifier": begun["verifier"],
        },
    )
    try:
        token = reply.json()
    except ValueError:
        token = {}
    if reply.status_code != 200 or not token.get("access_token"):
        code = str(token.get("error") or f"http_{reply.status_code}")
        raise atproto.Refused(code, str(token.get("error_description") or ""))
    return {"base": begun["base"], **app, "access_token": token["access_token"]}

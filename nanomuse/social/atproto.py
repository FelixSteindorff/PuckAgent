"""Signing in to Bluesky and calling it as the person (https://atproto.com/specs/oauth).

The AT Protocol knows no registered apps: an app is a web address, and what stands there says
who it is. A Puck that can be reached from the internet is its own app and proves it with a key
of its own; such a sign-in lasts. A sign-in that comes back to a phone or to this machine uses
the protocol's loopback app, which its servers end after two weeks. An app password works
everywhere and does not run out, but it opens the whole account, so there "only read" is kept by
Puck alone.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from nanomuse.social.common import SIGNED_OUT, TIMEOUT, SocialError, safe_base

ENTRYWAY = "https://bsky.social"
DIRECTORY = "https://plc.directory"
RESOLVER = "https://public.api.bsky.app"
APPVIEW = "did:web:api.bsky.app#bsky_appview"
METADATA = "/api/connectors/oauth/bluesky/client-metadata.json"
_DID = re.compile(r"did:(plc:[a-z2-7]{24}|web:[a-zA-Z0-9.-]+)")
_HANDLE = re.compile(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]")

READS = [
    "app.bsky.feed.getTimeline",
    "app.bsky.feed.getPostThread",
    "app.bsky.feed.getPosts",
    "app.bsky.feed.getAuthorFeed",
    "app.bsky.feed.searchPosts",
    "app.bsky.actor.getProfile",
    "app.bsky.actor.searchActors",
    "app.bsky.notification.listNotifications",
]
RECORDS = [
    "app.bsky.feed.post",
    "app.bsky.feed.like",
    "app.bsky.feed.repost",
    "app.bsky.graph.follow",
]


def scope(access: str) -> str:
    """The narrowest permissions that do: these questions, and for writing these records."""
    asked = "&".join(f"lxm={m}" for m in READS)
    wanted = ["atproto", f"rpc?{asked}&aud={APPVIEW.replace('#', '%23')}"]
    if access == "write":
        records = "&".join(f"collection={r}" for r in RECORDS)
        wanted.append(f"repo?{records}&action=create&action=delete")
    return " ".join(wanted)


class Refused(Exception):
    """An OAuth answer that says no; ``code`` is the protocol's word for it."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------- keys and proofs
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def new_key() -> str:
    return (
        ec.generate_private_key(ec.SECP256R1())
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )


def _load(pem: str) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(pem.encode(), None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    return key


def public_jwk(pem: str) -> dict[str, str]:
    spot = _load(pem).public_key().public_numbers()
    x, y = (_b64(n.to_bytes(32, "big")) for n in (spot.x, spot.y))
    kid = _b64(hashlib.sha256((x + y).encode()).digest())[:16]
    return {"kty": "EC", "crv": "P-256", "x": x, "y": y, "alg": "ES256", "use": "sig", "kid": kid}


def signed(pem: str, head: dict[str, Any], body: dict[str, Any]) -> str:
    parts = [_b64(json.dumps(p, separators=(",", ":")).encode()) for p in (head, body)]
    r, s = decode_dss_signature(
        _load(pem).sign(".".join(parts).encode(), ec.ECDSA(hashes.SHA256()))
    )
    return ".".join([*parts, _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))])


def proof(pem: str, method: str, url: str, nonce: str = "", token: str = "") -> str:
    """The DPoP header: this request comes from whoever the token was given to (RFC 9449)."""
    jwk = {k: v for k, v in public_jwk(pem).items() if k in ("kty", "crv", "x", "y")}
    body: dict[str, Any] = {
        "jti": secrets.token_urlsafe(16),
        "htm": method,
        "htu": url.split("?")[0].split("#")[0],
        "iat": int(time.time()),
    }
    if nonce:
        body["nonce"] = nonce
    if token:
        body["ath"] = _b64(hashlib.sha256(token.encode()).digest())
    return signed(pem, {"typ": "dpop+jwt", "alg": "ES256", "jwk": jwk}, body)


# ---------------------------------------------------------------------- who and where
def clean_handle(typed: str) -> str:
    """The name of an account as people write it: with an @, as a profile's address, or only
    the part before ``.bsky.social``."""
    name = re.sub(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\s]", "", typed).lower()
    if "/profile/" in name:
        name = name.split("/profile/")[1].split("/")[0]
    name = name.removeprefix("at://").removeprefix("@").rstrip("/")
    if name and "." not in name and not name.startswith("did:"):
        name += ".bsky.social"
    if name and not (_HANDLE.fullmatch(name) or _DID.fullmatch(name)):
        raise Refused("no_account", f"not an account name: {name[:80]}")
    return name


async def _json(client: httpx.AsyncClient, url: str, **params: str) -> dict[str, Any]:
    reply = await client.get(url, params=params or None)
    if reply.status_code != 200:
        raise Refused("no_account" if reply.status_code in (400, 404) else "unavailable", url)
    try:
        return dict(reply.json())
    except ValueError as exc:
        raise Refused("unavailable", url) from exc


async def did_of(client: httpx.AsyncClient, handle: str) -> str:
    if handle.startswith("did:"):
        return handle
    found = await _json(
        client, f"{RESOLVER}/xrpc/com.atproto.identity.resolveHandle", handle=handle
    )
    if not _DID.fullmatch(str(found.get("did"))):
        raise Refused("no_account", handle)
    return str(found["did"])


async def home_of(client: httpx.AsyncClient, did: str) -> tuple[str, str]:
    """An account's name and the server it lives on, from its own document."""
    if not _DID.fullmatch(did):
        raise Refused("no_account", did[:80])
    where = (
        f"https://{did.removeprefix('did:web:')}/.well-known/did.json"
        if did.startswith("did:web:")
        else f"{DIRECTORY}/{did}"
    )
    paper = await _json(client, where)
    names = [str(n).removeprefix("at://") for n in paper.get("alsoKnownAs") or []]
    for service in paper.get("service") or []:
        if str(service.get("id", "")).endswith("#atproto_pds"):
            return (names[0] if names else did), safe_base(str(service["serviceEndpoint"]))
    raise Refused("no_account", did)


async def issuer_of(client: httpx.AsyncClient, pds: str) -> str:
    paper = await _json(client, f"{pds}/.well-known/oauth-protected-resource")
    servers = paper.get("authorization_servers") or []
    if not servers:
        raise Refused("unavailable", pds)
    return safe_base(str(servers[0]))


async def _issuer_paper(client: httpx.AsyncClient, issuer: str) -> dict[str, Any]:
    paper = await _json(client, f"{issuer}/.well-known/oauth-authorization-server")
    if paper.get("issuer") != issuer:
        raise Refused("unavailable", "the sign-in server names another issuer")
    for key in ("pushed_authorization_request_endpoint", "token_endpoint"):
        safe_base(str(paper.get(key)))
    return paper


# ---------------------------------------------------------------------- this Puck as an app
def client_id(origin: str, back: str, wanted: str) -> str:
    """The address that says who is asking."""
    if urlsplit(origin).scheme == "https":
        return origin + METADATA
    pairs = urlencode({"redirect_uri": back, "scope": wanted}, quote_via=quote)
    return f"http://localhost?{pairs}"


def metadata(origin: str, back: str, pem: str) -> dict[str, Any]:
    return {
        "client_id": origin + METADATA,
        "client_name": "Puck",
        "client_uri": origin,
        "redirect_uris": [back],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "scope": scope("write"),
        "application_type": "web",
        "token_endpoint_auth_method": "private_key_jwt",
        "token_endpoint_auth_signing_alg": "ES256",
        "dpop_bound_access_tokens": True,
        "jwks": {"keys": [public_jwk(pem)]},
    }


def _who_asks(client: str, issuer: str, pem: str) -> dict[str, str]:
    """The fields by which the app proves itself, where it can."""
    if not client.startswith("https://"):
        return {"client_id": client}
    now = int(time.time())
    body = {
        "iss": client,
        "sub": client,
        "aud": issuer,
        "jti": secrets.token_urlsafe(16),
        "iat": now,
        "exp": now + 60,
    }
    head = {"alg": "ES256", "typ": "JWT", "kid": public_jwk(pem)["kid"]}
    return {
        "client_id": client,
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": signed(pem, head, body),
    }


async def _ask(
    http: httpx.AsyncClient, url: str, key: str, issuer: str, app_key: str, form: dict[str, str]
) -> dict[str, Any]:
    """One form sent to the sign-in server, again with the number it wants to see."""
    nonce = ""
    for _ in range(2):
        who = _who_asks(form["client_id"], issuer, app_key)
        reply = await http.post(
            url, data={**form, **who}, headers={"DPoP": proof(key, "POST", url, nonce)}
        )
        try:
            said = reply.json()
        except ValueError:
            said = {}
        if reply.status_code in (200, 201):
            return dict(said)
        nonce = reply.headers.get("dpop-nonce", "")
        code = str(said.get("error") or f"http_{reply.status_code}")
        if code != "use_dpop_nonce" or not nonce:
            break
    raise Refused(code, str(said.get("error_description") or code)[:300])


async def start(
    http: httpx.AsyncClient,
    typed: str,
    *,
    origin: str,
    back: str,
    access: str,
    app_key: str,
) -> dict[str, Any]:
    """Announce the sign-in; the answer has the page to open and what :func:`finish` needs."""
    handle = clean_handle(typed)
    did, issuer = "", ENTRYWAY
    if handle:
        did = await did_of(http, handle)
        issuer = await issuer_of(http, (await home_of(http, did))[1])
    paper = await _issuer_paper(http, issuer)
    wanted = scope(access)
    client = client_id(origin, back, wanted)
    verifier, state, key = secrets.token_urlsafe(48), secrets.token_urlsafe(24), new_key()
    form = {
        "client_id": client,
        "response_type": "code",
        "redirect_uri": back,
        "scope": wanted,
        "state": state,
        "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256",
        **({"login_hint": handle} if handle else {}),
    }
    said = await _ask(
        http, paper["pushed_authorization_request_endpoint"], key, issuer, app_key, form
    )
    query = urlencode({"client_id": client, "request_uri": said["request_uri"]})
    return {
        "url": f"{paper['authorization_endpoint']}?{query}",
        "state": state,
        "verifier": verifier,
        "key": key,
        "did": did,
        "issuer": issuer,
        "token_endpoint": paper["token_endpoint"],
        "client_id": client,
        "back": back,
    }


async def finish(
    http: httpx.AsyncClient, begun: dict[str, Any], callback: str, app_key: str
) -> dict[str, Any]:
    """Trade the code for an account that can be used."""
    said = {k: v[0] for k, v in parse_qs(urlsplit(callback).query).items()}
    if said.get("error"):
        raise Refused(said["error"], said.get("error_description", ""))
    if said.get("iss") != begun["issuer"] or not said.get("code"):
        raise Refused("other", "the answer came from another sign-in server")
    token = await _ask(
        http,
        begun["token_endpoint"],
        begun["key"],
        begun["issuer"],
        app_key,
        {
            "client_id": begun["client_id"],
            "grant_type": "authorization_code",
            "code": said["code"],
            "redirect_uri": begun["back"],
            "code_verifier": begun["verifier"],
        },
    )
    did = str(token.get("sub"))
    # the sign-in server only speaks for accounts that name it themselves
    if begun["did"] and did != begun["did"]:
        raise Refused("other", "signed in with another account than the one named")
    name, pds = await home_of(http, did)
    if await issuer_of(http, pds) != begun["issuer"]:
        raise Refused("other", "this account does not live on that server")
    granted = str(token.get("scope", ""))
    if "rpc" not in granted and "transition:generic" not in granted:
        raise Refused("invalid_scope", granted[:200])
    return {
        "did": did,
        "handle": name,
        "pds": pds,
        "issuer": begun["issuer"],
        "token_endpoint": begun["token_endpoint"],
        "client_id": begun["client_id"],
        "key": begun["key"],
        **_tokens(token),
    }


def _tokens(said: dict[str, Any]) -> dict[str, Any]:
    return {
        "access": said["access_token"],
        "refresh": said.get("refresh_token", ""),
        "until": int(time.time()) + int(said.get("expires_in") or 300),
    }


async def with_password(http: httpx.AsyncClient, typed: str, password: str) -> dict[str, Any]:
    handle = clean_handle(typed)
    if not handle:
        raise Refused("no_account", "an app password needs the account's name")
    name, pds = await home_of(http, await did_of(http, handle))
    reply = await http.post(
        f"{pds}/xrpc/com.atproto.server.createSession",
        json={"identifier": handle, "password": password.strip()},
    )
    if reply.status_code in (400, 401):
        raise Refused("password", "the server does not accept this app password")
    if reply.status_code != 200:
        raise Refused("unavailable", f"HTTP {reply.status_code}")
    said = reply.json()
    return {
        "did": said["did"],
        "handle": name,
        "pds": pds,
        "access": said["accessJwt"],
        "refresh": said["refreshJwt"],
        "until": 0,
    }


# ---------------------------------------------------------------------- the calls
class Caller:
    """Requests in the person's name. The tokens change with every renewal, and an old one ends
    the whole sign-in, so each new pair is saved before it is used."""

    def __init__(
        self,
        account: dict[str, Any],
        save: Callable[[dict[str, Any]], None],
        app_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.account = account
        self._save = save
        self._app_key = app_key
        self._transport = transport
        self._nonce = ""
        self._renewing = asyncio.Lock()

    @property
    def did(self) -> str:
        return str(self.account["did"])

    def http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport)

    async def _renew(self, used: str) -> None:
        async with self._renewing:
            if self.account["access"] != used:
                return  # another call was faster
            async with self.http() as http:
                if "key" in self.account:
                    try:
                        said = await _ask(
                            http,
                            self.account["token_endpoint"],
                            self.account["key"],
                            self.account["issuer"],
                            self._app_key,
                            {
                                "client_id": self.account["client_id"],
                                "grant_type": "refresh_token",
                                "refresh_token": self.account["refresh"],
                            },
                        )
                    except Refused as exc:
                        if exc.code.startswith("http_5"):
                            raise SocialError("Bluesky cannot be reached right now") from exc
                        raise SocialError(SIGNED_OUT.format(name="Bluesky")) from exc
                    fresh = {"refresh": self.account["refresh"]} | {
                        k: v for k, v in _tokens(said).items() if v
                    }
                else:
                    reply = await http.post(
                        f"{self.account['pds']}/xrpc/com.atproto.server.refreshSession",
                        headers={"Authorization": f"Bearer {self.account['refresh']}"},
                    )
                    if reply.status_code >= 500:
                        raise SocialError("Bluesky cannot be reached right now")
                    if reply.status_code != 200:
                        raise SocialError(SIGNED_OUT.format(name="Bluesky"))
                    said = reply.json()
                    fresh = {"access": said["accessJwt"], "refresh": said["refreshJwt"]}
            self.account = {**self.account, **fresh}
            self._save(self.account)

    async def __call__(self, method: str, what: str, *, at_home: bool = False, **more: Any) -> Any:
        """``what`` is the name of the method; ``at_home`` for the person's own records, which
        their server answers itself. Everything else it hands on to Bluesky."""
        url = f"{self.account['pds']}/xrpc/{what}"
        if self.account["until"] and self.account["until"] < time.time() + 30:
            await self._renew(self.account["access"])
        async with self.http() as http:
            for _ in range(4):
                token = self.account["access"]
                headers = {} if at_home else {"atproto-proxy": APPVIEW}
                if "key" in self.account:
                    headers["Authorization"] = f"DPoP {token}"
                    headers["DPoP"] = proof(self.account["key"], method, url, self._nonce, token)
                else:
                    headers["Authorization"] = f"Bearer {token}"
                reply = await http.request(method, url, headers=headers, **more)
                nonce = reply.headers.get("dpop-nonce", "")
                try:
                    said = reply.json()
                except ValueError:
                    said = {}
                if reply.status_code < 300:
                    self._nonce = nonce or self._nonce
                    return said
                word = str(said.get("error", ""))
                if (
                    nonce
                    and nonce != self._nonce
                    and (
                        word == "use_dpop_nonce"
                        or "use_dpop_nonce" in reply.headers.get("www-authenticate", "")
                    )
                ):
                    self._nonce = nonce
                    continue
                self._nonce = nonce or self._nonce
                if word in ("ExpiredToken", "invalid_token") or reply.status_code == 401:
                    await self._renew(token)
                    continue
                if reply.status_code == 429:
                    raise SocialError("Bluesky asks to wait: too many requests in a short time")
                why = str(said.get("message") or word or reply.status_code)
                raise SocialError(f"Bluesky refused: {why[:300]}")
        raise SocialError(SIGNED_OUT.format(name="Bluesky"))

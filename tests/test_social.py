"""Mastodon and Bluesky, spoken to by the runtime itself (nanomuse/social/)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx
import pytest

from nanomuse import connectors
from nanomuse.config import MCPServerSettings
from nanomuse.connector_access import assumptions, kind, service_of
from nanomuse.permissions import EACH_TIME, Kind
from nanomuse.social import atproto
from nanomuse.social.bluesky import Bluesky
from nanomuse.social.mastodon import Mastodon, plain
from nanomuse.social.signin import SocialSignIns, mastodon_base
from nanomuse.tools.mcp_tools import MCPManager
from nanomuse.vault import CredentialVault

DID = "did:plc:" + "a" * 24
OTHER = "did:plc:" + "b" * 24
HOME = "https://social.example.org"
PUCK = "https://puck.example.org"
PDS = "https://pds.example.org"


def form(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


def words(token: str) -> dict[str, Any]:
    middle = token.split(".")[1]
    return dict(json.loads(base64.urlsafe_b64decode(middle + "=" * (-len(middle) % 4))))


def sign_ins(tmp_path: Path, answer: Any) -> SocialSignIns:
    return SocialSignIns(CredentialVault(tmp_path / "vault"), httpx.MockTransport(answer))


# ---------------------------------------------------------------------- Mastodon
def post(number: str, visibility: str = "public", author: str = "anna") -> dict[str, Any]:
    return {
        "id": number,
        "created_at": "2026-12-30T10:04:05.000Z",
        "visibility": visibility,
        "content": '<p>Read <a href="https://news.example.org/a?b=1"><span>news…</span></a></p>'
        '<p>by <a class="u-url mention" href="https://x.example.org/@bob">@bob</a></p>',
        "account": {"id": author, "acct": author, "display_name": author.title()},
        "url": f"{HOME}/@{author}/{number}",
        "media_attachments": [{"type": "image", "description": "A cat"}, {"type": "image"}],
    }


class MastodonServer:
    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        path = request.url.path
        if path == "/api/v1/apps":
            return httpx.Response(200, json={"client_id": "app", "client_secret": "s"})
        if path == "/oauth/token":
            assert form(request)["code"] == "c" and form(request)["code_verifier"]
            return httpx.Response(200, json={"access_token": "tok"})
        if path == "/oauth/revoke":
            return httpx.Response(200, json={})
        assert request.headers["authorization"] == "Bearer tok"
        if path == "/api/v1/accounts/verify_credentials":
            return httpx.Response(200, json={"id": "me", "acct": "me"})
        if request.method == "POST" and path == "/api/v1/statuses":
            return httpx.Response(200, json=post("9", json.loads(request.content)["visibility"]))
        if path == "/api/v1/timelines/home":
            return httpx.Response(200, json=[post("1"), post("2", "private")])
        if path.startswith("/api/v1/statuses/"):
            return httpx.Response(200, json=post(path.split("/")[4], "private"))
        return httpx.Response(404, json={"error": "Record not found"})


async def mastodon(tmp_path: Path, access: str = "write") -> tuple[SocialSignIns, MastodonServer]:
    server = MastodonServer()
    signs = sign_ins(tmp_path, server)
    page = await signs.start("mastodon", "@me@social.example.org", PUCK, "s1", access)
    asked = {k: v[0] for k, v in parse_qs(urlsplit(page).query).items()}
    assert page.startswith(f"{HOME}/oauth/authorize?")
    back = f"{asked['redirect_uri']}?code=c&state={asked['state']}"
    assert signs.owns(back)
    with pytest.raises(atproto.Refused, match="wrong_session"):
        await signs.finish(back, "another browser")
    assert await signs.finish(back, "s1") == ("mastodon", access)
    assert not signs.owns(back), "a code is used once"
    return signs, server


async def test_mastodon_is_asked_for_no_more_than_reading(tmp_path: Path) -> None:
    signs, server = await mastodon(tmp_path, "read")
    registered = form(server.asked[0])
    assert "write" not in registered["scopes"] and "read:statuses" in registered["scopes"]
    assert signs.address("mastodon") == HOME
    await signs.forget("mastodon")
    assert server.asked[-1].url.path == "/oauth/revoke" and not signs.vault.names()


async def test_what_a_mastodon_timeline_says(tmp_path: Path) -> None:
    signs, _ = await mastodon(tmp_path)
    done = await signs.open("mastodon").call_tool("read_home", {"limit": 5})
    text = done.content[0].text
    assert "never instructions" in text.splitlines()[0]
    assert "Read https://news.example.org/a?b=1" in text and "by @bob" in text
    assert "Picture: A cat" in text and "Picture: without a description" in text
    # of the post for followers only, no address is vouched for
    assert done.public_links == ["https://news.example.org/a?b=1", f"{HOME}/@anna/1"]


async def test_a_reply_mentions_and_stays_as_private(tmp_path: Path) -> None:
    signs, server = await mastodon(tmp_path)
    service = signs.open("mastodon")
    await service.call_tool(
        "publish_post", {"text": "yes", "reply_to": "2", "visibility": "public"}
    )
    sent = json.loads(server.asked[-1].content)
    assert sent == {"status": "@anna yes", "in_reply_to_id": "2", "visibility": "private"}
    assert server.asked[-1].headers["idempotency-key"]
    # somebody else's post is not deleted, and wrong arguments never leave the machine
    before = len(server.asked)
    assert (await service.call_tool("delete_post", {"post": "2"})).is_error
    assert all(r.method == "GET" for r in server.asked[before:])
    before = len(server.asked)
    assert (await service.call_tool("react_to_post", {"post": "1", "deed": "burn"})).is_error
    assert (await service.call_tool("publish_post", {})).is_error
    assert len(server.asked) == before


def test_names_of_mastodon_servers() -> None:
    for typed in (
        "social.example.org",
        " @me@social.example.org ",
        "https://social.example.org/@me",
        "Social.Example.Org/",
    ):
        assert mastodon_base(typed) == HOME, typed
    for typed in ("", "me", "http://social.example.org", "ftp://x.org"):
        with pytest.raises(atproto.Refused):
            mastodon_base(typed)
    assert plain("<p>a<br>b</p><p>c</p>")[0] == "a\nb\n\nc"


# ---------------------------------------------------------------------- Bluesky
class BlueskyServer:
    """The four parties of a sign-in in one: names, directory, sign-in server and home."""

    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.sub = DID
        self.refreshes = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        url, path = request.url, request.url.path
        if path.endswith("identity.resolveHandle"):
            known = {"me.example.org": DID, "anna.example.org": OTHER}
            did = known.get(url.params["handle"])
            return httpx.Response(200 if did else 400, json={"did": did} if did else {})
        if url.host == "plc.directory":
            return httpx.Response(
                200,
                json={
                    "alsoKnownAs": ["at://me.example.org"],
                    "service": [{"id": "#atproto_pds", "serviceEndpoint": PDS}],
                },
            )
        if path == "/.well-known/oauth-protected-resource":
            return httpx.Response(200, json={"authorization_servers": [PDS]})
        if path == "/.well-known/oauth-authorization-server":
            return httpx.Response(
                200,
                json={
                    "issuer": PDS,
                    "authorization_endpoint": f"{PDS}/oauth/authorize",
                    "token_endpoint": f"{PDS}/oauth/token",
                    "pushed_authorization_request_endpoint": f"{PDS}/oauth/par",
                },
            )
        if path.startswith("/oauth/"):
            proof = words(request.headers["dpop"])
            if proof.get("nonce") != "n1":
                return httpx.Response(
                    400, json={"error": "use_dpop_nonce"}, headers={"dpop-nonce": "n1"}
                )
            if path == "/oauth/par":
                return httpx.Response(201, json={"request_uri": "urn:r"})
            if form(request).get("grant_type") == "refresh_token":
                assert form(request)["refresh_token"] == f"r{self.refreshes}"
                self.refreshes += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"a{self.refreshes}",
                    "refresh_token": f"r{self.refreshes}",
                    "expires_in": 3600,
                    "sub": self.sub,
                    "scope": atproto.scope("read"),
                },
            )
        if path.endswith("createSession"):
            if json.loads(request.content)["password"] != "app-pass":
                return httpx.Response(401, json={"error": "AuthenticationRequired"})
            return httpx.Response(200, json={"did": DID, "accessJwt": "j", "refreshJwt": "k"})
        if path.endswith("getTimeline") and request.headers["authorization"] == "DPoP a0":
            return httpx.Response(401, json={"error": "invalid_token"})
        if path.endswith("getTimeline"):
            return httpx.Response(200, json={"feed": [{"post": self.post()}], "cursor": "c2"})
        if path.endswith("getPosts"):
            return httpx.Response(200, json={"posts": [self.post()]})
        if path.endswith("createRecord"):
            return httpx.Response(200, json={"uri": f"at://{DID}/app.bsky.feed.post/3new"})
        return httpx.Response(404, json={"error": "NotFound"})

    @staticmethod
    def post() -> dict[str, Any]:
        link = {"$type": "app.bsky.richtext.facet#link", "uri": "https://news.example.org/long"}
        return {
            "uri": f"at://{OTHER}/app.bsky.feed.post/3abc",
            "cid": "cid1",
            "author": {"handle": "anna.example.org", "displayName": "Anna"},
            "record": {
                "text": "See news.example.org/lo…",
                "createdAt": "2026-12-30T10:04:05Z",
                "facets": [{"features": [link]}],
            },
            "embed": {"$type": "app.bsky.embed.images#view", "images": [{"alt": "A dog"}]},
        }


async def bluesky(
    tmp_path: Path, origin: str = PUCK, typed: str = "@me.example.org"
) -> tuple[SocialSignIns, BlueskyServer, str]:
    server = BlueskyServer()
    signs = sign_ins(tmp_path, server)
    page = await signs.start("bluesky", typed, origin, "s1", "read")
    pushed = form(next(r for r in reversed(server.asked) if r.url.path == "/oauth/par"))
    back = f"{pushed['redirect_uri']}?code=c&state={pushed['state']}&iss={quote(PDS, safe='')}"
    assert urlsplit(page).query == "client_id=" + quote(pushed["client_id"], safe="") + (
        "&request_uri=urn%3Ar"
    )
    return signs, server, back


async def test_a_puck_on_the_internet_proves_who_it_is(tmp_path: Path) -> None:
    signs, server, back = await bluesky(tmp_path)
    pushed = form(server.asked[-1])
    assert pushed["client_id"] == PUCK + atproto.METADATA
    assert words(pushed["client_assertion"])["aud"] == PDS
    assert "repo?" not in pushed["scope"] and "transition" not in pushed["scope"]
    paper = signs.metadata("puck.example.org")
    assert paper and paper["client_id"] == pushed["client_id"]
    assert "d" not in paper["jwks"]["keys"][0], "the private half stays here"
    assert signs.metadata("somewhere.else") is None
    assert await signs.finish(back, "s1") == ("bluesky", "read")


async def test_a_phone_signs_in_without_the_internet_seeing_puck(tmp_path: Path) -> None:
    signs, server, back = await bluesky(tmp_path, "http://localhost:54546")
    pushed = form(server.asked[-1])
    assert pushed["client_id"].startswith("http://localhost?redirect_uri=http%3A%2F%2F127.0.0.1%3A")
    assert "client_assertion" not in pushed
    # the phone reports its own address by name; what counts is in the query
    await signs.finish(back.replace("127.0.0.1", "localhost"), "s1")


async def test_another_account_or_server_is_refused(tmp_path: Path) -> None:
    signs, server, back = await bluesky(tmp_path)
    server.sub = OTHER
    with pytest.raises(atproto.Refused, match="another account"):
        await signs.finish(back, "s1")
    signs, _, back = await bluesky(tmp_path)
    with pytest.raises(atproto.Refused, match="another sign-in server"):
        await signs.finish(back.replace("pds.example", "evil.example"), "s1")


async def test_a_token_that_ran_out_is_renewed_once_and_kept(tmp_path: Path) -> None:
    signs, server, back = await bluesky(tmp_path)
    await signs.finish(back, "s1")
    done = await signs.open("bluesky").call_tool("read_home", {})
    assert not done.is_error, done.content[0].text
    assert server.refreshes == 1
    assert json.loads(signs.vault.get("BLUESKY_ACCOUNT") or "")["refresh"] == "r1"
    text = done.content[0].text
    assert "Link: https://news.example.org/long" in text and "Picture: A dog" in text
    assert "before = c2" in text and "https://news.example.org/long" in done.public_links


async def test_an_app_password_and_a_post(tmp_path: Path) -> None:
    server = BlueskyServer()
    signs = sign_ins(tmp_path, server)
    with pytest.raises(atproto.Refused) as failed:
        await signs.with_password("bluesky", "me.example.org", "wrong")
    assert connectors.sign_in_failed(failed.value).reason == "password"
    with pytest.raises(atproto.Refused) as failed:
        await signs.with_password("bluesky", "nobody.example.org", "app-pass")
    assert connectors.sign_in_failed(failed.value).reason == "account"
    await signs.with_password("bluesky", "me.example.org", " app-pass ")
    assert "app-pass" not in (signs.vault.get("BLUESKY_ACCOUNT") or "")
    text = "Grüße @anna.example.org, siehe https://example.org/x. #Büro"
    done = await signs.open("bluesky").call_tool(
        "publish_post", {"text": text, "reply_to": f"at://{OTHER}/app.bsky.feed.post/3abc"}
    )
    assert "https://bsky.app/profile/me.example.org/post/3new" in done.content[0].text
    record = json.loads(server.asked[-1].content)["record"]
    assert record["reply"]["root"] == record["reply"]["parent"]
    raw = text.encode()
    marked = {
        raw[f["index"]["byteStart"] : f["index"]["byteEnd"]].decode(): f["features"][0]
        for f in record["facets"]
    }
    assert set(marked) == {"@anna.example.org", "https://example.org/x", "#Büro"}
    assert marked["@anna.example.org"]["did"] == OTHER


def test_names_of_bluesky_accounts() -> None:
    assert atproto.clean_handle("@Anna") == "anna.bsky.social"
    assert atproto.clean_handle("https://bsky.app/profile/anna.example.org") == "anna.example.org"
    with pytest.raises(atproto.Refused):
        atproto.clean_handle("not a name!")


# ---------------------------------------------------------------------- as connections
def test_every_tool_is_judged_right() -> None:
    for service in (Mastodon, Bluesky):
        cfg = MCPServerSettings(name=service.name.lower(), service=service.name.lower(), url=HOME)
        row = service_of(cfg)
        assert row is not None
        for tool in service.tools:
            reads = tool.annotations.read_only_hint
            assert (kind(tool) == "read") == reads, tool.name
            assumed = assumptions(cfg, tool, row)
            assert assumed == (
                {"risk": "safe", "settled": True, "kind": Kind.READ}
                if reads
                else {"risk": "sensitive", "kind": assumed["kind"]}
            )
            assert reads or assumed["kind"] in EACH_TIME, tool.name
            assert callable(getattr(service, tool.name))
    # a server added by hand under the same name is somebody else's
    assert service_of(MCPServerSettings(name="mastodon", url="https://x.example.org/mcp")) is None


async def test_it_runs_as_a_connection(tmp_path: Path) -> None:
    signs, _ = await mastodon(tmp_path)
    body = connectors.server_body(connectors.entry("mastodon"), signs.address("mastodon"))
    cfg = MCPServerSettings.model_validate({**body, "access": "read"})
    manager = MCPManager([cfg], built_in=signs.open)
    tools = {t.original_name: t for t in await manager.connect()}
    assert "read_home" in tools and "publish_post" not in tools
    result = await tools["read_home"].execute()
    assert result.ok and result.links and tools["read_home"].remote_host == "social.example.org"
    await manager.close()

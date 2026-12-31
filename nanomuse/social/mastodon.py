"""Mastodon, and the servers that speak its API (https://docs.joinmastodon.org/client/)."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from nanomuse.social.common import (
    LIMIT,
    SIGNED_OUT,
    TIMEOUT,
    Page,
    Service,
    SocialError,
    offered,
    text_field,
    when,
)

READ = (
    "read:accounts read:statuses read:notifications read:search read:bookmarks read:favourites "
    "read:follows"
)
WRITE = f"{READ} write:statuses write:favourites write:bookmarks write:follows"

POST = text_field("The id of the post, or its web address")
ACCOUNT = text_field("Such as @name@server, or the address of the profile")
BEFORE = text_field("Only posts older than this id, to read on")
WHO = {
    "public": "public",
    "unlisted": "quiet public",
    "private": "followers only",
    "direct": "private mention",
}
#: how widely a post is seen, from wide to narrow: a reply is never wider than what it answers
REACH = ["public", "unlisted", "private", "direct"]
NEWS = {
    "mention": "mentioned you",
    "reblog": "boosted your post",
    "favourite": "favourited your post",
    "follow": "follows you now",
    "follow_request": "asks to follow you",
    "poll": "a poll you took part in has ended",
    "status": "posted",
    "update": "edited a post you interacted with",
    "quote": "quoted your post",
}
DEEDS = ("favourite", "unfavourite", "boost", "unboost", "bookmark", "unbookmark")


def plain(html: str) -> tuple[str, list[str]]:
    """The text of a post and the addresses it links to. A link is shown shortened in the page;
    here it stands in full, so that it can be opened."""
    soup = BeautifulSoup(html or "", "html.parser")
    links: list[str] = []
    for a in soup.find_all("a"):
        kinds: Any = a.get("class") or []
        href = str(a.get("href") or "")
        if "mention" in kinds or "hashtag" in kinds or not href.startswith("http"):
            continue
        links.append(href)
        a.replace_with(href)
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for p in soup.find_all("p"):
        p.append("\n\n")
    return soup.get_text().strip(), links


class Mastodon(Service):
    name = "Mastodon"
    tools = [
        offered(
            "read_home",
            "The newest posts of the accounts the person follows on Mastodon.",
            reads=True,
            limit=LIMIT,
            before=BEFORE,
        ),
        offered(
            "read_public",
            "Public posts on Mastodon: what is popular now, what is new on the person's own "
            "server, or posts with a hashtag.",
            ("source",),
            reads=True,
            source=text_field("Which posts", "popular", "local", "hashtag"),
            hashtag=text_field("The hashtag, for source hashtag"),
            limit=LIMIT,
        ),
        offered(
            "read_notifications",
            "Mentions, replies, boosts, favourites and new followers of the person on Mastodon.",
            reads=True,
            only_mentions={"type": "boolean", "description": "Only mentions and replies"},
            limit=LIMIT,
        ),
        offered(
            "get_thread",
            "One Mastodon post with the posts before it and the replies.",
            ("post",),
            reads=True,
            post=POST,
        ),
        offered(
            "get_profile",
            "A Mastodon account and its newest posts. Without an account: the person's own.",
            reads=True,
            account=ACCOUNT,
            limit=LIMIT,
        ),
        offered(
            "search",
            "Search Mastodon for posts, people or hashtags.",
            ("query",),
            reads=True,
            query=text_field("What to look for"),
            kind=text_field("What to find, posts if left out", "posts", "people", "hashtags"),
            limit=LIMIT,
        ),
        offered(
            "list_saved",
            "Posts the person bookmarked or favourited on Mastodon.",
            ("kind",),
            reads=True,
            kind=text_field("Which ones", "bookmarks", "favourites"),
            limit=LIMIT,
        ),
        offered(
            "publish_post",
            "Publish a post or a reply on Mastodon in the person's name. In a reply the author is "
            "mentioned by itself, and it is seen by no more people than the post it answers.",
            ("text",),
            reads=False,
            text=text_field("The whole text, exactly as it is to appear"),
            reply_to=text_field("The id or the web address of the post to answer"),
            visibility=text_field("Who sees it; the person's own setting if left out", *REACH),
            content_warning=text_field("A line shown in place of the text until it is opened"),
            language=text_field("Two letters, such as de"),
        ),
        offered(
            "delete_post",
            "Delete a post of the person's own on Mastodon.",
            ("post",),
            reads=False,
            post=POST,
        ),
        offered(
            "react_to_post",
            "Favourite, boost or bookmark a Mastodon post, or take that back.",
            ("post", "deed"),
            reads=False,
            post=POST,
            deed=text_field("What to do", *DEEDS),
        ),
        offered(
            "follow_account",
            "Follow a Mastodon account, or stop following it.",
            ("account", "deed"),
            reads=False,
            account=ACCOUNT,
            deed=text_field("What to do", "follow", "unfollow"),
        ),
    ]

    def __init__(self, account: dict[str, Any], transport: httpx.AsyncBaseTransport | None = None):
        self.base: str = account["base"]
        self._token: str = account["access_token"]
        self._transport = transport
        self._me: dict[str, Any] | None = None

    async def _call(self, method: str, path: str, **more: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token}", **more.pop("headers", {})}
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
            reply = await client.request(method, self.base + path, headers=headers, **more)
        if reply.status_code == 401:
            raise SocialError(SIGNED_OUT.format(name=self.name))
        try:
            said = reply.json()
        except ValueError:
            said = {}
        if reply.status_code >= 300:
            why = said.get("error") if isinstance(said, dict) else ""
            if reply.status_code == 404:
                raise SocialError(f"Mastodon does not find that ({why or 'not found'})")
            if reply.status_code == 429:
                raise SocialError("Mastodon asks to wait: too many requests in a short time")
            raise SocialError(f"Mastodon refused: {str(why or reply.status_code)[:300]}")
        return said

    async def _own(self) -> dict[str, Any]:
        if self._me is None:
            self._me = await self._call("GET", "/api/v1/accounts/verify_credentials")
        return self._me

    async def _find(self, what: str, kind: str) -> dict[str, Any]:
        """A post or an account by its web address, fetched from its server where needed."""
        found = await self._call(
            "GET", "/api/v2/search", params={"q": what, "type": kind, "resolve": "true", "limit": 1}
        )
        if not found.get(kind):
            raise SocialError("Mastodon does not find that address")
        return dict(found[kind][0])

    async def _post(self, post: str) -> dict[str, Any]:
        if post.startswith("http"):
            return await self._find(post, "statuses")
        return dict(await self._call("GET", f"/api/v1/statuses/{quote(post, safe='')}"))

    async def _account(self, account: str) -> dict[str, Any]:
        if account.startswith("http"):
            return await self._find(account, "accounts")
        name = account.strip().removeprefix("@")
        try:
            return dict(await self._call("GET", "/api/v1/accounts/lookup", params={"acct": name}))
        except SocialError:
            if "@" not in name:
                raise
            return await self._find("@" + name, "accounts")

    # ------------------------------------------------------------------ writing it down
    def _show(self, page: Page, post: dict[str, Any], label: str = "") -> None:
        booster = ""
        if post.get("reblog"):
            booster = f", boosted by {self._who(post['account'])}"
            post = post["reblog"]
        text, links = plain(post.get("content", ""))
        page.add(
            "",
            f"{label}{self._who(post['account'])}{booster}, {when(post.get('created_at'))}, "
            f"{WHO.get(post.get('visibility', ''), post.get('visibility', ''))}, id {post['id']}",
            f"Content warning: {post['spoiler_text']}" if post.get("spoiler_text") else "",
            text,
        )
        for media in post.get("media_attachments") or []:
            what = {"image": "Picture", "video": "Video", "audio": "Audio", "gifv": "Animation"}
            page.add(
                f"{what.get(media.get('type'), 'Attachment')}: "
                f"{media.get('description') or 'without a description'}"
            )
        if poll := post.get("poll"):
            options = "; ".join(
                f"{o['title']} ({o['votes_count']})"
                if o.get("votes_count") is not None
                else str(o["title"])
                for o in poll.get("options") or []
            )
            page.add(f"Poll{', ended' if poll.get('expired') else ''}: {options}")
        page.add(
            f"{post.get('replies_count', 0)} replies, {post.get('reblogs_count', 0)} boosts, "
            f"{post.get('favourites_count', 0)} favourites. {post.get('url') or ''}"
        )
        if post.get("visibility") in ("public", "unlisted"):
            page.links += [*links, *([post["url"]] if post.get("url") else [])]

    def _posts(self, posts: list[dict[str, Any]], nothing: str) -> Page:
        page = Page()
        for post in posts:
            self._show(page, post)
        if not posts:
            page.add(nothing)
        return page

    @staticmethod
    def _who(account: dict[str, Any]) -> str:
        return f"{account.get('display_name') or account.get('username')} (@{account.get('acct')})"

    # ------------------------------------------------------------------ reading
    async def read_home(self, limit: int = 20, before: str = "") -> Page:
        more = {"max_id": before} if before else {}
        posts = await self._call("GET", "/api/v1/timelines/home", params={"limit": limit, **more})
        return self._posts(posts, "Nothing new there.")

    async def read_public(self, source: str, hashtag: str = "", limit: int = 20) -> Page:
        params: dict[str, Any] = {"limit": limit}
        if source == "hashtag":
            if not hashtag.strip("# "):
                raise SocialError("which hashtag? Give it as `hashtag`")
            path = f"/api/v1/timelines/tag/{quote(hashtag.strip('# '), safe='')}"
        elif source == "popular":
            path = "/api/v1/trends/statuses"
        else:
            path, params["local"] = "/api/v1/timelines/public", "true"
        return self._posts(await self._call("GET", path, params=params), "No posts there.")

    async def read_notifications(self, only_mentions: bool = False, limit: int = 20) -> Page:
        params: dict[str, Any] = {"limit": limit}
        if only_mentions:
            params["types[]"] = "mention"
        page = Page()
        for item in await self._call("GET", "/api/v1/notifications", params=params):
            what = NEWS.get(item.get("type", ""), str(item.get("type")))
            who = self._who(item["account"]) if item.get("account") else ""
            head = f"{who} {what}, {when(item.get('created_at'))}".strip()
            if item.get("status"):
                self._show(page, item["status"], f"{head}: ")
            else:
                page.add("", head)
        if not page.lines:
            page.add("No notifications.")
        return page

    async def get_thread(self, post: str) -> Page:
        one = await self._post(post)
        around = await self._call("GET", f"/api/v1/statuses/{one['id']}/context")
        page = Page()
        for before in (around.get("ancestors") or [])[-20:]:
            self._show(page, before, "Before: ")
        self._show(page, one, "The post: ")
        for reply in (around.get("descendants") or [])[:40]:
            self._show(page, reply, "Reply: ")
        return page

    async def get_profile(self, account: str = "", limit: int = 10) -> Page:
        who = await self._account(account) if account else await self._own()
        about, links = plain(who.get("note", ""))
        page = Page(links=links)
        page.add(
            f"{self._who(who)}, {who.get('followers_count', 0)} followers, follows "
            f"{who.get('following_count', 0)}, {who.get('statuses_count', 0)} posts. "
            f"{who.get('url') or ''}",
            about,
        )
        for row in who.get("fields") or []:
            page.add(f"{row.get('name')}: {plain(row.get('value', ''))[0]}")
        posts = await self._call(
            "GET",
            f"/api/v1/accounts/{who['id']}/statuses",
            params={"limit": limit, "exclude_replies": "true"},
        )
        for post in posts:
            self._show(page, post)
        return page

    async def search(self, query: str, kind: str = "posts", limit: int = 20) -> Page:
        wanted = {"posts": "statuses", "people": "accounts", "hashtags": "hashtags"}[kind]
        found = await self._call(
            "GET", "/api/v2/search", params={"q": query, "type": wanted, "limit": limit}
        )
        rows = found.get(wanted) or []
        if kind == "posts":
            return self._posts(
                rows, "No posts found. Not every Mastodon server can search the text of posts."
            )
        page = Page()
        for row in rows:
            if kind == "people":
                page.add(f"{self._who(row)}: {plain(row.get('note', ''))[0][:200]}")
            else:
                page.add(f"#{row.get('name')}")
        if not rows:
            page.add("Nothing found.")
        return page

    async def list_saved(self, kind: str, limit: int = 20) -> Page:
        return self._posts(
            await self._call("GET", f"/api/v1/{kind}", params={"limit": limit}), "Nothing there."
        )

    # ------------------------------------------------------------------ in the person's name
    async def publish_post(
        self,
        text: str,
        reply_to: str = "",
        visibility: str = "",
        content_warning: str = "",
        language: str = "",
    ) -> Page:
        body: dict[str, Any] = {"status": text}
        if reply_to:
            to = await self._post(reply_to)
            author = to["account"]["acct"]
            if to["account"]["id"] != (await self._own())["id"] and f"@{author}" not in text:
                body["status"] = f"@{author} {text}"
            body["in_reply_to_id"] = to["id"]
            reach = to.get("visibility", "public")
            if reach in REACH and REACH.index(visibility or "public") < REACH.index(reach):
                visibility = reach
        for key, value in (
            ("visibility", visibility),
            ("spoiler_text", content_warning),
            ("language", language),
        ):
            if value:
                body[key] = value
        # the same post sent twice, after a dropped connection, is published once
        once = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        done = await self._call(
            "POST", "/api/v1/statuses", json=body, headers={"Idempotency-Key": once}
        )
        page = Page()
        page.add(
            f"Published ({WHO.get(done.get('visibility', ''), '')}), id {done['id']}. "
            f"{done.get('url') or ''}"
        )
        return page

    async def delete_post(self, post: str) -> Page:
        one = await self._post(post)
        if one["account"]["id"] != (await self._own())["id"]:
            raise SocialError("that post belongs to somebody else")
        await self._call("DELETE", f"/api/v1/statuses/{one['id']}")
        return Page(["Deleted."])

    async def react_to_post(self, post: str, deed: str) -> Page:
        one = await self._post(post)
        path = {"boost": "reblog", "unboost": "unreblog"}.get(deed, deed)
        await self._call("POST", f"/api/v1/statuses/{one['id']}/{path}")
        return Page([f"Done: {deed}, the post by {self._who(one['account'])}."])

    async def follow_account(self, account: str, deed: str) -> Page:
        who = await self._account(account)
        now = await self._call("POST", f"/api/v1/accounts/{who['id']}/{deed}")
        asked = deed == "follow" and now.get("requested")
        return Page(
            [f"Done: {deed}, {self._who(who)}." + (" They have to agree first." if asked else "")]
        )

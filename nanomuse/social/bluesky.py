"""What Puck can do at Bluesky (https://docs.bsky.app/docs/api/)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from nanomuse.social.atproto import Caller, Refused, clean_handle, did_of
from nanomuse.social.common import LIMIT, Page, Service, SocialError, offered, text_field, when

POST = text_field("The address of the post: at://… as listed, or its page on bsky.app")
ACCOUNT = text_field("Such as name.bsky.social")
NEWS = {
    "like": "liked your post",
    "repost": "reposted your post",
    "follow": "follows you now",
    "mention": "mentioned you",
    "reply": "replied to you",
    "quote": "quoted your post",
}
DEEDS = {
    "like": ("app.bsky.feed.like", "like"),
    "repost": ("app.bsky.feed.repost", "repost"),
}
_URL = re.compile(r"https?://[^\s<>\"]+[^\s<>\".,;:!?)\]}'’”]")
_MENTION = re.compile(r"(?<![\w@./])@((?:[a-zA-Z0-9-]+\.)+[a-zA-Z][a-zA-Z0-9-]*[a-zA-Z0-9])")
_TAG = re.compile(r"(?<![\w&/])#(\w*[^\W\d]\w*)")


def page_of(uri: str, handle: str) -> str:
    return f"https://bsky.app/profile/{handle}/post/{uri.rsplit('/', 1)[-1]}"


class Bluesky(Service):
    name = "Bluesky"
    tools = [
        offered(
            "read_home",
            "The newest posts of the accounts the person follows on Bluesky.",
            reads=True,
            limit=LIMIT,
            before=text_field("The mark at the end of an earlier answer, to read on"),
        ),
        offered(
            "read_notifications",
            "Mentions, replies, likes, reposts and new followers of the person on Bluesky.",
            reads=True,
            only_mentions={"type": "boolean", "description": "Only mentions, replies and quotes"},
            limit=LIMIT,
        ),
        offered(
            "get_thread",
            "One Bluesky post with the posts before it and the replies.",
            ("post",),
            reads=True,
            post=POST,
        ),
        offered(
            "get_profile",
            "A Bluesky account and its newest posts. Without an account: the person's own.",
            reads=True,
            account=ACCOUNT,
            limit=LIMIT,
        ),
        offered(
            "search",
            "Search Bluesky for posts or people.",
            ("query",),
            reads=True,
            query=text_field("What to look for"),
            kind=text_field("What to find, posts if left out", "posts", "people"),
            limit=LIMIT,
        ),
        offered(
            "publish_post",
            "Publish a post or a reply on Bluesky in the person's name, seen by everybody. At most "
            "300 characters. Addresses, @names and #tags become links by themselves.",
            ("text",),
            reads=False,
            text=text_field("The whole text, exactly as it is to appear"),
            reply_to=text_field("The address of the post to answer"),
            language=text_field("Two letters, such as de"),
        ),
        offered(
            "delete_post",
            "Delete a post of the person's own on Bluesky.",
            ("post",),
            reads=False,
            post=POST,
        ),
        offered(
            "react_to_post",
            "Like or repost a Bluesky post, or take that back.",
            ("post", "deed"),
            reads=False,
            post=POST,
            deed=text_field("What to do", "like", "unlike", "repost", "unrepost"),
        ),
        offered(
            "follow_account",
            "Follow a Bluesky account, or stop following it.",
            ("account", "deed"),
            reads=False,
            account=ACCOUNT,
            deed=text_field("What to do", "follow", "unfollow"),
        ),
    ]

    def __init__(self, call: Caller):
        self.call = call

    async def _did(self, account: str) -> str:
        try:
            async with self.call.http() as http:
                return await did_of(http, clean_handle(account))
        except Refused as exc:
            raise SocialError(f"Bluesky does not know the account {account}") from exc

    async def _uri(self, post: str) -> str:
        if post.startswith("at://"):
            who, _, rest = post.removeprefix("at://").partition("/")
            return post if who.startswith("did:") else f"at://{await self._did(who)}/{rest}"
        page = re.search(r"/profile/([^/?#]+)/post/([a-z0-9]+)", post)
        if not page:
            raise SocialError("give the post as at://… or as its address on bsky.app")
        return f"at://{await self._did(page[1])}/app.bsky.feed.post/{page[2]}"

    async def _one(self, post: str) -> dict[str, Any]:
        found = await self.call(
            "GET", "app.bsky.feed.getPosts", params={"uris": await self._uri(post)}
        )
        if not found.get("posts"):
            # a post of one's own from a moment ago is at home before Bluesky lists it
            _, _, did, collection, key = (await self._uri(post)).split("/")
            if did != self.call.did:
                raise SocialError("Bluesky does not find that post")
            at = {"repo": did, "collection": collection, "rkey": key}
            own = await self.call("GET", "com.atproto.repo.getRecord", at_home=True, params=at)
            author = {"handle": self.call.account["handle"]}
            return {"uri": own["uri"], "cid": own["cid"], "record": own["value"], "author": author}
        return dict(found["posts"][0])

    # ------------------------------------------------------------------ writing it down
    @staticmethod
    def _who(author: dict[str, Any]) -> str:
        return f"{author.get('displayName') or author.get('handle')} (@{author.get('handle')})"

    def _show(self, page: Page, post: dict[str, Any], label: str = "", more: str = "") -> None:
        record, author = post.get("record") or {}, post.get("author") or {}
        text = str(record.get("text", ""))
        # the shown text shortens addresses; the full ones are kept beside it
        links = [
            str(feature["uri"])
            for facet in record.get("facets") or []
            for feature in facet.get("features") or []
            if feature.get("uri")
        ]
        page.add("", f"{label}{self._who(author)}{more}, {when(record.get('createdAt'))}", text)
        self._embedded(page, post.get("embed") or {}, links)
        for link in links:
            if link not in text:
                page.add(f"Link: {link}")
        address = page_of(str(post.get("uri", "")), str(author.get("handle")))
        page.add(
            f"{post.get('replyCount', 0)} replies, {post.get('repostCount', 0)} reposts, "
            f"{post.get('likeCount', 0)} likes. {address}"
        )
        page.links += [*links, address]

    def _embedded(self, page: Page, embed: dict[str, Any], links: list[str]) -> None:
        for picture in embed.get("images") or []:
            page.add(f"Picture: {picture.get('alt') or 'without a description'}")
        if "video" in str(embed.get("$type")):
            page.add(f"Video: {embed.get('alt') or 'without a description'}")
        if card := embed.get("external"):
            page.add(f"Links to: {card.get('title') or ''} {card.get('uri')}")
            links.append(str(card.get("uri")))
        if media := embed.get("media"):
            self._embedded(page, media, links)
        quoted = embed.get("record") or {}
        quoted = quoted.get("record") if "author" not in quoted and "record" in quoted else quoted
        if quoted and quoted.get("author"):
            value = quoted.get("value") or {}
            page.add(f"Quotes {self._who(quoted['author'])}: {value.get('text', '')}")

    def _feed(self, said: dict[str, Any], nothing: str) -> Page:
        page = Page()
        for item in said.get("feed") or []:
            by = (item.get("reason") or {}).get("by")
            parent = ((item.get("reply") or {}).get("parent") or {}).get("author")
            more = f", reposted by {self._who(by)}" if by else ""
            if parent:
                more += f", in reply to {self._who(parent)}"
            self._show(page, item["post"], more=more)
        if not page.lines:
            page.add(nothing)
        elif said.get("cursor"):
            page.add("", f"To read on: before = {said['cursor']}")
        return page

    # ------------------------------------------------------------------ reading
    async def read_home(self, limit: int = 20, before: str = "") -> Page:
        params = {"limit": limit, **({"cursor": before} if before else {})}
        return self._feed(
            await self.call("GET", "app.bsky.feed.getTimeline", params=params), "Nothing new there."
        )

    async def read_notifications(self, only_mentions: bool = False, limit: int = 20) -> Page:
        params: dict[str, Any] = {"limit": limit}
        if only_mentions:
            params["reasons"] = ["mention", "reply", "quote"]
        said = await self.call("GET", "app.bsky.notification.listNotifications", params=params)
        page = Page()
        for item in said.get("notifications") or []:
            reason = str(item.get("reason"))
            head = f"{self._who(item['author'])} {NEWS.get(reason, reason)}"
            page.add("", f"{head}, {when(item.get('indexedAt'))}")
            if reason in ("mention", "reply", "quote"):
                address = page_of(item["uri"], item["author"]["handle"])
                page.add(str((item.get("record") or {}).get("text", "")), address)
        if not page.lines:
            page.add("No notifications.")
        return page

    async def get_thread(self, post: str) -> Page:
        said = await self.call(
            "GET",
            "app.bsky.feed.getPostThread",
            params={"uri": await self._uri(post), "depth": 6, "parentHeight": 20},
        )
        thread = said.get("thread") or {}
        if "post" not in thread:
            raise SocialError(
                "Bluesky does not show that post: it is deleted or its author is away"
            )
        page, before, up = Page(), [], thread.get("parent")
        while up and "post" in up:
            before.append(up["post"])
            up = up.get("parent")
        for one in reversed(before):
            self._show(page, one, "Before: ")
        self._show(page, thread["post"], "The post: ")
        shown = 0

        def replies(node: dict[str, Any]) -> None:
            nonlocal shown
            for reply in node.get("replies") or []:
                if "post" in reply and shown < 40:
                    shown += 1
                    to = self._who(node["post"]["author"]) if node is not thread else ""
                    self._show(page, reply["post"], "Reply: ", f", to {to}" if to else "")
                    replies(reply)

        replies(thread)
        return page

    async def get_profile(self, account: str = "", limit: int = 10) -> Page:
        did = await self._did(account) if account else self.call.did
        who = await self.call("GET", "app.bsky.actor.getProfile", params={"actor": did})
        said = await self.call(
            "GET",
            "app.bsky.feed.getAuthorFeed",
            params={"actor": did, "limit": limit, "filter": "posts_no_replies"},
        )
        page = self._feed(said, "No posts yet.")
        head = [
            f"{self._who(who)}, {who.get('followersCount', 0)} followers, follows "
            f"{who.get('followsCount', 0)}, {who.get('postsCount', 0)} posts",
            str(who.get("description") or ""),
        ]
        page.lines[:0] = [line for line in head if line]
        return page

    async def search(self, query: str, kind: str = "posts", limit: int = 20) -> Page:
        if kind == "people":
            said = await self.call(
                "GET", "app.bsky.actor.searchActors", params={"q": query, "limit": limit}
            )
            page = Page()
            for who in said.get("actors") or []:
                page.add(f"{self._who(who)}: {str(who.get('description') or '')[:200]}")
        else:
            said = await self.call(
                "GET",
                "app.bsky.feed.searchPosts",
                params={"q": query, "limit": limit, "sort": "latest"},
            )
            page = Page()
            for post in said.get("posts") or []:
                self._show(page, post)
        if not page.lines:
            page.add("Nothing found.")
        return page

    # ------------------------------------------------------------------ in the person's name
    async def _record(self, collection: str, record: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        body = {
            "repo": self.call.did,
            "collection": collection,
            "record": {"$type": collection, "createdAt": now, **record},
        }
        return dict(
            await self.call("POST", "com.atproto.repo.createRecord", at_home=True, json=body)
        )

    async def _remove(self, uri: str) -> None:
        _, _, did, collection, key = uri.split("/")
        if did != self.call.did:
            raise SocialError("that belongs to somebody else")
        body = {"repo": did, "collection": collection, "rkey": key}
        await self.call("POST", "com.atproto.repo.deleteRecord", at_home=True, json=body)

    async def _facets(self, text: str) -> list[dict[str, Any]]:
        """What in the text is a link, counted in bytes as the protocol wants it."""

        def at(start: int, end: int, feature: dict[str, str]) -> dict[str, Any]:
            first = len(text[:start].encode())
            return {
                "index": {"byteStart": first, "byteEnd": first + len(text[start:end].encode())},
                "features": [feature],
            }

        kind = "app.bsky.richtext.facet#"
        facets = [
            at(*m.span(), {"$type": kind + "link", "uri": m.group()}) for m in _URL.finditer(text)
        ]
        taken = [m.span() for m in _URL.finditer(text)]
        for m in _TAG.finditer(text):
            if not any(a <= m.start() < b for a, b in taken):
                facets.append(at(*m.span(), {"$type": kind + "tag", "tag": m[1]}))
        for m in _MENTION.finditer(text):
            try:
                did = await self._did(m[1])
            except SocialError:
                continue  # nobody by that name: it stays plain text
            facets.append(at(*m.span(), {"$type": kind + "mention", "did": did}))
        return facets

    async def publish_post(self, text: str, reply_to: str = "", language: str = "") -> Page:
        record: dict[str, Any] = {"text": text}
        if facets := await self._facets(text):
            record["facets"] = facets
        if language:
            record["langs"] = [language]
        if reply_to:
            to = await self._one(reply_to)
            here = {"uri": to["uri"], "cid": to["cid"]}
            root = ((to.get("record") or {}).get("reply") or {}).get("root") or here
            record["reply"] = {"root": root, "parent": here}
        done = await self._record("app.bsky.feed.post", record)
        address = page_of(done["uri"], str(self.call.account["handle"]))
        return Page([f"Published. {done['uri']} {address}"])

    async def delete_post(self, post: str) -> Page:
        await self._remove(await self._uri(post))
        return Page(["Deleted."])

    async def react_to_post(self, post: str, deed: str) -> Page:
        one = await self._one(post)
        collection, mine = DEEDS[deed.removeprefix("un")]
        already = (one.get("viewer") or {}).get(mine)
        if deed.startswith("un"):
            if already:
                await self._remove(already)
        elif not already:
            await self._record(collection, {"subject": {"uri": one["uri"], "cid": one["cid"]}})
        return Page([f"Done: {deed}, the post by {self._who(one['author'])}."])

    async def follow_account(self, account: str, deed: str) -> Page:
        did = await self._did(account)
        who = await self.call("GET", "app.bsky.actor.getProfile", params={"actor": did})
        already = (who.get("viewer") or {}).get("following")
        if deed == "unfollow":
            if already:
                await self._remove(already)
        elif not already:
            await self._record("app.bsky.graph.follow", {"subject": did})
        return Page([f"Done: {deed}, {self._who(who)}."])

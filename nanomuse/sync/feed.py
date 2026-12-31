"""The Feed on every device of the account, through the relay's ``/v1/sync/feed``.

Each device mirrors its *own* finished Feed entries: the last word of a background run
(quiet ones too) and the posts written for the person. The others show them with the name
of the device they came from. Nothing here becomes a chat message, starts a run or sends a
notification. Approvals, questions and files are left out because they can only be
answered or opened where they are, and prepared posts because they are checked against
evidence that stays on their device; only the personal post of the day goes along.

It rides on conversation sync: the same account, the same switch, the same relay pause.
``[sync] feed`` and Data controls decide per device whether its Feed takes part."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import TYPE_CHECKING, Any

from nanomuse.cloud import CloudError
from nanomuse.logger import logger
from nanomuse.reminders.store import name_of
from nanomuse.tools.feed_tools import DAY_AREA

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService
    from nanomuse.sync.engine import ConversationSync

DELAY_S = 2.0
BATCH = 100
PAGE = 500
MAX_ROUNDS = 20
#: what a device sends when it first takes part: its recent Feed, not its whole history
BACKFILL_DAYS = 30
BACKFILL_MAX = 200
#: how many entries of the other devices are kept here
KEEP = 500


def _pictures(item: dict[str, Any]) -> dict[str, Any]:
    """The addresses in it that load by themselves, where there are any."""
    return {"pictures": list(item["pictures"])} if item.get("pictures") else {}


def _headline(label: str) -> str:
    """ "Working on your goal: X" is the step's label; X says enough elsewhere. A routine's
    label is its name; up to 1.0.12 it was the start of its instructions."""
    if label.startswith("Working on your goal: "):
        return label.split(": ", 1)[1]
    if label.startswith("Routine: "):
        return name_of(label.split(": ", 1)[1])
    return label


class FeedSync:
    def __init__(self, svc: MuseService, sync: ConversationSync):
        self.svc = svc
        self.sync = sync
        self.path = svc.data_dir / "feed_sync.json"
        self.state: dict[str, Any] = {
            "account_id": "",
            "cursor": 0,
            "enabled": bool(svc.settings.sync.feed),
            # own entry id → [the account it belongs to, the digest last sent]; an empty
            # digest: not sent, or deleted on another device and never to be sent again
            "own": {},
            # the other devices' entries, by id, as the relay gave them
            "remote": {},
            # likes set here that the relay has not heard of, by entry id
            "likes": {},
        }
        self._task: asyncio.Task[None] | None = None
        self._waiting = False
        self._again = False
        self._unsupported = False
        self._load()

    # ------------------------------------------------------------------ what this device keeps
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            for key, default in self.state.items():
                if isinstance(data.get(key), type(default)):
                    self.state[key] = data[key]

    def _save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False), "utf-8")
            tmp.replace(self.path)
        except OSError as exc:  # pragma: no cover
            logger.warning("could not save feed sync state: {}", exc)

    @property
    def enabled(self) -> bool:
        return bool(self.state["enabled"])

    @property
    def active(self) -> bool:
        return self.enabled and self.sync.active and not self._unsupported

    # ------------------------------------------------------------------ what the Feed shows
    def runs(self) -> list[dict[str, Any]]:
        """The other devices' background results, shaped like the runtime's own Feed items.
        ``thread`` is the synced copy of the chat here, or "" when there is none."""
        out = []
        for row in self._remote("run"):
            thread = self.sync.thread_of(row["cid"]) if row.get("cid") else None
            out.append(
                {
                    "id": row["id"],
                    "ts": row["ts"],
                    "kind": "background",
                    "title": row["title"],
                    "text": row["text"],
                    "thread": thread.id if thread else "",
                    "thread_title": thread.title if thread else "",
                    "path": None,
                    "quiet": bool(row.get("quiet")),
                    "device_name": row["device_name"],
                    **_pictures(row),
                }
            )
        return out

    def posts(self) -> list[dict[str, Any]]:
        return [
            {
                "id": row["id"],
                "ts": row["ts"],
                "title": row["title"],
                "body": row["text"],
                "area": row.get("area") or "",
                "prompt": "",
                "liked": bool(row.get("liked")),
                "device_name": row["device_name"],
                **_pictures(row),
            }
            for row in self._remote("post")
        ]

    def _remote(self, kind: str) -> list[dict[str, Any]]:
        if not self.enabled or not self.sync.enabled:
            return []
        return [r for r in self.state["remote"].values() if r["kind"] == kind]

    # ------------------------------------------------------------------ hooks
    def set_enabled(self, on: bool) -> None:
        """On: this device's recent entries go up and the others' come in. Off: neither, and
        the others' disappear here; what was already sent stays until it is deleted."""
        if bool(on) == self.enabled:
            return
        self.state["enabled"] = bool(on)
        self._save()
        self._publish()
        self.soon(0)

    def account_changed(self, account_id: str) -> None:
        """What is in the Feed when another account signs in belongs to the one before and
        never goes to the new one. The first account takes over what nobody owned yet."""
        self._unsupported = False
        previous = str(self.state["account_id"])
        if account_id and account_id != previous:
            if previous:
                for fid in self._local()[0]:
                    self.state["own"].setdefault(fid, [previous, ""])
            self.state.update(account_id=account_id, cursor=0, remote={}, likes={})
            self._save()
            self._publish()
        self.soon()

    def start(self) -> None:
        if not self.state["account_id"] and self.sync.account_id:
            self.state["account_id"] = self.sync.account_id
            self._save()
        self.soon()

    def resend(self) -> None:
        """The relay's store may be empty: conversation sync was switched off and on."""
        account = self.state["account_id"]
        self.state["own"] = {
            fid: own for fid, own in self.state["own"].items() if own[0] != account or not own[1]
        }
        self.state["cursor"] = 0
        self._save()
        self.soon()

    def reconnected(self) -> None:
        self._unsupported = False
        self.soon(0)

    def on_frame(self, frame: dict[str, Any]) -> None:
        if str(frame.get("from") or "") != self.svc.hub.device_id and int(
            frame.get("cursor") or 0
        ) > int(self.state["cursor"]):
            self.soon(0)

    def cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()

    async def stop(self) -> None:
        self.cancel()
        if self._task is not None:
            await asyncio.wait([self._task])

    def soon(self, delay: float | None = None) -> None:
        """One round in a moment; a request during a round is answered by one more."""
        if not self.active or self.sync._stopped:
            return
        if self._task is not None and not self._task.done():
            self._again = self._again or not self._waiting
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # a direct call outside the server
            return
        self._waiting = True
        self._task = loop.create_task(
            self._later(DELAY_S if delay is None else delay), name="feed-sync"
        )

    async def _later(self, delay: float) -> None:
        await asyncio.sleep(delay)
        while True:
            self._waiting = self._again = False
            await self.round()
            if not self._again or not self.active:
                return

    # ------------------------------------------------------------------ one round
    async def round(self) -> None:
        """Pull, then push: a deletion made elsewhere is known before anything is sent."""
        if not self.active:
            return
        session = self.sync._session()
        self.sync.client.cloud.api_key = self.svc.hub._key()
        try:
            await self._pull(session)
            await self._push(session)
        except CloudError as exc:
            if not self.sync._current(session):
                return
            if exc.status in (404, 405):
                self._unsupported = True
                logger.debug("feed sync: this relay does not have /v1/sync/feed yet")
                return
            self.sync._note_error(exc)

    async def _pull(self, session: tuple[int, int]) -> None:
        changed = False
        for _ in range(MAX_ROUNDS):
            page = await self.sync.client.feed(int(self.state["cursor"]), PAGE)
            if not self.sync._current(session):
                return
            for row in page.get("entries") or []:
                changed = self._apply(row) or changed
            self.state["cursor"] = int(page.get("cursor") or self.state["cursor"])
            if not page.get("more"):
                break
        if changed:
            newest = sorted(self.state["remote"].values(), key=lambda r: r["ts"], reverse=True)
            self.state["remote"] = {r["id"]: r for r in newest[:KEEP]}
            self._publish()
        self._save()

    def _apply(self, row: Any) -> bool:
        from nanomuse.sync.engine import _iso

        if not isinstance(row, dict) or not (fid := str(row.get("id") or "")):
            return False
        prefix = self._fid("")
        if fid.startswith(prefix):
            if row.get("deleted"):
                self.state["own"][fid] = [self.state["account_id"], ""]
                self.svc.drop_feed_post(lambda post_id: self._fid(post_id) == fid)
            elif "liked" in row and fid not in self.state["likes"]:
                self.svc.like_feed_post(
                    lambda post_id: self._fid(post_id) == fid, bool(row["liked"])
                )
            return False
        if row.get("deleted"):
            return self.state["remote"].pop(fid, None) is not None
        if row.get("kind") not in ("run", "post"):
            return False
        seen = self.sync.pictures_of(row, str(row.get("text") or ""))
        self.state["remote"][fid] = {
            "id": fid,
            "kind": row["kind"],
            "ts": _iso(row.get("created_at")),
            "title": str(row.get("title") or ""),
            "text": str(row.get("text") or ""),
            "area": str(row.get("area") or ""),
            "cid": str(row.get("cid") or ""),
            "quiet": bool(row.get("quiet")),
            "liked": bool(self.state["likes"].get(fid, row.get("liked"))),
            "device_name": str(row.get("device_name") or row.get("device") or ""),
            **({"pictures": seen} if seen else {}),
        }
        return True

    async def _push(self, session: tuple[int, int]) -> None:
        account = self.state["account_id"]
        here, entries = self._local()
        own = self.state["own"]
        digests: dict[str, str] = {}
        out: list[dict[str, Any]] = []
        for entry in entries:
            fid = entry["id"]
            known = own.get(fid)
            digest = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
            if known is not None and (known[0] != account or known[1] in ("", digest)):
                continue
            digests[fid] = digest
            out.append(entry)
        # what is no longer in this device's Feed (a post or a chat was deleted) goes
        # everywhere; what another account owns waits until that account is back
        for fid, known in list(own.items()):
            if fid in here:
                continue
            if known[0] == account and known[1]:
                out.append({"id": fid, "deleted": True})
            elif known[0] == account or not known[1]:
                del own[fid]
        # the relay keeps a like apart from the entry, and a new entry starts without one
        likes = self.state["likes"]
        for fid in self._liked():
            if fid in digests and fid not in own:
                likes.setdefault(fid, True)
        out += [{"id": fid, "liked": liked} for fid, liked in likes.items()]
        for start in range(0, len(out), BATCH):
            batch = out[start : start + BATCH]
            await self.sync.client.push_feed(self.svc.hub.device_id, batch)
            if not self.sync._current(session):
                return
            for entry in batch:
                if entry.get("deleted"):
                    own.pop(entry["id"], None)
                elif "kind" not in entry:
                    # changed again while this was on its way: that goes next time
                    if likes.get(entry["id"]) == entry["liked"]:
                        del likes[entry["id"]]
                else:
                    own[entry["id"]] = [account, digests[entry["id"]]]
            self._save()

    def like(self, fid: str, liked: bool) -> bool:
        """The person liked another device's post here, or took it back."""
        row = self.state["remote"].get(fid)
        if row is None or row["kind"] != "post" or not self.enabled:
            return False
        if bool(row.get("liked")) != liked:
            row["liked"] = liked
            self._publish()
            self._queue_like(fid, liked)
        return True

    def liked_here(self, post_id: str, liked: bool) -> None:
        """The person liked one of this device's own posts."""
        fid = self._fid(post_id)
        known = self.state["own"].get(fid)
        mine = known is None or (known[0] == self.state["account_id"] and known[1])
        if self.active and mine and any(self._shared(p) for p in self._posts(fid)):
            self._queue_like(fid, liked)

    def _queue_like(self, fid: str, liked: bool) -> None:
        self.state["likes"][fid] = liked
        self._save()
        self.soon(0)

    def _posts(self, fid: str) -> list[dict[str, Any]]:
        posts = self.svc.feed_posts()["posts"]
        return [p for p in posts if self._fid(str(p.get("id") or "")) == fid]

    def _liked(self) -> set[str]:
        posts = self.svc.feed_posts()["posts"]
        return {self._fid(str(p.get("id") or "")) for p in posts if p.get("liked")}

    @staticmethod
    def _shared(post: dict[str, Any]) -> bool:
        """Prepared posts stay on their device, the personal post of the day goes along."""
        return "source_revisions" not in post or post.get("area") == DAY_AREA

    async def delete(self, fid: str) -> bool:
        """The person deleted another device's post here: it goes on every device."""
        if fid not in self.state["remote"] or not self.active:
            return False
        session = self.sync._session()
        self.sync.client.cloud.api_key = self.svc.hub._key()
        await self.sync.client.push_feed(self.svc.hub.device_id, [{"id": fid, "deleted": True}])
        if self.sync._current(session):
            self.state["remote"].pop(fid, None)
            self._save()
            self._publish()
        return True

    # ------------------------------------------------------------------ this device's own entries
    def _fid(self, local_id: str) -> str:
        """Unique in the account and the same on every try."""
        return f"{self.svc.hub.device_id}:{local_id}".lower()

    def _local(self) -> tuple[set[str], list[dict[str, Any]]]:
        """The ids of everything in this device's own Feed, and the entries that may be sent
        now: finished, recent, not another device's work, newest first."""
        from nanomuse.sync.engine import _unix

        here: set[str] = set()
        found: list[dict[str, Any]] = []
        for thread in self.svc.threads.values():
            sendable = not (
                thread.busy
                or thread.device
                or thread.remote_from
                or thread.main_of
                or not self.sync._mine(thread)
            )
            for item in self.svc._feed_of(thread):
                if item["kind"] != "background" or item.get("running"):
                    continue
                fid = self._fid(item["id"])
                here.add(fid)
                if sendable:
                    found.append(
                        {
                            "id": fid,
                            "kind": "run",
                            "title": _headline(item["title"]),
                            "text": item["text"],
                            "cid": self.sync.cid_of(thread.id) or "",
                            "quiet": item["quiet"],
                            "created_at": _unix(item["ts"]),
                            **_pictures(item),
                        }
                    )
        for post in self.svc.feed_posts()["posts"]:
            fid = self._fid(str(post.get("id") or ""))
            here.add(fid)
            if self._shared(post):
                found.append(
                    {
                        "id": fid,
                        "kind": "post",
                        "title": str(post.get("title") or ""),
                        "text": str(post.get("body") or ""),
                        "area": str(post.get("area") or ""),
                        "created_at": _unix(post.get("ts")),
                        **_pictures(post),
                    }
                )
        cutoff = time.time() - BACKFILL_DAYS * 86400
        recent = [e for e in found if e["created_at"] >= cutoff]
        recent.sort(key=lambda e: e["created_at"], reverse=True)
        return here, recent[:BACKFILL_MAX][::-1]  # oldest first

    def _publish(self) -> None:
        self.svc.bus.publish({"kind": "feed_posts"})

"""The account's chats, asked from a phone and answered here (docs/hub.md, "The account's server").

A phone does not think for itself: a message written there runs in the same synced chat on the
account's always-on runtime, and the phone shows what happens. Unlike a ``task`` (``turns.py``)
there is no conversation of its own per device. The message lands in the main chat or in the side
chat with that ``cid``, under the ``mid`` the phone gave it, so it is one message however often it
arrives: by the hub, by the sync, or by both.

* ``chat.send`` accepts the message, durably, and answers at once. The run has no time limit of
  the hub's; it goes on when the phone is gone.
* ``chat.reply`` is ``chat.send`` for a message that answers another one or a post of the Feed
  (``reply_to``). It has a name of its own so that an older server refuses it instead of running
  the words without what they refer to.
* ``chat.send`` with ``choice`` is a tapped answer to the question that is open. ``answered``
  says that it is not open any more, and the message is not in the chat then.
* ``chat.watch`` replays the steps of that run and follows it to its end.
* ``chat.status`` says what became of a message. A phone that lost the connection asks this first.
* ``chat.stop`` is the stop button. ``chat.seen`` says the answer is on the screen, so no
  notification is needed.
* ``voice.speak`` reads a piece of an answer aloud with the voice chosen here, and
  ``voice.delete`` deletes the recording of a voice message, everywhere.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import re
import sqlite3
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from nanomuse import replies
from nanomuse.agent.core import Incoming
from nanomuse.cloud import CloudError
from nanomuse.confirm import card_note
from nanomuse.hub.client import HubError, IncomingCall
from nanomuse.llm.factory import llm_ready
from nanomuse.logger import logger
from nanomuse.sentinel.grants import normalize_wire_grant_target
from nanomuse.server.events import STOPPED_NOTICE
from nanomuse.server.failures import spelled_out
from nanomuse.server.questions import Answered
from nanomuse.speech.client import SpeechError

if TYPE_CHECKING:
    from nanomuse.hub.service import HubService
    from nanomuse.schema import Attachment
    from nanomuse.server.service import Thread

ACTIONS = (
    "chat.send",
    "chat.reply",
    "chat.watch",
    "chat.status",
    "chat.stop",
    "chat.seen",
    "voice.speak",
    "voice.delete",
)
#: one ``chat.watch`` lasts this long at most; the relay ends any call after 15 minutes
WATCH_S = 10 * 60.0
#: how often the text of a growing answer is sent while it is written
TICK_S = 0.4
#: how long a phone has to say it shows the answer before the notification goes out
SEEN_S = 4.0
#: the files of an answer may take this long to reach the relay before the answer goes without them
FILES_S = 45.0
MAX_FILES = 20
KEEP_DAYS = 90
_ID = re.compile(r"[a-z0-9][a-z0-9._:-]{3,63}")
_SHA = re.compile(r"[0-9a-f]{64}")

Key = tuple[str, str, str]  # relay, account, mid


@dataclass
class LiveMessage:
    key: Key
    thread: Thread
    event_id: str
    sender: str
    finished: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class Taking:
    """A message on its way in: its files are fetched, its chat is looked up. No receipt yet."""

    key: Key
    digest: str
    attempt: int
    stopped: bool = False
    over: asyncio.Event = field(default_factory=asyncio.Event)


class ChatEndpoint:
    def __init__(self, hub: HubService):
        self.hub = hub
        self.instance = uuid.uuid4().hex
        self.live: dict[str, LiveMessage] = {}  # mid → the message under way
        self.taking: dict[Key, Taking] = {}
        # approval card → the devices that were shown it; only they may answer
        self.approvals: dict[str, set[str]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._seen: OrderedDict[str, None] = OrderedDict()

    @property
    def offered(self) -> bool:
        """Only the account's always-on runtime takes chats; any other computer does not."""
        roles = getattr(self.hub.svc, "roles", None)
        return bool(roles is not None and roles.on)

    # ------------------------------------------------------------------ calls
    async def handle(self, call: IncomingCall) -> None:
        if not self.offered:
            await call.fail("unknown_action", "this computer is not the account's server")
            return
        try:
            relay, account = await self._account(call)
            if call.action in ("chat.send", "chat.reply"):
                result = await self._send(call, relay, account)
            elif call.action == "chat.watch":
                result = self._heard_too(call, await self._watch(call, relay, account))
            elif call.action == "chat.status":
                result = self._heard_too(call, self._status((relay, account, self._mid(call))))
            elif call.action == "voice.speak":
                result = await self._speak(call)
            elif call.action == "voice.delete":
                try:
                    self.hub.svc.voice.delete_by_mid(self._mid(call))
                except ValueError as exc:
                    raise HubError("busy", str(exc)) from None
                result = {"ok": True}
            elif call.action == "chat.stop":
                result = await self._stop(call, relay, account)
            else:
                self._note_seen(self._mid(call))
                result = {"ok": True}
        except HubError as exc:
            await call.fail(exc.code, exc.message)
        except (sqlite3.Error, OSError):
            await call.fail("storage", "Could not save the message")
        else:
            await call.result(result)

    async def _account(self, call: IncomingCall) -> tuple[str, str]:
        account = await self.hub.turns._account(call)
        return self.hub.cloud.base_url.rstrip("/"), account

    @staticmethod
    def _mid(call: IncomingCall) -> str:
        mid = str(call.args.get("mid") or "").strip().lower()
        if not _ID.fullmatch(mid):
            raise HubError("usage", "mid is required")
        return mid

    @staticmethod
    def _chat(call: IncomingCall) -> dict[str, Any]:
        chat = call.args.get("chat")
        return chat if isinstance(chat, dict) else {}

    def _cid(self, call: IncomingCall) -> str:
        cid = str(self._chat(call).get("cid") or "").strip().lower()
        if not _ID.fullmatch(cid):
            raise HubError("usage", "chat.cid is required")
        return cid

    async def thread_of(self, call: IncomingCall) -> Thread | None:
        """The chat a device names in ``chat``; None when it is another account's."""
        chat = self._chat(call)
        kind = "main" if chat.get("kind") == "main" else "side"
        title = str(chat.get("title") or "")
        return await self.hub.svc.sync.thread_for(
            self._cid(call), kind, title, call.sender_id, call.sender_name
        )

    async def _send(self, call: IncomingCall, relay: str, account: str) -> dict[str, Any]:
        mid = self._mid(call)
        key = (relay, account, mid)
        text = str(call.args.get("text") or "")
        cid = self._cid(call)
        files = self._wanted_files(call.args.get("attachments"))
        if not text.strip() and not files:
            raise HubError("usage", "text or attachments are required")
        if voice := any(f["voice"] for f in files):
            if text.strip() or len(files) != 1:
                raise HubError("usage", "a voice message is one recording and nothing else")
            if not self.hub.svc.voice.can("listen"):
                raise HubError("no_recogniser", "Choose a model for recognising speech first")
        about = None
        if call.action == "chat.reply":
            try:
                about = replies.clean(call.args.get("reply_to"))
            except ValueError as exc:
                raise HubError("usage", str(exc)) from None
            if about is None:
                raise HubError("usage", "reply_to is required")
        choice = call.args.get("choice") if call.action == "chat.send" else None
        if choice is not None:
            if not isinstance(choice, dict) or files:
                raise HubError("usage", "choice is the id of a question and the n of an answer")
            choice = {"id": str(choice.get("id") or ""), "n": choice.get("n")}
        more = about or choice
        said = [cid, text, [f["sha256"] for f in files], *([more] if more else [])]
        request = json.dumps(said, ensure_ascii=False)
        digest = hashlib.sha256(request.encode()).hexdigest()
        attempt = call.args.get("attempt")
        attempt = attempt if isinstance(attempt, int) and 0 <= attempt < 10_000 else 0
        lock = self._locks.setdefault(mid, asyncio.Lock())
        try:
            async with lock:
                known = self._status(key, digest)
                if known["state"] == "accepted":
                    return known
                if known["state"] != "unknown" and attempt <= known["attempt"]:
                    return known  # a higher number is the person's own *try again*
                svc = self.hub.svc
                if not llm_ready(self.hub.settings.llm, svc.app.vault, svc.data_dir):
                    raise HubError("no_model", "Set a model on the server first")
                epoch = self.hub.account_epoch
                taking = self.taking[key] = Taking(key, digest, attempt)
                # its words are there already: only its run is wanted again, and the recording
                # may be deleted
                heard = voice and svc.voice.has_words(mid)
                try:
                    attachments = []
                    for f in [] if heard else files:
                        attachments.append(await self._fetch(f))
                        if taking.stopped:
                            break
                    thread = None
                    if not taking.stopped:
                        thread = await self.thread_of(call)
                    if taking.stopped:
                        return {"state": "cancelled", "attempt": attempt}
                    if self.hub.account_epoch != epoch or call._client is not self.hub.client:
                        raise HubError("not_ready", "The account changed")
                    if thread is None:
                        raise HubError("not_ready", "This chat belongs to another account")
                    seconds = files[0]["seconds"] if voice else None
                    self._start(
                        call,
                        key,
                        digest,
                        attempt,
                        cid,
                        thread,
                        text,
                        attachments,
                        seconds,
                        about,
                        choice,
                    )
                    return {"state": "accepted", "attempt": attempt}
                finally:
                    del self.taking[key]
                    taking.over.set()
        finally:
            if not lock.locked():
                self._locks.pop(mid, None)

    def _start(
        self,
        call: IncomingCall,
        key: Key,
        digest: str,
        attempt: int,
        cid: str,
        thread: Thread,
        text: str,
        files: list[Attachment],
        seconds: float | None = None,
        about: dict[str, Any] | None = None,
        choice: dict[str, Any] | None = None,
    ) -> None:
        """The receipt first, then the message. Nothing here waits, so a second arrival of the
        same message cannot come between the two."""
        mid, now = key[2], time.time()
        # what is after this belongs to the run: a message asked again has older answers
        last = thread.timeline.events[-1]["id"] if thread.timeline.events else ""
        known = self.hub.svc.sync.find(mid)
        language = str(call.args.get("language") or "")[:20]
        # *Allow this time*: a model on the internet may answer this one
        once = call.args.get("via") == "internet"
        with contextlib.closing(self._db()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO chat_messages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (*key, cid, thread.id, self.instance, "accepted", "{}", digest, attempt, now),
            )
            db.execute("DELETE FROM chat_messages WHERE created < ?", (now - KEEP_DAYS * 86400,))
        live = LiveMessage(key, thread, "", call.sender_id)
        self.live[mid] = live
        try:
            if seconds is not None and not files:
                event = self.hub.svc.voice.run_again(thread, mid, language, once, about)
            else:
                event = self.hub.svc.send(
                    thread.id,
                    text,
                    files=[a.path for a in files],
                    language=language,
                    via="internet" if once else "",
                    origin={
                        "mid": mid,
                        "via_device": call.sender_id,
                        "via_device_name": call.sender_name,
                    },
                    voice=seconds is not None,
                    seconds=seconds or 0.0,
                    reply_to=about,
                    choice=choice,
                )
        except ValueError as exc:
            self.live.pop(mid, None)
            with contextlib.closing(self._db()) as db, db:
                db.execute("DELETE FROM chat_messages WHERE relay=? AND account=? AND mid=?", key)
            code = "answered" if isinstance(exc, Answered) else "busy"
            raise HubError(code, str(exc)) from None
        live.event_id = last if known else str(event["id"])
        if not thread.busy and mid not in self._waiting(thread):
            # answered without a run (the avatar studio took it)
            self._settle([live], {"state": "completed", "text": ""})

    @staticmethod
    def _wanted_files(value: Any) -> list[dict[str, Any]]:
        files = []
        for f in value if isinstance(value, list) else []:
            sha = str(f.get("sha256") or "").lower() if isinstance(f, dict) else ""
            if not _SHA.fullmatch(sha):
                raise HubError("usage", "every attachment needs its sha256")
            files.append(
                {
                    "sha256": sha,
                    "name": str(f.get("name") or "file")[:200],
                    "mime": str(f.get("mime") or "")[:100],
                    "voice": f.get("voice") is True,
                    "seconds": float(s) if isinstance(s := f.get("seconds"), int | float) else 0.0,
                }
            )
        if len(files) > MAX_FILES:
            raise HubError("usage", f"at most {MAX_FILES} attachments")
        return files

    async def _fetch(self, wanted: dict[str, Any]) -> Attachment:
        """A file the phone put on the relay, checked against its hash, into the workspace."""
        try:
            data, _mime = await self.hub.cloud.get_blob(wanted["sha256"])
        except CloudError as exc:
            raise HubError("file_missing", f"{wanted['name']}: {exc}") from None
        if await asyncio.to_thread(lambda: hashlib.sha256(data).hexdigest()) != wanted["sha256"]:
            raise HubError("file_missing", f"{wanted['name']} did not arrive whole")
        try:
            return self.hub.svc.save_upload(wanted["name"], data, voice=wanted["voice"])
        except ValueError as exc:
            raise HubError("file_too_large", str(exc)) from None

    async def _stop(self, call: IncomingCall, relay: str, account: str) -> dict[str, Any]:
        key = (relay, account, self._mid(call))
        live = self.live.get(key[2])
        if live is None or live.key != key:
            return self._stop_early(call, key)
        for _ in range(50):  # accepted a moment ago: the run has not taken it yet
            if live.finished.is_set() or self.hub.svc.stop_thread(live.thread.id):
                break
            await asyncio.sleep(0.02)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(live.finished.wait(), 10)
        status = self._status(key)
        return {"stopped": status["state"] == "cancelled", **status}

    def _stop_early(self, call: IncomingCall, key: Key) -> dict[str, Any]:
        """Stopped before it runs: while it is taken in, or before it is here at all. The
        receipt says so, and the message finds it when it comes. Nothing here waits."""
        taking = self.taking.get(key)
        known = self._status(key)
        attempt = call.args.get("attempt")
        attempt = attempt if isinstance(attempt, int) and 0 <= attempt < 10_000 else 0
        digest = ""
        if taking is not None:
            attempt, digest = max(attempt, taking.attempt), taking.digest
        elif known["state"] != "unknown" and attempt <= known["attempt"]:
            return {"stopped": known["state"] == "cancelled", **known}
        with contextlib.closing(self._db()) as db, db:
            db.execute(
                "INSERT INTO chat_messages VALUES (?,?,?,'','',?,'cancelled','{}',?,?,?) "
                "ON CONFLICT DO UPDATE SET state=excluded.state, value=excluded.value, "
                "attempt=excluded.attempt, instance=excluded.instance",
                (*key, self.instance, digest, attempt, time.time()),
            )
        if taking is not None:
            taking.stopped = True
        return {"stopped": True, "state": "cancelled", "attempt": attempt}

    def _note_seen(self, mid: str) -> None:
        self._seen[mid] = None
        while len(self._seen) > 500:
            self._seen.popitem(last=False)

    def may_answer(self, approval_id: str, device: str) -> bool:
        return device in self.approvals.get(approval_id, ())

    # ------------------------------------------------------------------ the receipt
    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.hub.svc.data_dir / "hub-turns.sqlite", timeout=2)
        db.execute("""CREATE TABLE IF NOT EXISTS chat_messages (
            relay TEXT, account TEXT, mid TEXT, cid TEXT, thread TEXT, instance TEXT,
            state TEXT, value TEXT, request TEXT, attempt INTEGER, created REAL,
            PRIMARY KEY (relay,account,mid))""")
        return db

    def _status(self, key: Key, digest: str = "") -> dict[str, Any]:
        taking = self.taking.get(key)
        with contextlib.closing(self._db()) as db:
            row = db.execute(
                "SELECT state, value, request, attempt FROM chat_messages "
                "WHERE relay=? AND account=? AND mid=?",
                key,
            ).fetchone()
        if taking is not None and not taking.stopped:
            return {"state": "accepted", "attempt": taking.attempt}
        if row is None:
            return {"state": "unknown"}
        state, value, request, attempt = row
        live = key[2] in self.live
        if digest and request and request != digest:  # none: stopped before it was here
            raise HubError("conflict", "This message id belongs to a different message")
        if live:  # at work, or its answer's files are still on their way to the relay
            return {"state": "accepted", "attempt": attempt}
        if state == "accepted":
            # accepted by a process that is gone: its run went with it
            return {"state": "interrupted", "attempt": attempt}
        outcome = json.loads(value)
        if "ask" in outcome:  # as it is now: somebody may have answered since
            found = self.hub.svc.sync.find(str(outcome.get("mid") or ""))
            del outcome["ask"]
            outcome |= _ask(found[1]) if found is not None else {}
        return {"state": state, "attempt": attempt, **outcome}

    # ------------------------------------------------------------------ the end of a run
    @staticmethod
    def _queued(thread: Thread) -> set[str]:
        waiting = list(thread.inbox._queue)  # type: ignore[attr-defined]
        return {i.mid for i in waiting if isinstance(i, Incoming) and i.mid}

    def _waiting(self, thread: Thread) -> set[str]:
        """What has no run yet: queued, or a recording that is still being recognised."""
        return self._queued(thread) | self.hub.svc.voice.waiting(thread.id)

    def voice_over(self, mid: str, outcome: dict[str, Any]) -> None:
        """A voice message came to its end without a run."""
        if (live := self.live.get(mid)) is not None:
            self._settle([live], outcome)

    def run_settled(self, thread: Thread) -> None:
        """A run of ``thread`` ended: every message it took in has its outcome now. One that
        arrived too late for it is still in the queue and gets a run of its own."""
        waiting = self._waiting(thread)
        done = [m for mid, m in self.live.items() if m.thread is thread and mid not in waiting]
        if not done:
            return
        if self.hub.svc.threads.get(thread.id) is not thread:
            self._settle(done, {"state": "cancelled"})
            return
        outcome = self._outcome(thread, done[0].event_id)
        if outcome is not None:
            self._settle(done, outcome)

    def dropped(self, thread_id: str) -> None:
        """The chat is gone, and with it what was asked in it."""
        self._settle(
            [m for m in self.live.values() if m.thread.id == thread_id], {"state": "cancelled"}
        )

    def _outcome(self, thread: Thread, since: str) -> dict[str, Any] | None:
        for ev in reversed(self._after(thread, since)):
            if ev.get("via_device") or ev.get("delivery"):
                continue  # of another device, or a reminder that came in between
            kind = ev.get("type")
            if kind == "assistant" and ev.get("final") and not ev.get("quiet"):
                return {
                    "state": "completed",
                    "text": str(ev.get("text") or ""),
                    "mid": self.hub.svc.sync.mid_of(thread, ev),
                    "event": ev["id"],
                    **_pictures(ev),
                    **_ask(ev),
                    # very personal: a phone does not read it aloud to a whole room
                    **({"stays_here": True} if ev.get("stays_here") else {}),
                    # another model than the one that was asked: named under the answer
                    **({"stood_in": ev["stood_in"]} if ev.get("stood_in") else {}),
                }
            if kind == "notice" and ev.get("text") == STOPPED_NOTICE:
                return {"state": "cancelled"}
            if kind == "notice" and ev.get("level") == "error":
                return {
                    "state": "failed",
                    "error": str(ev.get("code") or "failed"),
                    "text": spelled_out(ev),
                    # the sentence and the names in it, for a phone with words of its own
                    **({"say": ev["text"], "names": ev["vars"]} if ev.get("vars") else {}),
                }
        if self.hub.svc._closing:
            return None  # the server is stopping: `interrupted` after the restart
        return {"state": "failed", "error": "empty_reply", "text": ""}

    @staticmethod
    def _after(thread: Thread, event_id: str) -> list[dict[str, Any]]:
        events = thread.timeline.events
        at = next((i for i, e in enumerate(events) if e.get("id") == event_id), -1)
        return list(events[at + 1 :])

    def _settle(self, done: list[LiveMessage], outcome: dict[str, Any]) -> None:
        if not done:
            return
        event_id = outcome.pop("event", "")
        self._record(done, outcome)
        task = asyncio.create_task(self._finish(done, outcome, event_id), name="chat-finish")
        self.hub._tasks.add(task)
        task.add_done_callback(self.hub._tasks.discard)

    def _record(self, done: list[LiveMessage], outcome: dict[str, Any]) -> None:
        value = json.dumps({k: v for k, v in outcome.items() if k != "state"}, ensure_ascii=False)
        try:
            with contextlib.closing(self._db()) as db, db:
                db.executemany(
                    "UPDATE chat_messages SET state=?, value=? "
                    "WHERE relay=? AND account=? AND mid=?",
                    [(outcome["state"], value, *m.key) for m in done],
                )
        except sqlite3.Error:
            logger.exception("could not record the end of a chat message")

    async def _finish(
        self, done: list[LiveMessage], outcome: dict[str, Any], event_id: str
    ) -> None:
        thread = done[0].thread
        try:
            event = thread.timeline.get(event_id) if event_id else None
            if event is not None and event.get("made"):
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(FILES_S):
                        await self.hub.svc.sync.upload(event)
                files = [f for f in self.hub.svc.sync._attachments(event) if f.get("sha256")]
                if files:
                    outcome["attachments"] = files
                    self._record(done, outcome)
        except Exception:  # noqa: BLE001 - the answer counts, with or without its files
            logger.exception("the files of an answer were not sent")
        finally:
            for m in done:
                if self.live.get(m.key[2]) is m:
                    del self.live[m.key[2]]
                m.finished.set()
        if outcome["state"] in ("completed", "failed"):
            await self._announce(done, outcome)

    async def _announce(self, done: list[LiveMessage], outcome: dict[str, Any]) -> None:
        """The answer is ready and no phone says it shows it: a notification."""
        svc = self.hub.svc
        if "ask" in outcome:
            return  # a question has a notification of its own
        ids = [m.key[2] for m in done] + [str(outcome.get("mid") or "")]
        await asyncio.sleep(SEEN_S)
        if any(i in self._seen for i in ids) or not svc.push.reachable:
            return
        failed = outcome["state"] == "failed"
        svc.answer_ready(done[0].thread.id, str(outcome.get("text") or ""), failed=failed)

    # ------------------------------------------------------------------ following a run
    async def _watch(self, call: IncomingCall, relay: str, account: str) -> dict[str, Any]:
        key = (relay, account, self._mid(call))
        if (taking := self.taking.get(key)) is not None and not taking.stopped:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(taking.over.wait(), WATCH_S)
        live = self.live.get(key[2])
        if live is None or live.key != key:
            status = self._status(key)
            if status["state"] in ("completed", "failed", "cancelled"):
                await self._replay(call, key[2])
            return status
        svc, thread = self.hub.svc, live.thread
        follower = _Follower(self, call, thread, key[2])
        queue = svc.bus.subscribe()
        finished = asyncio.create_task(live.finished.wait())
        deadline = time.monotonic() + WATCH_S
        try:
            await follower.heard()
            for ev in self._after(thread, live.event_id):
                await follower.event(ev)
            while time.monotonic() < deadline:
                try:
                    async with asyncio.timeout(TICK_S):
                        await follower.message(await queue.get())
                except TimeoutError:
                    if not svc.bus.subscribed(queue):
                        # a burst dropped this follower: listen again and catch up
                        queue = svc.bus.subscribe()
                        await follower.heard()
                        for ev in self._after(thread, live.event_id):
                            await follower.event(ev)
                await follower.text()
                if finished.done() and queue.empty():
                    return self._status(key)
            return self._status(key)
        finally:
            finished.cancel()
            svc.bus.unsubscribe(queue)

    def _heard_too(self, call: IncomingCall, status: dict[str, Any]) -> dict[str, Any]:
        """What was recognised in a voice message, or why nothing was."""
        found = self.hub.svc.sync.find(self._mid(call))
        heard = _heard(found[1]) if found is not None else None
        return {**status, "heard": heard} if heard is not None else status

    async def _speak(self, call: IncomingCall) -> dict[str, Any]:
        """One piece of a text as sound, and how many pieces there are. The phone asks for the
        next while one plays, so the voice begins with the first sentence."""
        part, voice, speed = (call.args.get(k) for k in ("part", "voice", "speed"))
        try:
            sound, parts = await self.hub.svc.voice.speak(
                str(call.args.get("text") or ""),
                part if isinstance(part, int) and part >= 0 else 0,
                str(call.args.get("language") or "")[:20],
                voice[:120] if isinstance(voice, str) else None,
                min(max(float(speed), 0.25), 4.0) if isinstance(speed, int | float) else None,
            )
        except SpeechError as exc:
            raise HubError(f"voice_{exc.code}", exc.detail) from None
        audio = base64.b64encode(sound).decode("ascii")
        return {"parts": parts, "audio": audio, "mime": "audio/wav"}

    async def _replay(self, call: IncomingCall, mid: str) -> None:
        """The steps of a run that ended while nobody watched, up to the next message."""
        found = self.hub.svc.sync.find(mid)
        if found is None:
            return
        thread, event = found
        follower = _Follower(self, call, thread, mid)
        for ev in self._after(thread, event["id"]):
            if ev.get("type") == "user":
                break
            await follower.event(ev)


def _heard(ev: dict[str, Any]) -> dict[str, Any] | None:
    if not ev.get("voice"):
        return None
    return {
        "state": str(ev["voice"]),
        "text": str(ev.get("text") or ""),
        "code": str(ev.get("voice_code") or ""),
    }


def _ask(ev: dict[str, Any]) -> dict[str, Any]:
    """The answer is a question that is open: what the phone needs for its buttons."""
    ask = ev.get("ask") or {}
    if not ask.get("open"):
        return {}
    # when, by this clock: the phone tells from it what was written before the question
    at = int(datetime.fromisoformat(str(ev["ts"])).timestamp())
    return {"ask": {"text": ask["text"], "options": ask["options"], "at": at}}


def _pictures(ev: dict[str, Any]) -> dict[str, Any]:
    """The addresses in a reply that the phone may load from without being asked."""
    return {"pictures": list(ev["pictures"])} if ev.get("pictures") else {}


class _Follower:
    """The run's cards as hub events. Each names its card, so a repeated one changes what is
    already on the screen instead of adding to it."""

    def __init__(self, chats: ChatEndpoint, call: IncomingCall, thread: Thread, mid: str = ""):
        self.chats, self.call, self.thread, self.mid = chats, call, thread, mid
        self._sent: dict[str, dict[str, Any]] = {}
        self._writing = ""
        self._text_at = 0.0

    async def _say(self, name: str, body: dict[str, Any]) -> None:
        if self._sent.get(name) != body:
            self._sent[name] = body
            await self.call.event(body)

    async def message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("kind")
        if kind in ("event", "update"):
            ev = msg.get("event") or {}
            if ev.get("thread") == self.thread.id:
                await self.event(ev)
        elif kind == "status":
            status = msg.get("status") or {}
            if status.get("thread") == self.thread.id and status.get("state") != "idle":
                detail = str(status.get("detail") or "")[:200]
                await self._say(
                    "status", {"stage": "status", "state": status["state"], "detail": detail}
                )
        elif msg.get("thread") == self.thread.id:
            if kind == "delta":
                self._writing = str(msg.get("id") or "")
            elif kind == "stream_end":
                self._writing = ""
                if msg.get("discard"):
                    await self._put_text(str(msg.get("id") or ""), "")

    async def heard(self) -> None:
        """The words of the voice message this run is about."""
        found = self.chats.hub.svc.sync.find(self.mid)
        if found is not None:
            await self.event(found[1])

    async def text(self) -> None:
        """The answer as far as it is written, not more often than ``TICK_S``."""
        written = self.chats.hub.svc.ui._stream_buf.get(self.thread.id, "")
        if self._writing and written and time.monotonic() - self._text_at >= TICK_S:
            self._text_at = time.monotonic()
            await self._put_text(self._writing, written, growing=True)

    async def _put_text(
        self, eid: str, text: str, growing: bool = False, pictures: dict[str, Any] | None = None
    ) -> None:
        if not text and f"text:{eid}" not in self._sent:
            return
        body: dict[str, Any] = {"stage": "text", "id": eid, "text": text, "interim": True}
        body.update(pictures or {})
        if growing:
            body["growing"] = True
        await self._say(f"text:{eid}", body)

    async def event(self, ev: dict[str, Any]) -> None:
        kind, eid, status = ev.get("type"), str(ev.get("id") or ""), ev.get("status")
        if ev.get("mid") == self.mid and (heard := _heard(ev)) is not None:
            await self._say("heard", {"stage": "heard", **heard})
        if ev.get("via_device"):
            return
        if kind == "tool":
            await self._say(
                f"tool:{eid}",
                {
                    "stage": "tool",
                    "id": eid,
                    "name": ev.get("tool"),
                    "summary": ev.get("summary", ""),
                    "title": ev.get("title") or "",
                },
            )
            if status in ("ok", "error", "blocked"):
                await self._say(
                    f"done:{eid}",
                    {
                        "stage": "tool_result",
                        "id": eid,
                        "name": ev.get("tool"),
                        "ok": status == "ok",
                        "summary": str(ev.get("output") or "")[:600],
                    },
                )
        elif kind == "assistant" and not ev.get("quiet"):
            await self._put_text(eid, str(ev.get("text") or ""), pictures=_pictures(ev))
        elif kind == "approval":
            await self._approval(ev, eid, status)

    async def _approval(self, ev: dict[str, Any], eid: str, status: Any) -> None:
        if status != "pending":
            self.chats.approvals.pop(eid, None)
            await self._say(
                f"approval:{eid}",
                {"stage": "approval_result", "approval_id": eid, "status": status},
            )
            return
        self.chats.approvals.setdefault(eid, set()).add(self.call.sender_id)
        hub = self.chats.hub
        body: dict[str, Any] = {
            "stage": "approval",
            "approval_id": eid,
            "preview": ev.get("summary", ""),
            "risk": ev.get("risk", "moderate"),
            "reason": "; ".join(ev.get("warnings") or ev.get("reasons") or []),
            "device": hub.device_name,
            "timeout": int(hub.settings.server.approval_timeout),
        }
        body.update(card_note(ev))
        if ev.get("covers"):
            body["covers"] = str(ev["covers"])
        if (target := normalize_wire_grant_target(ev.get("grant_target"))) is not None:
            body["grant_target"] = target
        await self._say(f"approval:{eid}", body)


__all__ = ["ACTIONS", "ChatEndpoint"]

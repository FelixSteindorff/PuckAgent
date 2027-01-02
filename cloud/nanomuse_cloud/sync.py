"""Conversation sync (0.19): the text of an account's conversations, kept so every device of
the account shows the same chats and a new device can catch up.

What is stored: conversations (an id, a kind, a title, which device started it) and messages
(an id, the role, the text — cut at 16 KB — and the names and sizes of attachments). Never a
file, never a picture, never anything of another account. One change counter per account
gives every accepted change a `seq`; a device keeps the highest seq it has seen (its cursor)
and asks for what came after it.

The main chat is one conversation for the whole account: the first `main` a device pushes
sets its id; a second one is refused with `main_exists` and the id to use instead. The
relay keeps the one it already has — devices' clocks disagree, the arrival order does not,
and every client already handles the refusal.

On by default for a signed-in account; turning it off deletes everything stored. Deleting
a chat tombstones the conversation (so the other devices drop it) and removes its texts at
once; tombstones go after 30 days. By default there is no per-account cap on synced
conversations or messages (`LIMITS["conversations"]` and `LIMITS["messages"]` are `None`);
if a positive integer limit is explicitly set, excess messages are trimmed oldest-first and
excess side conversations are refused with `conversation_limit`.

Main first (0.20, contract C9). A device that only wants the account's main conversation
pulls with ``scope=main``; a fresh device asks for the tail — ``since=0&tail=300`` — and
gets the newest messages with their conversations instead of the whole store, so the first
sign-in shows a chat in seconds however big the history is. Presence rides alongside: a
device says ``working`` on a conversation when a turn starts there and when it ends; the
relay tells the account's other sockets and remembers the latest ``working: true`` for ten
minutes, in memory only — it is a hint for the screen, not data worth a table. Since 0.31
a `working: true` also says what the run is doing right now: a `state` (`working` or
`waiting`) and the step's own words as `detail`, so the other devices see the run move
instead of only its start and its end.

The Feed: a device may also mirror its own finished Feed entries (`push_feed`), so what it
found shows on the others without becoming a chat message. Text only. An entry belongs to
the device that wrote it; the others may like or delete it but not change it. It lives under the
same switch and the same change counter, with its own reads: a client that only knows
conversations never sees it.

Feedback (0.36): the person's thumb on a reply belongs to the message, so it shows on every
device and reaches the one that learns from it. It has its own `feedback_seq`: the message
itself does not move, and an older client, which reads only `messages`, never notices.

A message may say `stays_here` (0.37): it belongs to a conversation that used a tool which is
there only when the person asks, and no device learns from it or posts it by itself.

An attachment may say `voice` and `seconds` (0.39): it is the recording of a voice message,
whose words are the message's text. A recording can go while its words stay: the device that
keeps the account's time limit says so (`/v1/sync/recordings`), the file is removed from the
store, the attachment stays as `gone`, and the other devices hear of it by the message's own
`recording_seq`. Like the thumb, it does not move the message.

A conversation may say `title_auto` (0.40): the runtime made its title, for a chat that was
called `instead_of` when it looked. It is taken only while the chat is still called that or has
no title; a person's name replaces it whatever the clocks say.

A reply or a Feed entry may carry `pictures` (0.41): the addresses in its text that an app may
load by itself. Only the account's own runtime knows which came from the person or a public page
and not from the model, so the list is taken from that device alone (`is_server`) and left out
of anybody else's rows.

A message of the person's may say `reply_to` (0.42): which message or Feed entry it answers, with
the beginning of its text as it was then, so that a device without the original can show it.

A reply may say `ask` (0.44): it is a question, with the answers a person can tap. Taken from the
account's own runtime alone, like `pictures`. A chat has one open question at most, so a later
message of the person's or a later question takes `ask` off the earlier ones. The message keeps its
`seq`: a device that has it already sees the later message itself.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from typing import Any

from .db import Database
from .service import CloudError

TEXT_BYTES_LIMIT = 16384
LIMITS: dict[str, int | None] = {"messages": None, "text_bytes": TEXT_BYTES_LIMIT, "conversations": None}
MAX_POST_MESSAGES = 200
DEFAULT_PAGE = 500
MAX_PAGE = 1000
TOMBSTONE_DAYS = 30
MAX_ATTACHMENTS = 20
# addresses of a reply or a post that load by themselves (0.41)
MAX_PICTURES = 50
#: the longest step text presence carries (0.31): the other devices render one line
DETAIL_CAP = 160
KINDS = ("main", "side")
FEED_KINDS = ("run", "post")
#: the newest live Feed entries kept per account; older ones are dropped without a tombstone
FEED_KEEP = 500
MAX_POST_FEED = 100
ROLES = ("user", "assistant")
VOTES = ("up", "down", "")
VOTE_REASONS = ("wrong", "unhelpful", "unsafe", "slow", "other", "")
MAX_POST_VOTES = 100
MAX_POST_RECORDINGS = 200
SCOPES = ("all", "main")
MAX_TAIL = 500
# how long a device's `working: true` stands without a `working: false` (the device may
# have lost its network mid-turn; the readers' line goes away on its own)
WORKING_TTL_S = 10 * 60
_ID = re.compile(r"^[a-z0-9][a-z0-9._:-]{3,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
REPLY_KINDS = ("message", "post")
MAX_REPLY_TEXT = 300
_REPLY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
_WEB_ADDRESS = re.compile(r"https?://[^\s<>\"\\]{1,3990}")


def now() -> int:
    return int(time.time())


# -- pure helpers -----------------------------------------------------------------------------


def valid_id(value: object) -> str | None:
    """A conversation or message id: lower-case, 4–64 of letters, digits, . _ : -  (a UUID v4
    fits; so does anything a device mints that is not a secret). None when it is not one."""
    if not isinstance(value, str):
        return None
    s = value.strip().lower()
    return s if _ID.match(s) else None


def cut_text(text: object, limit: int = TEXT_BYTES_LIMIT) -> tuple[str, bool]:
    """The text as stored: cut at `limit` UTF-8 bytes without splitting a character, and
    whether it was cut. Not a string → empty."""
    if not isinstance(text, str):
        return "", False
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text, False
    return raw[:limit].decode("utf-8", "ignore"), True


def clean_attachments(value: object, *, allowed_shas: set[str] | None = None) -> list[dict]:
    """Attachment metadata (name, mime, size) plus an optional verified blob `sha256`
    when multi-device media sync is enabled and the account already holds a reference to
    that blob — at most MAX_ATTACHMENTS. A document Puck made may say what it calls itself
    (`title`, 0.43)."""
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    for a in value[:MAX_ATTACHMENTS]:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "")[:200]
        mime = str(a.get("mime") or "")[:100]
        try:
            size = max(0, int(a.get("size") or 0))
        except (TypeError, ValueError):
            size = 0
        sha = str(a.get("sha256") or "").strip().lower()
        if name or mime or size:
            item: dict[str, Any] = {"name": name, "mime": mime, "size": size}
            if isinstance(a.get("title"), str) and (title := " ".join(a["title"].split())[:100]):
                item["title"] = title
            if a.get("voice") is True:
                item["voice"] = True
                seconds = a.get("seconds")
                if isinstance(seconds, (int, float)) and 0 < seconds < 86_400:
                    item["seconds"] = round(float(seconds), 1)
            if a.get("voice") is True and a.get("gone") is True:
                item["gone"] = True
            elif allowed_shas is not None and _SHA256.match(sha) and sha in allowed_shas:
                item["sha256"] = sha
            out.append(item)
    return out


def clean_pictures(value: object) -> list[str]:
    """The addresses an app may load a picture, a video's first frame or a sound from by itself
    (0.41). Whole web addresses only; what is too long or too many is left out, and its picture
    waits for the person."""
    out: list[str] = []
    for url in value if isinstance(value, list) else []:
        if isinstance(url, str) and _WEB_ADDRESS.fullmatch(url) and url not in out:
            out.append(url)
    return out[:MAX_PICTURES]


def _pictures(r: sqlite3.Row) -> dict:
    try:
        found = json.loads(r["pictures"] or "[]")
    except ValueError:
        found = []
    return {"pictures": found} if found and isinstance(found, list) else {}


def clean_reply(value: object) -> str:
    """What a message answers (0.42), as JSON; "" for none or for something else."""
    if not isinstance(value, dict) or value.get("kind") not in REPLY_KINDS:
        return ""
    found = value.get("id")
    if not isinstance(found, str) or not _REPLY_ID.fullmatch(found):
        return ""
    out = {"kind": value["kind"], "id": found}
    if value.get("by") in ("puck", "user"):
        out["by"] = value["by"]
    for name in ("title", "text"):
        words = value.get(name)
        if isinstance(words, str) and words.strip():
            out[name] = words.strip()[:MAX_REPLY_TEXT]
    return json.dumps(out, ensure_ascii=False)


def clean_ask(value: object) -> str:
    """The question without its list, and up to five short answers (0.44), as JSON; "" for
    anything else. Nothing is cut: an answer has to mean here what it means to the runtime."""
    if not isinstance(value, dict):
        return ""
    text, options = value.get("text"), value.get("options")
    if not isinstance(text, str) or not text.strip() or cut_text(text)[1] or not isinstance(options, list):
        return ""
    if len(options) > 5 or not all(isinstance(o, str) and o.strip() and len(o) <= 120 for o in options):
        return ""
    return json.dumps({"text": text, "options": options}, ensure_ascii=False)


def _ts(value: object, default: int, ceiling: int | None = None) -> int:
    """A Unix time in seconds from what a device sent: milliseconds are divided down, anything
    unreadable, non-positive or more than a week past `ceiling` (the relay's clock; `default`
    when not given) becomes `default`."""
    try:
        t = int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if t > 10_000_000_000:  # milliseconds
        t //= 1000
    if t <= 0 or t > (ceiling if ceiling is not None else default) + 7 * 86400:
        return default
    return t


def _conversation_row(r: sqlite3.Row, names: dict[str, str]) -> dict:
    return {
        "cid": r["cid"],
        "kind": r["kind"],
        "title": r["title"],
        "device": r["device"],
        "device_name": names.get(r["device"], ""),
        "created_at": int(r["created_at"]),
        "updated_at": int(r["updated_at"]),
        "deleted": bool(r["deleted"]),
        "seq": int(r["seq"]),
        **({"title_auto": True} if r["title_auto"] else {}),
    }


def _message_row(r: sqlite3.Row, names: dict[str, str]) -> dict:
    try:
        attachments = json.loads(r["attachments"] or "[]")
    except ValueError:
        attachments = []
    return {
        "mid": r["mid"],
        "cid": r["cid"],
        "seq": int(r["seq"]),
        "device": r["device"],
        "device_name": names.get(r["device"], ""),
        "role": r["role"],
        "text": r["text"],
        "truncated": bool(r["truncated"]),
        "attachments": attachments if isinstance(attachments, list) else [],
        "created_at": int(r["created_at"]),
        "deleted": bool(r["deleted"]),
        **({"stays_here": True} if r["stays_here"] else {}),
        **_pictures(r),
        **({"reply_to": json.loads(r["reply_to"])} if r["reply_to"] else {}),
        **({"ask": json.loads(r["ask"])} if r["ask"] else {}),
    }


def _feedback_row(r: sqlite3.Row) -> dict:
    return {
        "mid": r["mid"],
        "cid": r["cid"],
        "vote": r["feedback"],
        "reason": r["feedback_reason"],
        "at": int(r["feedback_at"]),
        "seq": int(r["feedback_seq"]),
    }


def _feed_row(r: sqlite3.Row, names: dict[str, str]) -> dict:
    return {
        "id": r["fid"],
        "seq": int(r["seq"]),
        "device": r["device"],
        "device_name": names.get(r["device"], ""),
        "kind": r["kind"],
        "title": r["title"],
        "text": r["text"],
        "truncated": bool(r["truncated"]),
        "area": r["area"],
        "cid": r["cid"],
        "quiet": bool(r["quiet"]),
        "liked": bool(r["liked"]),
        "created_at": int(r["created_at"]),
        "deleted": bool(r["deleted"]),
        **_pictures(r),
    }


# -- presence -----------------------------------------------------------------------------------


class Presence:
    """Who is working on which conversation right now (0.20): the latest `working: true` per
    (account, cid), kept in memory for WORKING_TTL_S and dropped by a `working: false` from
    the same device. Never written to disk — a restart forgets it, and that is right."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self._live: dict[tuple[str, str], dict] = {}

    def set(
        self,
        account_id: str,
        cid: str,
        device: str,
        device_name: str,
        working: bool,
        state: str = "",
        detail: str = "",
    ) -> dict:
        """Record the change; returns the frame body the hub sends (without `type`).
        0.31: a `true` carries what the run is doing — the state and the step's own
        words, capped — beside the device's name."""
        at = int(self.clock())
        key = (account_id, cid)
        clean_state = state if state in ("working", "waiting") else "working"
        clean_detail = detail[:DETAIL_CAP]
        if working:
            self._live[key] = {
                "cid": cid,
                "from": device,
                "device_name": device_name,
                "state": clean_state,
                "detail": clean_detail,
                "at": at,
            }
        else:
            cur = self._live.get(key)
            # another device's `true` stands: the one that finished is not the one working
            if cur is not None and cur["from"] == device:
                del self._live[key]
        frame = {"cid": cid, "from": device, "device_name": device_name, "working": working, "at": at}
        if working:
            frame["state"] = clean_state
            frame["detail"] = clean_detail
        return frame

    def working(self, account_id: str) -> list[dict]:
        """The unexpired entries of one account, oldest first."""
        self._sweep()
        out = [dict(v) for (acc, _), v in self._live.items() if acc == account_id]
        out.sort(key=lambda v: v["at"])
        return out

    def forget(self, account_id: str) -> None:
        for key in [k for k in self._live if k[0] == account_id]:
            del self._live[key]

    def _sweep(self) -> None:
        cutoff = int(self.clock()) - WORKING_TTL_S
        for key in [k for k, v in self._live.items() if v["at"] < cutoff]:
            del self._live[key]


# -- the store ----------------------------------------------------------------------------------


class SyncStore:
    """The account's synced conversations over the relay's database. Every public method is
    one transaction; `push` is the only one with rules worth reading (above)."""

    def __init__(self, db: Database, presence: Presence | None = None):
        self.db = db
        self.presence = presence if presence is not None else Presence()

    # -- state --

    def _cursor(self, c: sqlite3.Connection, account_id: str) -> int:
        row = c.execute("SELECT seq FROM sync_cursors WHERE account_id=?", (account_id,)).fetchone()
        return int(row["seq"]) if row is not None else 0

    def _next_seq(self, c: sqlite3.Connection, account_id: str) -> int:
        c.execute("INSERT OR IGNORE INTO sync_cursors(account_id, seq) VALUES (?, 0)", (account_id,))
        c.execute("UPDATE sync_cursors SET seq=seq+1 WHERE account_id=?", (account_id,))
        return self._cursor(c, account_id)

    def _state(self, c: sqlite3.Connection, account_id: str) -> dict:
        row = c.execute("SELECT sync_enabled, sync_media_enabled FROM accounts WHERE id=?", (account_id,)).fetchone()
        convs = c.execute("SELECT COUNT(*) FROM sync_conversations WHERE account_id=? AND deleted=0", (account_id,)).fetchone()[0]
        msgs = c.execute("SELECT COUNT(*) FROM sync_messages WHERE account_id=? AND deleted=0", (account_id,)).fetchone()[0]
        return {
            "enabled": bool(row["sync_enabled"]) if row is not None else False,
            "media_enabled": bool(row["sync_media_enabled"]) if row is not None else False,
            "cursor": self._cursor(c, account_id),
            "counts": {"conversations": int(convs), "messages": int(msgs)},
            "limits": dict(LIMITS),
            "working": self.presence.working(account_id),
        }

    def state(self, account_id: str) -> dict:
        with self.db.tx() as c:
            return self._state(c, account_id)

    def set_enabled(self, account_id: str, enabled: bool) -> dict:
        """Off deletes everything stored (the person asked for exactly that); on starts
        with an empty store — the counter keeps counting, so no device's cursor goes stale."""
        with self.db.tx() as c:
            c.execute("UPDATE accounts SET sync_enabled=? WHERE id=?", (1 if enabled else 0, account_id))
            if not enabled:
                self._wipe(c, account_id)
            return self._state(c, account_id)

    def set_media_enabled(self, account_id: str, enabled: bool) -> dict:
        """Toggle multi-device media/screenshot sync without disturbing synced text."""
        with self.db.tx() as c:
            c.execute("UPDATE accounts SET sync_media_enabled=? WHERE id=?", (1 if enabled else 0, account_id))
            return self._state(c, account_id)

    def _wipe(self, c: sqlite3.Connection, account_id: str) -> None:
        c.execute("DELETE FROM sync_messages WHERE account_id=?", (account_id,))
        c.execute("DELETE FROM sync_conversations WHERE account_id=?", (account_id,))
        c.execute("DELETE FROM sync_feed WHERE account_id=?", (account_id,))
        c.execute("DELETE FROM blob_refs WHERE account_id=? AND owner LIKE 'sync:%'", (account_id,))
        self.presence.forget(account_id)

    def wipe(self, account_id: str) -> dict:
        """`DELETE /v1/sync/changes`: the store emptied, the switch left where it is."""
        with self.db.tx() as c:
            self._wipe(c, account_id)
            return self._state(c, account_id)

    # -- reads --

    def _device_names(self, c: sqlite3.Connection, account_id: str) -> dict[str, str]:
        rows = c.execute("SELECT id, name FROM devices WHERE account_id=?", (account_id,)).fetchall()
        return {str(r["id"]): str(r["name"]) for r in rows}

    def changes(self, account_id: str, since: int = 0, limit: int = DEFAULT_PAGE, scope: str = "all", tail: int = 0) -> dict:
        """Everything with a seq after `since`, in seq order, at most `limit` rows; `more`
        says there is another page, and `cursor` is where to continue (the account's counter
        when this was the last page).

        `scope="main"` (0.20) narrows it to the account's main conversation — its row, its
        messages, its tombstone; with no main yet the page is empty and `cursor` the
        account's counter. `tail=K` (with `since=0` only) is the first pull of a fresh
        device: the newest K messages of the scope in seq order plus the rows of the
        conversations they belong to (and the main conversation's row whatever its messages,
        0.25), `cursor` at the account's counter, `more` false and `skipped` saying how many
        older messages stayed on the relay."""
        since = max(0, int(since))
        limit = max(1, min(int(limit), MAX_PAGE))
        if scope not in SCOPES:
            raise CloudError(400, "bad_scope", "scope is all or main")
        tail = max(0, min(int(tail or 0), MAX_TAIL)) if since == 0 else 0
        # the scope as a SQL fragment over sync_conversations (sc) and sync_messages (sm)
        conv_scope = " AND kind='main'" if scope == "main" else ""
        msg_scope = " AND cid IN (SELECT cid FROM sync_conversations WHERE account_id=? AND kind='main')" if scope == "main" else ""
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            names = self._device_names(c, account_id)
            skipped: int | None = None
            if tail:
                msgs = c.execute(
                    f"SELECT * FROM sync_messages WHERE account_id=?{msg_scope} ORDER BY seq DESC LIMIT ?",
                    (account_id, *((account_id,) if msg_scope else ()), tail),
                ).fetchall()
                msgs.reverse()
                total = c.execute(
                    f"SELECT COUNT(*) FROM sync_messages WHERE account_id=?{msg_scope}",
                    (account_id, *((account_id,) if msg_scope else ())),
                ).fetchone()[0]
                skipped = max(0, int(total) - len(msgs))
                rows: list[tuple[int, str, sqlite3.Row]] = [(int(r["seq"]), "m", r) for r in msgs]
                rows += [(int(r["feedback_seq"]), "f", r) for r in msgs if r["feedback_seq"]]
                more = False
                cursor = self._cursor(c, account_id)
            else:
                convs = c.execute(
                    f"SELECT * FROM sync_conversations WHERE account_id=? AND seq>?{conv_scope} ORDER BY seq LIMIT ?",
                    (account_id, since, limit + 1),
                ).fetchall()
                msgs = c.execute(
                    f"SELECT * FROM sync_messages WHERE account_id=? AND seq>?{msg_scope} ORDER BY seq LIMIT ?",
                    (account_id, since, *((account_id,) if msg_scope else ()), limit + 1),
                ).fetchall()
                votes = c.execute(
                    "SELECT mid, cid, feedback, feedback_reason, feedback_at, feedback_seq FROM sync_messages "
                    f"WHERE account_id=? AND feedback_seq>? AND deleted=0{msg_scope} ORDER BY feedback_seq LIMIT ?",
                    (account_id, since, *((account_id,) if msg_scope else ()), limit + 1),
                ).fetchall()
                gone = c.execute(
                    f"SELECT mid, cid, recording_seq FROM sync_messages WHERE account_id=? AND recording_seq>? AND deleted=0{msg_scope} "
                    "ORDER BY recording_seq LIMIT ?",
                    (account_id, since, *((account_id,) if msg_scope else ()), limit + 1),
                ).fetchall()
                rows = [(int(r["seq"]), "c", r) for r in convs] + [(int(r["seq"]), "m", r) for r in msgs]
                rows += [(int(r["feedback_seq"]), "f", r) for r in votes]
                rows += [(int(r["recording_seq"]), "r", r) for r in gone]
                rows.sort(key=lambda x: x[0])
                more = len(rows) > limit
                rows = rows[:limit]
                cursor = rows[-1][0] if more and rows else self._cursor(c, account_id)
            conversations = [r for _, k, r in rows if k == "c"]
            # A rename gives a conversation a seq above its messages, so a device starting
            # from zero would meet the messages first. Every message's conversation rides
            # along with the page; clients apply the conversations before the messages.
            have = {str(r["cid"]) for r in conversations}
            parents = [str(r["cid"]) for _, k, r in rows if k == "m" and str(r["cid"]) not in have]
            if parents:
                wanted = sorted(set(parents))
                marks = ",".join("?" for _ in wanted)
                extra = c.execute(
                    f"SELECT * FROM sync_conversations WHERE account_id=? AND cid IN ({marks}) ORDER BY seq",
                    (account_id, *wanted),
                ).fetchall()
                conversations.extend(extra)
                have.update(str(r["cid"]) for r in extra)
            if tail:
                # 0.25: the account's main conversation rides with every tail page, even when
                # none of the newest messages are its own (or it has none yet), so a fresh
                # device adopts its id at once instead of minting a second main and learning
                # the first one's id from a `main_exists` refusal
                main = c.execute(
                    "SELECT * FROM sync_conversations WHERE account_id=? AND kind='main' AND deleted=0 ORDER BY seq LIMIT 1", (account_id,)
                ).fetchone()
                if main is not None and str(main["cid"]) not in have:
                    conversations.append(main)
        out = {
            "cursor": cursor,
            "more": more,
            "conversations": [_conversation_row(r, names) for r in conversations],
            "messages": [_message_row(r, names) for _, k, r in rows if k == "m"],
            "feedback": [_feedback_row(r) for _, k, r in rows if k == "f"],
            "recordings": [{"mid": r["mid"], "cid": r["cid"], "seq": int(r["recording_seq"])} for _, k, r in rows if k == "r"],
        }
        if skipped is not None:
            out["skipped"] = skipped
        return out

    def set_working(
        self,
        account_id: str,
        cid: str,
        device: str,
        working: bool,
        state: str = "",
        detail: str = "",
    ) -> dict:
        """`POST /v1/sync/working`: presence for one conversation. Returns the frame body the
        hub sends to the account's other sockets. 404 for a cid the relay does not hold.
        0.31: `state` and `detail` ride along on a `true` — what the run is doing now."""
        cid_ok = valid_id(cid)
        if cid_ok is None:
            raise CloudError(400, "bad_cid", "That is not a conversation id")
        device = str(device or "")[:80]
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            row = c.execute("SELECT deleted FROM sync_conversations WHERE account_id=? AND cid=?", (account_id, cid_ok)).fetchone()
            if row is None or row["deleted"]:
                raise CloudError(404, "no_conversation", "No synced conversation with that id")
            name = self._device_names(c, account_id).get(device, "")
        return self.presence.set(account_id, cid_ok, device, name, bool(working), state=state, detail=detail)

    @staticmethod
    def _live_conversations(c: sqlite3.Connection, account_id: str) -> int:
        return int(
            c.execute("SELECT COUNT(*) FROM sync_conversations WHERE account_id=? AND kind='side' AND deleted=0", (account_id,)).fetchone()[
                0
            ]
        )

    def _enabled(self, c: sqlite3.Connection, account_id: str) -> bool:
        row = c.execute("SELECT sync_enabled FROM accounts WHERE id=?", (account_id,)).fetchone()
        return bool(row["sync_enabled"]) if row is not None else False

    def _media_enabled(self, c: sqlite3.Connection, account_id: str) -> bool:
        row = c.execute("SELECT sync_media_enabled FROM accounts WHERE id=?", (account_id,)).fetchone()
        return bool(row["sync_media_enabled"]) if row is not None else False

    @staticmethod
    def _allowed_shas(c: sqlite3.Connection, account_id: str, messages: list) -> set[str]:
        candidates: set[str] = set()
        for msg in messages:
            if not isinstance(msg, dict) or msg.get("deleted"):
                continue
            atts = msg.get("attachments")
            if not isinstance(atts, list):
                continue
            for a in atts[:MAX_ATTACHMENTS]:
                if not isinstance(a, dict):
                    continue
                sha = str(a.get("sha256") or "").strip().lower()
                if _SHA256.match(sha):
                    candidates.add(sha)
        if not candidates:
            return set()
        allowed: set[str] = set()
        items = sorted(candidates)
        for i in range(0, len(items), 500):
            page = items[i : i + 500]
            marks = ",".join("?" for _ in page)
            rows = c.execute(
                f"SELECT DISTINCT sha256 FROM blob_refs WHERE account_id=? AND sha256 IN ({marks})",
                (account_id, *page),
            ).fetchall()
            allowed.update(str(r["sha256"]) for r in rows)
        return allowed

    # -- writes --

    def is_server(self, account_id: str, device: str, key_device: str) -> bool:
        """Whether `device` is the account's own runtime, the one that takes the chats (0.41):
        the key belongs to that installation, and it is a computer that offers `chat.send`."""
        if not device or key_device != device:
            return False
        with self.db.tx() as c:
            row = c.execute("SELECT kind, actions FROM devices WHERE account_id=? AND id=?", (account_id, device)).fetchone()
        try:
            return row is not None and row["kind"] == "computer" and "chat.send" in json.loads(row["actions"] or "[]")
        except (TypeError, ValueError):
            return False

    def push(self, account_id: str, device: str, conversations: list, messages: list, *, server: bool = False) -> dict:
        """`POST /v1/sync/changes`. Idempotent: a known mid is left alone unless the new one
        is a tombstone; a known cid takes the newer title / updated_at / deleted. Returns
        the new cursor, how many changes took a seq, and what was refused and why. `pictures`
        counts only from the account's `server`, which checks every address itself, and so does `ask`."""
        if not isinstance(conversations, list) or not isinstance(messages, list):
            raise CloudError(400, "bad_request", "conversations and messages are lists")
        if len(messages) > MAX_POST_MESSAGES:
            raise CloudError(413, "too_many_messages", f"At most {MAX_POST_MESSAGES} messages per request")
        if len(conversations) > MAX_POST_MESSAGES:
            raise CloudError(413, "too_many_conversations", f"At most {MAX_POST_MESSAGES} conversations per request")
        device = str(device or "")[:80]
        t = now()
        accepted = 0
        rejected: list[dict] = []
        # cids refused as a second main in this request → their messages are refused the same way
        redirected: dict[str, str] = {}
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            self._sweep(c, t)
            for conv in conversations:
                if not isinstance(conv, dict):
                    continue
                cid = valid_id(conv.get("cid"))
                if cid is None:
                    rejected.append({"cid": str(conv.get("cid") or "")[:80], "reason": "bad_cid"})
                    continue
                kind = str(conv.get("kind") or "side")
                if kind not in KINDS:
                    rejected.append({"cid": cid, "reason": "bad_kind"})
                    continue
                title = str(conv.get("title") or "")[:200]
                auto = 1 if conv.get("title_auto") and title else 0
                created_at = _ts(conv.get("created_at"), t)
                # 0.25: the week's grace is measured against the relay's clock, not the
                # conversation's birth; before, a chat older than a week could never be
                # renamed, since its `updated_at` fell back to `created_at` and lost
                updated_at = max(created_at, _ts(conv.get("updated_at"), created_at, ceiling=t))
                deleted = bool(conv.get("deleted"))
                row = c.execute("SELECT * FROM sync_conversations WHERE account_id=? AND cid=?", (account_id, cid)).fetchone()
                if row is None:
                    conv_limit = LIMITS.get("conversations")
                    if (
                        kind == "side"
                        and not deleted
                        and conv_limit is not None
                        and conv_limit > 0
                        and self._live_conversations(c, account_id) >= conv_limit
                    ):
                        # Only enforced when an explicit positive cap is configured.
                        rejected.append({"cid": cid, "reason": "conversation_limit"})
                        continue  # its messages are refused below as `unknown_cid`
                    if kind == "main" and not deleted:
                        main = c.execute(
                            "SELECT cid FROM sync_conversations WHERE account_id=? AND kind='main' AND deleted=0 ORDER BY seq LIMIT 1",
                            (account_id,),
                        ).fetchone()
                        if main is not None:
                            redirected[cid] = str(main["cid"])
                            rejected.append({"cid": cid, "reason": "main_exists", "cid_main": str(main["cid"])})
                            continue
                    seq = self._next_seq(c, account_id)
                    c.execute(
                        "INSERT INTO sync_conversations(account_id, cid, kind, title, device, created_at, updated_at, deleted, deleted_at, seq, title_auto) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            account_id,
                            cid,
                            kind,
                            "" if deleted else title,
                            device,
                            created_at,
                            updated_at,
                            1 if deleted else 0,
                            t if deleted else None,
                            seq,
                            0 if deleted else auto,
                        ),
                    )
                    accepted += 1
                    continue
                if row["deleted"]:
                    continue  # a tombstone stays one; the device learns so on its next pull
                if deleted:
                    self._tombstone(c, account_id, cid, t)
                    accepted += 1
                    continue
                newer = updated_at >= int(row["updated_at"])
                if not title or title == row["title"]:
                    title, auto = row["title"], row["title_auto"]  # a header without a name takes none away
                elif auto:
                    # 0.40: made by the runtime, for a chat nobody had named when it looked
                    newer = True
                    if row["title"] and row["title"] != str(conv.get("instead_of") or ""):
                        title, auto = row["title"], row["title_auto"]
                elif row["title_auto"]:
                    newer = True  # a person's name, however long it was on its way
                updated_at = max(updated_at, int(row["updated_at"])) if newer else updated_at
                if newer and (title != row["title"] or updated_at != int(row["updated_at"])):
                    seq = self._next_seq(c, account_id)
                    c.execute(
                        "UPDATE sync_conversations SET title=?, title_auto=?, updated_at=?, seq=? WHERE account_id=? AND cid=?",
                        (title, auto, updated_at, seq, account_id, cid),
                    )
                    accepted += 1
            touched_cids: set[str] = set()
            allowed_shas = self._allowed_shas(c, account_id, messages) if self._media_enabled(c, account_id) else None
            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                mid = valid_id(msg.get("mid"))
                if mid is None:
                    rejected.append({"mid": str(msg.get("mid") or "")[:80], "reason": "bad_mid"})
                    continue
                cid = valid_id(msg.get("cid"))
                if cid is None:
                    rejected.append({"mid": mid, "reason": "bad_cid"})
                    continue
                if cid in redirected:
                    rejected.append({"mid": mid, "reason": "main_exists", "cid_main": redirected[cid]})
                    continue
                deleted = bool(msg.get("deleted"))
                row = c.execute("SELECT deleted FROM sync_messages WHERE account_id=? AND mid=?", (account_id, mid)).fetchone()
                if row is not None:
                    if deleted and not row["deleted"]:
                        seq = self._next_seq(c, account_id)
                        c.execute(
                            "UPDATE sync_messages SET deleted=1, deleted_at=?, text='', truncated=0, attachments='[]', pictures='[]', reply_to='', ask='', "
                            "feedback='', feedback_reason='', feedback_at=0, feedback_seq=0, recording_seq=0, seq=? WHERE account_id=? AND mid=?",
                            (t, seq, account_id, mid),
                        )
                        accepted += 1
                    continue
                conv = c.execute("SELECT deleted FROM sync_conversations WHERE account_id=? AND cid=?", (account_id, cid)).fetchone()
                if conv is None:
                    rejected.append({"mid": mid, "reason": "unknown_cid"})
                    continue
                if conv["deleted"]:
                    rejected.append({"mid": mid, "reason": "conversation_deleted"})
                    continue
                role = str(msg.get("role") or "")
                if role not in ROLES:
                    rejected.append({"mid": mid, "reason": "bad_role"})
                    continue
                text, truncated = cut_text(msg.get("text"))
                clean = [] if deleted else clean_attachments(msg.get("attachments"), allowed_shas=allowed_shas)
                seq = self._next_seq(c, account_id)
                created_at = _ts(msg.get("created_at"), t)
                ask = clean_ask(msg.get("ask")) if server and role == "assistant" and not deleted else ""
                if ask and self._went_on(c, account_id, cid, created_at):
                    ask = ""
                if ask or (role == "user" and not deleted):
                    c.execute(
                        "UPDATE sync_messages SET ask='' WHERE account_id=? AND cid=? AND ask!='' AND created_at<?",
                        (account_id, cid, created_at),
                    )
                c.execute(
                    "INSERT INTO sync_messages(account_id, mid, cid, seq, device, role, text, truncated, attachments, created_at, deleted, deleted_at, stays_here, pictures, reply_to, ask) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        account_id,
                        mid,
                        cid,
                        seq,
                        device,
                        role,
                        "" if deleted else text,
                        0 if deleted else (1 if truncated else 0),
                        "[]" if deleted else json.dumps(clean, ensure_ascii=False),
                        created_at,
                        1 if deleted else 0,
                        t if deleted else None,
                        1 if msg.get("stays_here") and not deleted else 0,
                        json.dumps(clean_pictures(msg.get("pictures")) if server and role == "assistant" and not deleted else []),
                        clean_reply(msg.get("reply_to")) if role == "user" and not deleted else "",
                        ask,
                    ),
                )
                for att in clean:
                    sha = att.get("sha256")
                    if sha:
                        c.execute(
                            "INSERT OR IGNORE INTO blob_refs(sha256, account_id, owner) VALUES (?,?,?)",
                            (sha, account_id, f"sync:{cid}"),
                        )
                        c.execute("UPDATE blobs SET last_used_at=? WHERE sha256=?", (t, sha))
                touched_cids.add(cid)
                accepted += 1
            if touched_cids:
                self._retain(c, account_id, touched_cids)
            cursor = self._cursor(c, account_id)
        return {"cursor": cursor, "accepted": accepted, "rejected": rejected}

    @staticmethod
    def _went_on(c: sqlite3.Connection, account_id: str, cid: str, since: int) -> bool:
        """Whether the person wrote, or was asked something else, after that time."""
        return (
            c.execute(
                "SELECT 1 FROM sync_messages WHERE account_id=? AND cid=? AND deleted=0 AND created_at>? AND (role='user' OR ask!='')",
                (account_id, cid, since),
            ).fetchone()
            is not None
        )

    def _tombstone(self, c: sqlite3.Connection, account_id: str, cid: str, t: int) -> int:
        """The conversation marked deleted (title gone) with a new seq; its texts removed at once."""
        seq = self._next_seq(c, account_id)
        c.execute(
            "UPDATE sync_conversations SET deleted=1, deleted_at=?, title='', updated_at=?, seq=? WHERE account_id=? AND cid=?",
            (t, t, seq, account_id, cid),
        )
        c.execute("DELETE FROM sync_messages WHERE account_id=? AND cid=?", (account_id, cid))
        c.execute("DELETE FROM blob_refs WHERE account_id=? AND owner=?", (account_id, f"sync:{cid}"))
        # what the chat's background runs left in the Feed repeats its texts
        c.execute(
            "UPDATE sync_feed SET deleted=1, deleted_at=?, title='', text='', area='', cid='', pictures='[]', seq=? WHERE account_id=? AND cid=? AND deleted=0",
            (t, seq, account_id, cid),
        )
        return seq

    def delete_conversation(self, account_id: str, cid: str) -> dict:
        """`DELETE /v1/sync/conversations/{cid}`: the tombstone every other device will see."""
        cid_ok = valid_id(cid)
        if cid_ok is None:
            raise CloudError(400, "bad_cid", "That is not a conversation id")
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            row = c.execute("SELECT deleted FROM sync_conversations WHERE account_id=? AND cid=?", (account_id, cid_ok)).fetchone()
            if row is None:
                raise CloudError(404, "no_conversation", "No synced conversation with that id")
            if not row["deleted"]:
                self._tombstone(c, account_id, cid_ok, now())
            return {"cursor": self._cursor(c, account_id), "deleted": True}

    def _retain(self, c: sqlite3.Connection, account_id: str, keep: set[str]) -> None:
        """Over the message limit (when a positive cap is configured): the oldest conversations'
        messages go first (the ones not written in this request); when one conversation holds it
        all, its oldest messages go."""
        limit = LIMITS.get("messages")
        if limit is None or limit <= 0:
            return
        count = int(c.execute("SELECT COUNT(*) FROM sync_messages WHERE account_id=? AND deleted=0", (account_id,)).fetchone()[0])
        if count <= limit:
            return
        rows = c.execute(
            """SELECT sc.cid, COUNT(sm.mid) AS n FROM sync_conversations sc
               JOIN sync_messages sm ON sm.account_id=sc.account_id AND sm.cid=sc.cid AND sm.deleted=0
               WHERE sc.account_id=? GROUP BY sc.cid ORDER BY sc.updated_at, sc.seq""",
            (account_id,),
        ).fetchall()
        for r in rows:
            if count <= limit:
                return
            if str(r["cid"]) in keep:
                continue
            c.execute("DELETE FROM sync_messages WHERE account_id=? AND cid=? AND deleted=0", (account_id, r["cid"]))
            count -= int(r["n"])
        if count > limit:
            # only the conversations written just now are left: trim their oldest messages
            c.execute(
                """DELETE FROM sync_messages WHERE account_id=? AND deleted=0 AND rowid IN (
                     SELECT rowid FROM sync_messages WHERE account_id=? AND deleted=0 ORDER BY created_at, seq LIMIT ?)""",
                (account_id, account_id, count - limit),
            )

    @staticmethod
    def _sweep(c: sqlite3.Connection, t: int) -> None:
        """Tombstones older than TOMBSTONE_DAYS go — every device that was going to see them has."""
        cutoff = t - TOMBSTONE_DAYS * 86400
        c.execute("DELETE FROM sync_messages WHERE deleted=1 AND deleted_at IS NOT NULL AND deleted_at<?", (cutoff,))
        c.execute("DELETE FROM sync_conversations WHERE deleted=1 AND deleted_at IS NOT NULL AND deleted_at<?", (cutoff,))
        c.execute("DELETE FROM sync_feed WHERE deleted=1 AND deleted_at IS NOT NULL AND deleted_at<?", (cutoff,))

    # -- feedback --

    def push_feedback(self, account_id: str, items: object) -> dict:
        """`POST /v1/sync/feedback`: the person's thumbs on replies, `{mid, vote, reason?, at?}`
        each. The later vote stands, whichever device it comes from: one that waited for a
        network does not undo what was said since. An unchanged vote takes no seq."""
        if not isinstance(items, list):
            raise CloudError(400, "bad_request", "feedback is a list")
        if len(items) > MAX_POST_VOTES:
            raise CloudError(413, "too_many_votes", f"At most {MAX_POST_VOTES} votes per request")
        t = now()
        accepted = 0
        rejected: list[dict] = []
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            for item in items:
                if not isinstance(item, dict):
                    continue
                mid = valid_id(item.get("mid"))
                if mid is None:
                    rejected.append({"mid": str(item.get("mid") or "")[:80], "reason": "bad_mid"})
                    continue
                vote, reason = item.get("vote"), item.get("reason") or ""
                if vote not in VOTES or reason not in VOTE_REASONS:
                    rejected.append({"mid": mid, "reason": "bad_vote"})
                    continue
                row = c.execute("SELECT * FROM sync_messages WHERE account_id=? AND mid=? AND deleted=0", (account_id, mid)).fetchone()
                if row is None:
                    rejected.append({"mid": mid, "reason": "unknown_mid"})
                    continue
                if row["role"] != "assistant":
                    rejected.append({"mid": mid, "reason": "not_a_reply"})
                    continue
                at = min(_ts(item.get("at"), t), t)
                if vote != "down":
                    reason = ""
                if at < int(row["feedback_at"]) or (vote, reason) == (row["feedback"], row["feedback_reason"]):
                    continue
                c.execute(
                    "UPDATE sync_messages SET feedback=?, feedback_reason=?, feedback_at=?, feedback_seq=? WHERE account_id=? AND mid=?",
                    (vote, reason, at, self._next_seq(c, account_id), account_id, mid),
                )
                accepted += 1
            return {"cursor": self._cursor(c, account_id), "accepted": accepted, "rejected": rejected}

    # -- recordings --

    def recordings_gone(self, account_id: str, items: object) -> tuple[dict, list[str]]:
        """`POST /v1/sync/recordings`: the recordings of voice messages that are deleted, as
        `{mid?, sha256?}` each. The message keeps its words and says `gone`; the account's
        references to the file go, unless another message still has it. Idempotent, and a
        message that is not here is no error: its file may be. Answers with the hashes nobody
        names any more, whose files the caller removes."""
        if not isinstance(items, list):
            raise CloudError(400, "bad_request", "recordings is a list")
        if len(items) > MAX_POST_RECORDINGS:
            raise CloudError(413, "too_many_recordings", f"At most {MAX_POST_RECORDINGS} recordings per request")
        accepted = 0
        shas: set[str] = set()
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            for item in items:
                if not isinstance(item, dict):
                    continue
                sha = str(item.get("sha256") or "").strip().lower()
                if _SHA256.match(sha):
                    shas.add(sha)
                mid = valid_id(item.get("mid"))
                row = (
                    c.execute(
                        "SELECT attachments FROM sync_messages WHERE account_id=? AND mid=? AND deleted=0", (account_id, mid)
                    ).fetchone()
                    if mid
                    else None
                )
                if row is None:
                    continue
                attachments = json.loads(row["attachments"] or "[]")
                changed = False
                for a in attachments:
                    if a.get("voice") and not a.get("gone"):
                        shas.add(str(a.pop("sha256", "")))
                        a["gone"] = changed = True
                if changed:
                    c.execute(
                        "UPDATE sync_messages SET attachments=?, recording_seq=? WHERE account_id=? AND mid=?",
                        (json.dumps(attachments, ensure_ascii=False), self._next_seq(c, account_id), account_id, mid),
                    )
                    accepted += 1
            orphans = self.db.drop_file_refs(c, account_id, sorted(shas - {""}))
            return {"cursor": self._cursor(c, account_id), "accepted": accepted}, orphans

    # -- the Feed --

    def feed(self, account_id: str, since: int = 0, limit: int = DEFAULT_PAGE) -> dict:
        """`GET /v1/sync/feed`: the entries written or deleted after `since`, in seq order.
        `cursor` is where to continue, the account's counter on the last page."""
        since = max(0, int(since))
        limit = max(1, min(int(limit), MAX_PAGE))
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            rows = c.execute(
                "SELECT * FROM sync_feed WHERE account_id=? AND seq>? ORDER BY seq LIMIT ?",
                (account_id, since, limit + 1),
            ).fetchall()
            more = len(rows) > limit
            rows = rows[:limit]
            names = self._device_names(c, account_id)
            cursor = int(rows[-1]["seq"]) if more else self._cursor(c, account_id)
            return {"cursor": cursor, "more": more, "entries": [_feed_row(r, names) for r in rows]}

    def push_feed(self, account_id: str, device: str, entries: object, *, server: bool = False) -> dict:
        """`POST /v1/sync/feed`. Idempotent: an unchanged entry takes no seq and a deleted
        one never comes back. Only the device that wrote an entry may change it; any device
        of the account may delete it, or like it with `{id, liked}` and no `kind`. `pictures`
        counts only from the account's `server`."""
        device = str(device or "")[:80]
        if not device:
            raise CloudError(400, "bad_request", "Say which device the entries are from")
        if not isinstance(entries, list):
            raise CloudError(400, "bad_request", "entries is a list")
        if len(entries) > MAX_POST_FEED:
            raise CloudError(413, "too_many_entries", f"At most {MAX_POST_FEED} entries per request")
        t = now()
        accepted = 0
        rejected: list[dict] = []
        with self.db.tx() as c:
            if not self._enabled(c, account_id):
                raise CloudError(409, "sync_off", "Conversation sync is off for this account")
            self._sweep(c, t)
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                fid = valid_id(entry.get("id"))
                if fid is None:
                    rejected.append({"id": str(entry.get("id") or "")[:80], "reason": "bad_id"})
                    continue
                row = c.execute("SELECT * FROM sync_feed WHERE account_id=? AND fid=?", (account_id, fid)).fetchone()
                if row is not None and row["deleted"]:
                    continue
                if entry.get("deleted"):
                    # an id nobody pushed has nothing to delete on the other devices
                    if row is not None:
                        c.execute(
                            "UPDATE sync_feed SET deleted=1, deleted_at=?, title='', text='', area='', cid='', pictures='[]', seq=? WHERE account_id=? AND fid=?",
                            (t, self._next_seq(c, account_id), account_id, fid),
                        )
                        accepted += 1
                    continue
                if "liked" in entry and "kind" not in entry:
                    liked = 1 if entry["liked"] else 0
                    if row is not None and row["liked"] != liked:
                        c.execute(
                            "UPDATE sync_feed SET liked=?, seq=? WHERE account_id=? AND fid=?",
                            (liked, self._next_seq(c, account_id), account_id, fid),
                        )
                        accepted += 1
                    continue
                if row is not None and row["device"] != device:
                    rejected.append({"id": fid, "reason": "not_owner"})
                    continue
                kind = str(entry.get("kind") or "")
                if kind not in FEED_KINDS:
                    rejected.append({"id": fid, "reason": "bad_kind"})
                    continue
                text, cut = cut_text(entry.get("text"))
                values = (
                    kind,
                    str(entry.get("title") or "")[:200],
                    text,
                    1 if cut or entry.get("truncated") else 0,
                    str(entry.get("area") or "")[:80],
                    valid_id(entry.get("cid")) or "",
                    1 if entry.get("quiet") else 0,
                    json.dumps(clean_pictures(entry.get("pictures")) if server else []),
                )
                if row is not None:
                    if values == tuple(row[k] for k in ("kind", "title", "text", "truncated", "area", "cid", "quiet", "pictures")):
                        continue
                    c.execute(
                        "UPDATE sync_feed SET kind=?, title=?, text=?, truncated=?, area=?, cid=?, quiet=?, pictures=?, seq=? WHERE account_id=? AND fid=?",
                        (*values, self._next_seq(c, account_id), account_id, fid),
                    )
                else:
                    c.execute(
                        "INSERT INTO sync_feed(kind, title, text, truncated, area, cid, quiet, pictures, seq, account_id, fid, device, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (*values, self._next_seq(c, account_id), account_id, fid, device, _ts(entry.get("created_at"), t)),
                    )
                accepted += 1
            c.execute(
                "DELETE FROM sync_feed WHERE account_id=? AND deleted=0 AND fid NOT IN "
                "(SELECT fid FROM sync_feed WHERE account_id=? AND deleted=0 ORDER BY created_at DESC, seq DESC LIMIT ?)",
                (account_id, account_id, FEED_KEEP),
            )
            return {"cursor": self._cursor(c, account_id), "accepted": accepted, "rejected": rejected}

    # -- the operator --

    def admin_totals(self, db: Database | None = None, *, ttl_s: float = 60.0) -> dict[str, Any]:
        """Aggregates only — how many accounts have it on, how much is stored — never a text.
        Runs on the read-only pool with a short TTL cache on disk DBs so it never holds the write lock."""
        rdb = db if db is not None else self.db.reader()
        use_cache = ttl_s > 0 and rdb.path != ":memory:"
        now_m = time.monotonic()
        cached = getattr(self, "_totals_cache", None)
        if use_cache and cached is not None and (now_m - cached[0]) < ttl_s:
            return dict(cached[1])
        with rdb._lock:
            acc = rdb._conn.execute(
                "SELECT SUM(CASE WHEN sync_enabled=1 THEN 1 ELSE 0 END) AS on_, SUM(CASE WHEN sync_enabled=0 THEN 1 ELSE 0 END) AS off FROM accounts"
            ).fetchone()
            convs = rdb._conn.execute("SELECT COUNT(*) FROM sync_conversations WHERE deleted=0").fetchone()[0]
            msgs = rdb._conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(text AS BLOB))),0) FROM sync_messages WHERE deleted=0"
            ).fetchone()
            accounts_with = rdb._conn.execute("SELECT COUNT(DISTINCT account_id) FROM sync_messages WHERE deleted=0").fetchone()[0]
        out = {
            "accounts_enabled": int(acc["on_"] or 0),
            "accounts_disabled": int(acc["off"] or 0),
            "accounts_with_data": int(accounts_with),
            "conversations": int(convs),
            "messages": int(msgs[0]),
            "bytes": int(msgs[1]),
            "limits": dict(LIMITS),
        }
        if use_cache:
            self._totals_cache = (now_m, out)
        return dict(out)

"""New mail and changed events, noticed as they happen.

Three jobs for the triggers of :mod:`nanomuse.triggers`:

- the mailboxes: a standing connection to each (:class:`InboxBell`) while a trigger wants mail,
  and a look at the inbox when one rings, or every few minutes where a server cannot ring;
- the calendars: every account is asked twice a minute whether anything changed, and what did is
  worked out from the events (:mod:`nanomuse.calendar.changes`);
- the ``watch`` triggers: what comes in is gathered for a few seconds and handed over in one
  run, held back during the quiet hours, and kept on disk until then.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nanomuse.calendar.changes import Seen, compare, snapshot
from nanomuse.logger import logger
from nanomuse.private import keep_private
from nanomuse.tools.email_tool import scrub_email_secrets
from nanomuse.triggers import Trigger, matches
from nanomuse.triggers.idle import InboxBell
from nanomuse.triggers.mail import NewMail

if TYPE_CHECKING:
    from nanomuse.config import MailboxSettings
    from nanomuse.server.service import MuseService

TICK_S = 5.0
LONGEST_WAIT_S = 180.0  # when things keep coming, the first ones go out after this
AT_ONCE = 8  # in one run
CHARS = 5400  # of one run's context (fire_trigger takes 6000)
KEEP = 200
OWN_S = 180.0  # so long a change made by the agent itself is not news
WAITING = "watch_waiting"


class Arrivals:
    def __init__(self, service: MuseService):
        self.service = service
        self.task: asyncio.Task[None] | None = None
        self.bells: dict[str, InboxBell] = {}
        self._wake = asyncio.Event()
        self._stamps: dict[str, str] = {}
        self._asked_at = 0.0
        self._compared: dict[str, float] = {}
        self._seen: dict[str, Seen] | None = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.task = asyncio.create_task(self._run(), name="arrivals")

    def stop(self) -> asyncio.Task[None] | None:
        for bell in self.bells.values():
            bell.stop()
        self.bells.clear()
        task, self.task = self.task, None
        if task is not None:
            task.cancel()
        return task

    async def _run(self) -> None:
        while True:
            for job in (self._mail, self._calendar):
                try:
                    await job()
                except Exception as exc:  # noqa: BLE001 — the next tick tries again
                    logger.warning("arrivals: {}: {}", type(exc).__name__, exc)
            self.hand_over()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=TICK_S)
            except TimeoutError:
                pass
            self._wake.clear()

    # ------------------------------------------------------------------ mail
    def _tune_bells(self, boxes: list[MailboxSettings]) -> None:
        """One bell per mailbox that is connected and wanted, with its present password."""
        resolve = self.service.app.vault.resolve
        wanted: dict[str, tuple[MailboxSettings, str, str]] = {}
        for box in boxes:
            user = resolve(box.address, strict=False)
            password = resolve(box.password, strict=False)
            if not user or not password or "{{" in user + password:
                continue
            key = "\n".join((box.imap_host, str(box.imap_port), user, password))
            wanted[hashlib.sha256(key.encode()).hexdigest()] = (box, user, password)
        for key in [k for k in self.bells if k not in wanted]:
            self.bells.pop(key).stop()
        for key, (box, user, password) in wanted.items():
            if key not in self.bells:
                mark = self.service._mail_mark(box)
                ring = self._ringer(asyncio.get_running_loop(), mark)
                self.bells[key] = InboxBell(box.imap_host, box.imap_port, user, password, ring)
                self.bells[key].start()

    def _ringer(self, loop: asyncio.AbstractEventLoop, mark: str) -> Callable[[], None]:
        def rang() -> None:
            self.service._mail_polled.pop(mark, None)
            self._wake.set()

        def ring() -> None:  # on the bell's thread
            try:
                loop.call_soon_threadsafe(rang)
            except RuntimeError:
                pass  # the loop is gone: we are closing

        return ring

    async def _mail(self) -> None:
        store = self.service.app.triggers
        if not store.active("mail") and not store.active("watch"):
            self._tune_bells([])
            # nothing looks at the inbox: mail that comes until one does again is not told
            # afterwards, as with the calendar below
            store.forget_marks("mail_uid:")
            return
        self._tune_bells(self.service.settings.connectors.email.mailboxes())
        await self.service._poll_mail()

    def mail(self, trigger: Trigger, box: str, mail: NewMail, key: str) -> None:
        """A new mail for a ``watch`` trigger."""
        head = f"New mail in the mailbox “{box}”" if box else "New mail"
        if mail.bulk:
            head += " (sent to many: it has an address to unsubscribe at)"
        if mail.attachments:
            head += " (with attachments)"
        text = scrub_email_secrets(f"{head}\n{mail.render()}")
        self._add(trigger, "mail", scrub_email_secrets(mail.subject or mail.sender), text, key)

    # ------------------------------------------------------------------ calendar
    @property
    def _file(self) -> Path:
        return self.service.data_dir / "calendar-seen.json"

    def _load(self) -> dict[str, Seen]:
        if self._seen is None:
            try:
                raw = json.loads(self._file.read_text("utf-8"))
            except (OSError, ValueError):
                raw = {}
            self._seen = raw if isinstance(raw, dict) else {}
        return self._seen

    def _save(self) -> None:
        self._file.touch(mode=0o600, exist_ok=True)
        keep_private(self._file)
        self._file.write_text(json.dumps(self._seen, ensure_ascii=False), "utf-8")

    async def _calendar(self) -> None:
        cal, store = self.service.app.calendar, self.service.app.triggers
        triggers = store.active("watch")
        if not triggers or not cal.configured:
            if self._seen or self._file.exists():
                # switched off: what changes until it is on again is not told afterwards
                self._file.unlink(missing_ok=True)
                self._seen = None
                self._compared.clear()
            return
        now = time.monotonic()
        if now - self._asked_at >= max(10, self.service.settings.triggers.calendar_poll_seconds):
            self._asked_at = now
            changed = await self._changed_accounts()
            if changed:
                await cal.refresh(only=changed)
                self.service.bus.publish(
                    {"kind": "calendar", "calendar": self.service.calendar_view()}
                )
        self._compare(triggers)

    async def _changed_accounts(self) -> set[str]:
        out: set[str] = set()
        for account in self.service.app.calendar.accounts():
            try:
                stamp = await account.stamp()
            except ValueError as exc:
                logger.debug("calendar {}: {}", account.name, exc)
                continue
            before = self._stamps.get(account.name)
            self._stamps[account.name] = stamp
            if before != stamp:
                out.add(account.name)
        return out

    def _compare(self, triggers: list[Trigger]) -> None:
        cal = self.service.app.calendar
        now, dirty = datetime.now(cal.tz), False
        names = {f.name for f in cal.settings.feeds}
        seen = self._load()
        for name in [n for n in seen if n not in names]:
            del seen[name]
            dirty = True
        own = {
            uid
            for account in cal.accounts()
            for uid, at in account.own_changes.items()
            if time.time() - at < OWN_S
        }
        for name in names:
            state = cal.states.get(name)
            if state is None or state.error or not state.fetched_at:
                continue
            if self._compared.get(name) == state.fetched_at:
                continue
            fresh = snapshot(state.events, now)
            for change in compare(name, seen[name], fresh, now, own) if name in seen else ():
                for trigger in triggers:
                    if matches(trigger.match, change.title, change.text):
                        self._add(trigger, "event", change.title, change.text, change.key)
            self._compared[name] = state.fetched_at
            seen[name] = fresh
            dirty = True
        if dirty:
            self._save()

    # ------------------------------------------------------------------ handing over
    def _waiting(self) -> list[dict[str, Any]]:
        try:
            items = json.loads(self.service.app.triggers.get_meta(WAITING, "[]"))
        except ValueError:
            return []
        return items if isinstance(items, list) else []

    def _keep(self, items: list[dict[str, Any]]) -> None:
        self.service.app.triggers.set_meta(WAITING, json.dumps(items[-KEEP:], ensure_ascii=False))

    def _add(self, trigger: Trigger, kind: str, title: str, text: str, key: str) -> None:
        items = self._waiting()
        if any(i["trigger"] == trigger.id and i["key"] == key for i in items):
            return
        entry = {"trigger": trigger.id, "kind": kind, "title": title[:120], "text": text}
        self._keep([*items, {**entry, "key": key, "at": time.time()}])

    def hand_over(self) -> None:
        """Start a run with what has gathered, unless more is still coming in."""
        items = self._waiting()
        if not items:
            return
        store = self.service.app.triggers
        active = {t.id: t for t in store.active("watch")}
        kept = [i for i in items if i["trigger"] in active]
        if not self.service.profile.in_quiet_hours():
            for trigger in active.values():
                mine = [i for i in kept if i["trigger"] == trigger.id]
                now, wait = time.time(), self.service.settings.triggers.watch_wait_seconds
                if not mine or (
                    0 <= now - mine[-1]["at"] < wait and now - mine[0]["at"] < LONGEST_WAIT_S
                ):
                    continue
                batch = mine[:AT_ONCE]
                self._fire(trigger, batch)
                kept = [i for i in kept if i not in batch]
        if len(kept) != len(items):
            self._keep(kept)

    def _fire(self, trigger: Trigger, batch: list[dict[str, Any]]) -> None:
        room = CHARS // len(batch) - 20
        text = "\n\n---\n\n".join(
            i["text"] if len(i["text"]) <= room else i["text"][:room] + " […]" for i in batch
        )
        mails = sum(i["kind"] == "mail" for i in batch)
        events = len(batch) - mails
        words = self.service._push_words
        if len(batch) == 1:
            title = (words("Mail: ", "Mail: ") if mails else words("Event: ", "Termin: ")) + batch[
                0
            ]["title"]
        else:
            parts = []
            if mails:
                parts.append(
                    words("1 new mail", "1 neue Mail")
                    if mails == 1
                    else words(f"{mails} new mails", f"{mails} neue Mails")
                )
            if events:
                parts.append(
                    words("1 calendar change", "1 Terminänderung")
                    if events == 1
                    else words(f"{events} calendar changes", f"{events} Terminänderungen")
                )
            title = " · ".join(parts)
        key = hashlib.sha256("\n".join(i["key"] for i in batch).encode()).hexdigest()[:32]
        self.service.fire_trigger(
            trigger.id,
            what="New mail or a changed event (possibly several, divided by ---)",
            context=text,
            key=f"watch:{key}",
            label=title,
        )


__all__ = ["Arrivals"]

"""Voice messages: a recording becomes the person's message, and an answer becomes sound.

A device sends a recording as a file marked ``voice``. The bubble is there at once
(``voice: "hearing"``), the words follow (``"done"``), and only then does the message run, go to
the account's other devices and count as said. What cannot be recognised stays in the chat with
the reason (``"failed"``, ``"silent"``, ``"stopped"``) and can be tried again.

How long recordings stay is one setting, ``voice_keep_days``. The words always stay. This module
keeps a list of its own of the recordings here, because the chat's events are cut off at some
length and a recording must not outlive that unseen. What is deleted here goes from the relay
and the other devices too (docs/voice.md, docs/cloud.md).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nanomuse.background import spawn
from nanomuse.cloud import CloudError
from nanomuse.logger import logger
from nanomuse.schema import Attachment
from nanomuse.speech import client, wav
from nanomuse.speech.client import SpeechError
from nanomuse.speech.text import sentences

if TYPE_CHECKING:
    from nanomuse.config import LLMSettings
    from nanomuse.server.service import MuseService, Thread

#: days; 0 is not at all, -1 is always
KEEP = (0, 7, 30, 365, -1)
KEEP_DEFAULT = 30
#: what was not recognised can still be tried again for so long
RETRY_DAYS = 7
DAY_S = 86_400
LOOK_EVERY_S = 3_600.0
#: a recording that no message names yet: a message that found no way here waits for a day
LOOSE_DAYS = 2
FOLDER = "voice"
#: a voice message still waiting for its words, and one that never got any
WAITING = "hearing"
WITHOUT_WORDS = ("failed", "silent", "stopped")
MOST_WORDS = 20_000
#: in the list of recordings, in the place of a path: the file is not on this machine
ELSEWHERE = "mid:"


def recordings(event: dict[str, Any]) -> list[dict[str, Any]]:
    """The recordings of a message that are still there."""
    files = event.get("files") or []
    return [f for f in files if isinstance(f, dict) and f.get("voice") and not f.get("gone")]


class VoiceMessages:
    def __init__(self, svc: MuseService):
        self.svc = svc
        self.path = svc.data_dir / "recordings.json"
        #: workspace path → {thread, event, mid, sha256, at, ours}, and ``reply_to`` with a
        #: whole post only the phone has, until the words are there: the chat keeps its beginning
        self.kept: dict[str, dict[str, Any]] = {}
        #: deleted here, the relay has not heard of it: {mid, sha256, account}
        self.gone: list[dict[str, str]] = []
        self._hearing: dict[str, tuple[Thread, asyncio.Task[None]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._timer: asyncio.Task[None] | None = None
        #: a test's transport for the services
        self.transport: Any = None
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text("utf-8"))
            self.kept = {str(k): dict(v) for k, v in data["kept"].items()}
            self.gone = [dict(row) for row in data["gone"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"kept": self.kept, "gone": self.gone}, indent=1), "utf-8")
            tmp.replace(self.path)
        except OSError as exc:  # pragma: no cover
            logger.warning("could not save the list of recordings: {}", exc)

    def _folder(self) -> Path:
        return folder_of(self.svc.workspace()).resolve()

    # ------------------------------------------------------------------ what is set
    def slot(self, task: str) -> tuple[LLMSettings, str]:
        page = self.svc.models_page
        slot = page.slot(task)
        if slot is None or not slot.model:
            raise SpeechError("none")
        return slot, page._key(slot.api_key)

    def can(self, task: str) -> bool:
        slot = self.svc.models_page.slot(task)
        return slot is not None and bool(slot.model)

    @property
    def keep_days(self) -> int:
        days = self.svc.connections.data.get("voice_keep_days")
        return days if days in KEEP else KEEP_DEFAULT

    def view(self) -> dict[str, Any]:
        """``would_go``: how many recordings each choice deletes at once, for the question."""
        now = time.time()
        return {
            "listen": self.can("listen"),
            "speak": self.can("speak"),
            "keep_days": self.keep_days,
            "kept": len(self.kept),
            "would_go": {str(d): len(self._too_old(d, now)) for d in KEEP if d >= 0},
        }

    def set_keep(self, days: Any) -> None:
        if isinstance(days, bool) or days not in KEEP:
            raise ValueError("voice_keep_days must be one of " + ", ".join(map(str, KEEP)))
        self.svc.connections.data = {**self.svc.connections.data, "voice_keep_days": days}
        self.svc.connections._save()
        self.sweep()

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._go_on()
        if self._timer is None or self._timer.done():
            self._timer = asyncio.create_task(self._look(), name="recordings")

    def stop(self) -> list[asyncio.Task[None]]:
        """Everything under way cancelled; the caller waits for it. A recording that waits for
        its words is taken up again at the next start."""
        tasks = [task for _, task in self._hearing.values()]
        if self._timer is not None:
            tasks.append(self._timer)
        self._timer = None
        for task in tasks:
            task.cancel()
        self._hearing.clear()
        return tasks

    def _go_on(self) -> None:
        """What was waiting for its words when the process ended. A message from a phone is the
        phone's to send again: it was told that the server stopped."""
        for row in list(self.kept.values()):
            thread = self.svc.threads.get(str(row.get("thread")))
            event = thread.timeline.get(str(row.get("event"))) if thread else None
            if thread is None or event is None or event.get("voice") != WAITING:
                continue
            if event.get("via_device"):
                self._put(thread, event, voice="failed", voice_code="restart")
            else:
                self._begin(thread, event, thread.agent.ui_language)

    async def _look(self) -> None:
        while True:
            try:
                self.sweep()
                await self.tell()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the next look comes in an hour
                logger.warning("looking after the recordings failed: {}", exc)
            await asyncio.sleep(LOOK_EVERY_S)

    # ------------------------------------------------------------------ a recording comes in
    def take(
        self,
        thread: Thread,
        files: list[Attachment],
        language: str,
        seconds: float = 0.0,
        origin: dict[str, str] | None = None,
        mid: str = "",
        reply_to: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The bubble for a recording the person made on a signed-in device; its words follow.
        ``seconds`` is the device's word and counts only when the file does not say it."""
        if thread.device:
            raise ValueError("a voice message cannot go to another device")
        if len(files) != 1:
            raise ValueError("a voice message is one recording and nothing else")
        if not self.can("listen"):
            raise ValueError("no model for recognising speech is chosen")
        file = files[0]
        path = self.svc.resolve_workspace_path(file.path)
        # what a voice message holds is deleted one day: never a file that is somebody's own
        if path.parent != self._folder():
            raise ValueError("this is not a recording")
        svc = self.svc
        known = svc.sync.claim(thread, origin["mid"]) if origin else None
        row = self.kept.get(file.path)
        if row is not None and (known is None or row.get("event") != known["id"]):
            raise ValueError("this recording belongs to another message")
        raw = path.read_bytes()
        sound = wav.read(raw)
        if sound is None and not file.mime.startswith("audio/"):
            raise ValueError("this is not a recording")
        length = sound.seconds if sound is not None else max(0.0, min(float(seconds), 86_400.0))
        entry: dict[str, Any] = {
            **file.model_dump(),
            "kind": "audio",
            "voice": True,
            "seconds": round(length, 1),
        }
        sha = hashlib.sha256(raw).hexdigest()
        if origin:
            entry["sha256"] = sha  # it came over the relay, so it is there
        data: dict[str, Any] = {"text": "", "files": [entry], "voice": WAITING, "voice_code": ""}
        if mid:
            data["mid"] = mid
        if reply_to:
            data["reply_to"] = svc.quoted(thread, reply_to)
        svc._end_what_stays(thread)
        if origin and known is not None:
            for old in recordings(known):  # sent once more: the file came once more
                if old.get("path") != file.path:
                    self._unlink(str(old.get("path") or ""))
            svc.ui.patch(thread.id, known["id"], **data, **origin)
            event = known
            svc.questions.wrote(event)
        else:
            event = svc.ui.emit({"type": "user", "thread": thread.id, **data, **(origin or {})})
        self.note(thread, event, entry, sha, reply_to)
        svc.bus.publish({"kind": "thread", "thread": thread.meta()})
        thread.timeline.checkpoint()
        # sent once more by the person: what sounded like silence is tried all the same
        self._begin(thread, event, language, sure=known is not None)
        return event

    def note(
        self,
        thread: Thread,
        event: dict[str, Any],
        file: dict[str, Any],
        sha: str,
        reply_to: dict[str, Any] | None = None,
    ) -> None:
        """A recording is here from now on, made here or brought by the sync. One that is still
        on the relay alone is on the list too, or nothing would ever delete it there."""
        try:
            at = datetime.fromisoformat(str(event.get("ts")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            at = time.time()
        if file.get("path"):
            self.kept.pop(_elsewhere(event), None)
        path = str(file.get("path") or "") or _elsewhere(event)
        before = self.kept.get(path, {})
        if reply_to is None and before.get("event") == event["id"]:
            reply_to = before.get("reply_to")
        self.kept[path] = {
            "thread": thread.id,
            "event": event["id"],
            "mid": str(event.get("mid") or ""),
            "sha256": sha,
            "at": int(at),
            "ours": event.get("via_device") is None or bool(event.get("voice")),
            **({"reply_to": reply_to} if reply_to and reply_to.get("whole") else {}),
        }
        self._save()

    def again(self, thread_id: str, event_id: str) -> dict[str, Any]:
        """The person asks for the words once more, also of what sounded like silence."""
        thread = self.svc.threads.get(thread_id)
        event = thread.timeline.get(event_id) if thread else None
        if thread is None or event is None or not recordings(event):
            raise KeyError(event_id)
        if event.get("voice") in WITHOUT_WORDS:
            self._put(thread, event, voice=WAITING, voice_code="")
            self._begin(thread, event, thread.agent.ui_language, sure=True)
        return event

    def has_words(self, mid: str) -> bool:
        found = self.svc.sync.find(mid)
        return found is not None and found[1].get("voice") == "done"

    def run_again(
        self,
        thread: Thread,
        mid: str,
        language: str,
        once: bool = False,
        reply_to: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """A phone asks again for the run of a message whose words are there. They stay as they
        were recognised, and nothing needs the recording."""
        event = self.svc.sync.claim(thread, mid)
        if event is None or event.get("voice") != "done":
            raise ValueError("this message is in another chat")
        self.svc._end_what_stays(thread)
        words = str(event.get("text") or "")
        self.svc.said_aloud(thread, event, words, language, once, reply_to)
        return event

    def _begin(
        self, thread: Thread, event: dict[str, Any], language: str, sure: bool = False
    ) -> None:
        thread.behind.append(event["id"])
        task = asyncio.create_task(self._hear(thread, event, language, sure), name="hearing")
        self._hearing[event["id"]] = (thread, task)

    def waiting(self, thread_id: str) -> set[str]:
        """The ids of the messages in a chat that still wait for their words."""
        out = set()
        for event_id, (thread, _) in self._hearing.items():
            if thread.id == thread_id and (event := thread.timeline.get(event_id)):
                out.add(str(event.get("mid") or ""))
            out |= {held.mid for held in thread.behind if not isinstance(held, str)}
        return out - {""}

    def goes_on(self, thread: Thread, event_id: str) -> None:
        """A voice message has its words or will get none: what was written after it, and waited
        for it, has its turn now, up to the next one that is still being recognised."""
        if event_id in thread.behind:
            thread.behind.remove(event_id)
        while thread.behind and not isinstance(thread.behind[0], str):
            thread.inbox.put_nowait(thread.behind.pop(0))
        self.svc._ensure_worker(thread)

    def give_up(self, thread_id: str) -> bool:
        """The stop button, while the words are not there yet. What waited behind goes too, as
        what is queued behind a run does."""
        mine = [(e, *held) for e, held in self._hearing.items() if held[0].id == thread_id]
        for event_id, thread, task in mine:
            task.cancel()
            self._hearing.pop(event_id, None)
            if (event := thread.timeline.get(event_id)) and event.get("voice") == WAITING:
                self._failed(thread, event, "stopped", "")
        if mine:
            behind, mine[0][1].behind = mine[0][1].behind, []
            for held in behind:
                if not isinstance(held, str):
                    self.svc.hub.chats.voice_over(held.mid, {"state": "cancelled"})
        return bool(mine)

    # ------------------------------------------------------------------ its words
    def _over(self, event: dict[str, Any]) -> None:
        """It waits no longer: from here on its run, or nothing, is what a phone hears of."""
        held = self._hearing.get(event["id"])
        if held is not None and held[1] is asyncio.current_task():
            del self._hearing[event["id"]]

    async def _hear(self, thread: Thread, event: dict[str, Any], language: str, sure: bool) -> None:
        try:
            # one after the other, so that two messages keep their order
            async with self._locks.setdefault(thread.id, asyncio.Lock()):
                words = await self._words(event, language, sure)
        except SpeechError as exc:
            self._over(event)
            logger.info("a recording was not recognised: {} {}", exc.code, exc.detail)
            self._failed(thread, event, "silent" if exc.code == "silent" else "failed", exc.code)
        except OSError:
            self._over(event)
            self._failed(thread, event, "failed", "gone")
        except Exception:  # noqa: BLE001 - the message must not wait for ever
            self._over(event)
            logger.exception("a recording was not recognised")
            self._failed(thread, event, "failed", "other")
        else:
            self._over(event)
            self._heard(thread, event, words, language)
        self.goes_on(thread, event["id"])

    async def _words(self, event: dict[str, Any], language: str, sure: bool) -> str:
        file = next(iter(recordings(event)), None)
        if file is None:
            raise SpeechError("gone")
        path = self.svc.resolve_workspace_path(str(file["path"]))
        raw = await asyncio.to_thread(path.read_bytes)
        sound = wav.read(raw)
        if sound is not None and not sure and not await asyncio.to_thread(wav.spoken, sound):
            raise SpeechError("silent")
        slot, key = self.slot("listen")
        chosen = self.svc.settings.agent.language
        with self.svc.models_page.using("listen"):
            words = await client.transcribe(
                slot,
                key,
                raw,
                name=path.name,
                mime="audio/wav" if sound is not None else str(file.get("mime") or "audio/mp4"),
                language=chosen if chosen not in ("", "auto") else language,
                transport=self.transport,
            )
        if not any(c.isalnum() for c in words):
            raise SpeechError("silent")
        return words[:MOST_WORDS]

    def _there(self, thread: Thread, event: dict[str, Any]) -> bool:
        here = self.svc.threads.get(thread.id) is thread
        return here and thread.timeline.get(event["id"]) is event

    def _put(self, thread: Thread, event: dict[str, Any], **fields: Any) -> None:
        self.svc.ui.patch(thread.id, event["id"], **fields)

    def _failed(self, thread: Thread, event: dict[str, Any], state: str, code: str) -> None:
        if not self._there(thread, event):
            return
        self._put(thread, event, voice=state, voice_code=code)
        outcome = (
            {"state": "cancelled"}
            if state == "stopped"
            else {"state": "failed", "error": f"voice_{code}", "text": ""}
        )
        self.svc.hub.chats.voice_over(str(event.get("mid") or ""), outcome)

    def _heard(self, thread: Thread, event: dict[str, Any], words: str, language: str) -> None:
        if not self._there(thread, event):
            return
        self._put(thread, event, text=words, voice="done", voice_code="")
        thread.timeline.checkpoint()
        row = next((r for r in self.kept.values() if r.get("event") == event["id"]), {})
        self.svc.said_aloud(thread, event, words, language, reply_to=row.get("reply_to"))
        if row.pop("reply_to", None):
            self._save()
        if self.keep_days == 0:
            self.forget(thread, event)

    # ------------------------------------------------------------------ reading aloud
    async def speak(
        self,
        text: str,
        part: int = 0,
        language: str = "",
        voice: str | None = None,
        speed: float | None = None,
    ) -> tuple[bytes, int]:
        """One piece of ``text`` as a WAV file, and how many there are. The caller asks for the
        next while one plays, so the voice begins with the first sentence. ``voice`` and
        ``speed`` try another choice than the saved one."""
        slot, key = self.slot("speak")
        pieces = sentences(text[:MOST_WORDS], language)
        if not 0 <= part < len(pieces):
            return b"", len(pieces)
        said = self.svc.settings.speak
        trying = voice is not None or speed is not None
        with contextlib.nullcontext() if trying else self.svc.models_page.using("speak"):
            sound = await client.speak(
                slot,
                key,
                pieces[part],
                voice=said.voice if voice is None else voice,
                speed=said.speed if speed is None else speed,
                transport=self.transport,
            )
        return sound, len(pieces)

    # ------------------------------------------------------------------ how long they stay
    def _event(self, row: dict[str, Any]) -> tuple[Thread | None, dict[str, Any] | None]:
        thread = self.svc.threads.get(str(row.get("thread")))
        return thread, thread.timeline.get(str(row.get("event"))) if thread else None

    def _too_old(self, days: int, now: float) -> list[str]:
        if days < 0:
            return []
        out = []
        for path, row in self.kept.items():
            if not (row.get("ours") or self.svc.roles.on):
                continue  # another runtime made it: that one, or the account's server, decides
            event = self._event(row)[1]
            state = event.get("voice") if event is not None else ""
            limit = max(days, RETRY_DAYS) if state in (WAITING, *WITHOUT_WORDS) else days
            if now - int(row.get("at") or 0) >= limit * DAY_S:
                out.append(path)
        return out

    def sweep(self) -> int:
        """What has been here longer than the setting says goes, on every device."""
        old = self._too_old(self.keep_days, time.time())
        for path in old:
            row = self.kept[path]
            thread, event = self._event(row)
            if thread is not None and event is not None:
                self.forget(thread, event)
            else:
                self._unlink(path)
                self.file_gone(str(row.get("mid") or ""), str(row.get("sha256") or ""))
        if old:
            logger.info("{} recording(s) deleted, their words stay", len(old))
            self.changed()
        self._sweep_loose()
        return len(old)

    def _sweep_loose(self) -> None:
        """Recordings that came here and never became a message: the app was closed in between,
        or the message was refused. Nobody sees them, so nobody could delete them."""
        try:
            old = [
                file
                for file in self._folder().iterdir()
                if file.is_file() and time.time() - file.stat().st_mtime > LOOSE_DAYS * DAY_S
            ]
        except OSError:
            return  # no folder yet
        if not old:
            return
        # the chats are asked too: the list may have been lost
        named = {str(self.svc.workspace() / path) for path in self.kept} | {
            str(self.svc.workspace() / str(f.get("path") or ""))
            for thread in self.svc.threads.values()
            for event in thread.timeline.events
            for f in recordings(event)
        }
        for file in old:
            if str(file) not in named:
                file.unlink(missing_ok=True)
                logger.info("a recording that no message names is deleted")

    def forget(self, thread: Thread, event: dict[str, Any], tell: bool = True) -> bool:
        """The recording of a message goes, its words stay. ``tell``: the relay and the other
        devices hear of it; not when they said so themselves."""
        mine = recordings(event)
        if not mine:
            return False
        for file in mine:
            self._unlink(str(file.get("path") or "") or _elsewhere(event))
            sha = str(file.pop("sha256", "") or "")
            file.update(gone=True, path="", kind="audio")
            if tell and (sha or event.get("mid")):
                self.file_gone(str(event.get("mid") or ""), sha)
        self._put(thread, event, files=event["files"])
        return True

    def forget_by_id(self, thread_id: str, event_id: str) -> None:
        """The person deletes one recording."""
        thread = self.svc.threads.get(thread_id)
        event = thread.timeline.get(event_id) if thread else None
        if thread is None or event is None or not recordings(event):
            raise KeyError(event_id)
        if event.get("voice") == WAITING:
            raise ValueError("the recording is being recognised")
        self.forget(thread, event)
        self.changed()

    def delete_by_mid(self, mid: str) -> None:
        """The same from a phone, which knows the message by its id on every device."""
        found = self.svc.sync.find(mid)
        if found is not None and recordings(found[1]):
            self.forget_by_id(found[0].id, found[1]["id"])

    def gone_elsewhere(self, mid: str) -> None:
        found = self.svc.sync.find(mid) if mid else None
        if found is not None:
            self.forget(*found, tell=False)

    def drop(self, events: list[dict[str, Any]]) -> None:
        """Messages are deleted, whole chats or single ones: their recordings go with them. The
        other devices hear of the message, and only the relay has to be told of the file."""
        for event in events:
            for file in recordings(event):
                self._unlink(str(file.get("path") or "") or _elsewhere(event))
                if sha := str(file.get("sha256") or ""):
                    self.file_gone("", sha)

    def moved(self, old: str, new: str) -> None:
        """A chat goes on under another id."""
        rows = [row for row in self.kept.values() if row.get("thread") == old]
        for row in rows:
            row["thread"] = new
        if rows:
            self._save()

    def _unlink(self, path: str) -> None:
        if path and not path.startswith(ELSEWHERE):
            try:
                file = self.svc.resolve_workspace_path(path)
                if file.parent == self._folder():
                    file.unlink(missing_ok=True)
            except (OSError, ValueError) as exc:
                logger.warning("a recording could not be deleted: {}", exc)
        if self.kept.pop(path, None) is not None:
            self._save()

    # ------------------------------------------------------------------ telling the relay
    def file_gone(self, mid: str, sha: str) -> None:
        """Noted for the relay, and told now when it can be reached."""
        if not (mid or sha):
            return
        self.gone.append({"mid": mid, "sha256": sha, "account": self.svc.sync.account_id})
        self._save()
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return  # the next look tells it
        spawn(self.tell(), "telling the relay about deleted recordings")

    async def tell(self) -> None:
        """What is deleted here goes at the relay too. Kept until the relay took it."""
        hub = self.svc.hub
        mine = [g for g in self.gone if g["account"] == self.svc.sync.account_id]
        if not mine or not hub.signed_in:
            return
        try:
            await self.svc.sync.recordings_gone(mine)
        except CloudError as exc:
            logger.debug("the relay does not know yet of {} recording(s): {}", len(mine), exc)
            return
        self.gone = [g for g in self.gone if g not in mine]
        self._save()

    def changed(self) -> None:
        self.svc.bus.publish({"kind": "settings", "settings": self.svc.settings_view()})


def _elsewhere(event: dict[str, Any]) -> str:
    return f"{ELSEWHERE}{event.get('mid') or ''}"


def folder_of(workspace: Path) -> Path:
    return workspace / "attachments" / FOLDER


__all__ = ["KEEP", "WAITING", "VoiceMessages", "folder_of", "recordings"]

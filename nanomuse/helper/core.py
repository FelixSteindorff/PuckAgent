"""The helper itself: a call comes in from the hub, is judged here, perhaps asked about, and
carried out or refused."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from nanomuse.helper import words, work
from nanomuse.helper.box import Box
from nanomuse.helper.programs import Programs
from nanomuse.helper.questions import LEVEL_S, Push, Questions, Tell
from nanomuse.helper.rules import ACTIONS, SHOWN_WHOLE, Closed, Step, judge
from nanomuse.hub import actions
from nanomuse.hub.actions import ActionError
from nanomuse.hub.client import IncomingCall
from nanomuse.logger import logger
from nanomuse.permissions import Level
from nanomuse.private import keep_private

_ORDER = [level.value for level in Level]
_JOURNAL_BYTES = 1_000_000
#: how many calls may be under way
_AT_ONCE = 16


class Helper:
    def __init__(
        self,
        *,
        folder: Path,
        server: str,
        name: str,
        closed: Iterable[Path | str],
        tell: Tell,
        push: Push,
        lang: str = "en",
        home: Path | None = None,
    ):
        self.folder = folder
        #: the one device whose calls count: the server that gave this computer its key
        self.server = server
        self.name = name
        self.tell = tell
        self.home = home or Path.home()
        self.closed = Closed([folder, *closed])
        self.box = Box(self.closed, self.home)
        self.copies = work.Copies(folder / "copies")
        self.programs = Programs(self.home, self.closed, folder / "programs", folder / "copies")
        self.questions = Questions(tell, push, lang)
        self.level, self.wanted, self._refused = self._read()
        self._raising: asyncio.Task[None] | None = None
        self._running = 0

    # ------------------------------------------------------------------ the level
    def _read(self) -> tuple[str, str, str]:
        """The level, what the server wants, and what the person said no to. A file that cannot
        be read is the most careful level."""
        careful = Level.CAUTIOUS.value
        try:
            kept = json.loads((self.folder / "level.json").read_text(encoding="utf-8"))
            level, wanted, refused = (str(kept.get(k) or "") for k in ("level", "wanted", "no"))
        except (OSError, ValueError, AttributeError):
            return careful, "", ""
        if level not in _ORDER:
            return careful, "", ""
        return level, wanted if wanted in _ORDER else "", refused

    def _write(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self.folder / "level.json.part"
        kept = {"level": self.level, "wanted": self.wanted, "no": self._refused}
        part.write_text(json.dumps(kept), encoding="utf-8")
        keep_private(part)
        os.replace(part, self.folder / "level.json")

    def set_level(self, wanted: str) -> dict[str, Any]:
        """What the server says. The same or a more careful one counts at once; a freer one needs
        a yes from the person, once."""
        if wanted not in _ORDER:
            raise ActionError("bad_args", "level must be one of " + ", ".join(_ORDER))
        known = self.wanted
        self.wanted = wanted
        if _ORDER.index(wanted) <= _ORDER.index(self.level):
            if wanted != self.level:
                self.questions.forget()
            self.level, self._refused = wanted, ""
            self._stop_raising()
        elif wanted != known:
            self._stop_raising()
        self._write()
        if self.level != wanted and self._refused != wanted and self._raising is None:
            self._raising = asyncio.create_task(self._raise(wanted), name="helper-level")
        self.say_level()
        return {"level": self.level, "wanted": self.wanted}

    def _stop_raising(self) -> None:
        if self._raising is not None:
            self._raising.cancel()
            self._raising = None

    async def _raise(self, wanted: str) -> None:
        try:
            allowed, who = await self.questions.ask(
                lambda lang: words.level(lang, self.name, self.level, wanted),
                seconds=LEVEL_S,
            )
            if who != "busy" and self.wanted == wanted:
                self._refused = "" if allowed else wanted
                if allowed:
                    self.level = wanted
                self._write()
            self.journal("level", "allow" if allowed else "deny", who, wanted)
        finally:
            if self._raising is asyncio.current_task():
                self._raising = None
                self.say_level()

    def accept_level(self) -> None:
        """The person took the server's level over in the app's settings."""
        if self.wanted in _ORDER:
            self._stop_raising()
            self.level, self._refused = self.wanted, ""
            self._write()
            self.journal("level", "allow", "computer", self.level)
        self.say_level()

    def say_level(self) -> None:
        self.tell({"type": "level", "level": self.level, "wanted": self.wanted or self.level})

    # ------------------------------------------------------------------ calls
    async def on_call(self, call: IncomingCall) -> None:
        if call.action == "approve":
            await self._answered(call)
            return
        if call.sender_id != self.server:
            await call.fail(
                "not_allowed", f"{self.name} takes steps only from the Puck server it belongs to"
            )
            return
        if call.action not in ACTIONS:
            await call.fail(
                "unknown_action",
                f"{self.name} does not do '{call.action}': no Puck runs on it, only a helper that "
                "carries out steps",
            )
            return
        if self._running >= _AT_ONCE:
            await call.fail("busy", f"{self.name} is busy with other steps")
            return
        self._running += 1
        try:
            await call.result(await self._do(call))
        except ActionError as exc:
            await call.fail(exc.code, exc.message)
        finally:
            self._running -= 1

    async def _answered(self, call: IncomingCall) -> None:
        """A phone's answer. Never one from the server: it would agree to its own steps."""
        phone = call.sender.get("kind") == "phone" and call.sender_id != self.server
        allow = call.args.get("allow") is True
        question = str(call.args.get("approval_id") or "")
        await call.result({"ok": phone and self.questions.answer(question, allow, "phone")})

    async def _do(self, call: IncomingCall) -> dict[str, Any]:
        action, args = call.action, call.args
        if action == "level":
            return self.set_level(str(args.get("level") or ""))
        if action == "info":
            return self.info()
        if action == "notify":
            return await asyncio.to_thread(
                actions.notify, str(args.get("text", "")), str(args.get("title") or "Puck")
            )
        boxed = await asyncio.to_thread(self.box.works) if action == "shell" else False
        level = self.level
        step = judge(
            level,
            action,
            args,
            self.closed,
            boxed=boxed,
            home=self.home,
            in_the_way=self.programs.in_the_way,
        )
        if step.rule.decision == "deny":
            self.journal(action, "deny", "rules", _brief(step))
            raise ActionError(
                "forbidden",
                "this is closed on this computer at every level: passwords, keys, and Puck's own "
                "settings here",
            )
        if action == "file.put":
            work.payload(args)
            if step.rule.copy_first and args.get("force") is not True:
                raise ActionError("exists", f"{step.path} already exists; force replaces it")
            if step.path is not None and step.path.is_dir():
                raise ActionError("is_dir", f"{step.path} is a folder")
        who = "level"
        if step.rule.decision == "ask":
            if action == "shell" and self.questions.agreed_before(
                str(args.get("command") or ""), str(args.get("cwd") or "")
            ):
                who = "confirmed"
            else:
                who = await self._ask(step, str(args.get("task") or "")[:64])
        self.journal(action, "allow", who, _brief(step))
        done = await asyncio.to_thread(self._carry_out, step, args)
        for path in done.pop("undone", []):
            self.journal(action, "undone", "rules", path)
        return done

    async def _ask(self, step: Step, task: str) -> str:
        if len(step.text) > SHOWN_WHOLE:
            raise ActionError(
                "too_long",
                f"a command of more than {SHOWN_WHOLE} characters cannot be shown for a question; "
                "put it into a file with file.put and run that",
            )
        about = step.about(task)

        def said(lang: str) -> dict[str, str]:
            scope = words.say(lang, "task" if about else "once")
            return {**words.step(lang, self.name, step), "scope": scope}

        allowed, who = await self.questions.ask(said, about=about)
        if allowed:
            return who
        self.journal(step.action, "deny", who, _brief(step))
        if who == "busy":
            raise ActionError("busy", f"too many questions wait for an answer on {self.name}")
        raise ActionError(
            "not_allowed",
            f"nobody answered on {self.name}, so it was not done"
            if who == "nobody"
            else f"the person at {self.name} did not allow it",
        )

    def _carry_out(self, step: Step, args: dict[str, Any]) -> dict[str, Any]:
        if step.action == "shell":
            return work.shell(step, args, self.box, self.programs)
        if step.action == "open":
            return work.open_it(step)
        assert step.path is not None
        if step.action == "files":
            return actions.files(str(step.path))
        if step.action == "file.get":
            return work.get(step.path)
        return work.put(step, args, self.copies, self.programs)

    def info(self) -> dict[str, Any]:
        said = actions.info()
        said.update(
            {
                "name": self.name,
                "actions": list(ACTIONS),
                "helper": True,
                "home": str(self.home),
                "cwd": str(self.home),
                "level": self.level,
                "wanted": self.wanted or self.level,
            }
        )
        return said

    # ------------------------------------------------------------------ the journal
    def journal(self, action: str, decision: str, by: str, brief: str) -> None:
        """What was done and refused here, for the person to read. Not what a file held or a
        command printed."""
        line = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "action": action,
            "decision": decision,
            "by": by,
            "what": brief,
        }
        path = self.folder / "journal.jsonl"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > _JOURNAL_BYTES:
                os.replace(path, self.folder / "journal.old.jsonl")
            new = not path.exists()
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, ensure_ascii=False) + "\n")
            if new:
                keep_private(path)
        except OSError:
            logger.exception("the journal could not be written")

    def tidy(self) -> None:
        """What is done at the start: old copies go, and a look a crash prevented is made up."""
        self.copies.tidy()
        undone = self.programs.recover()
        for path in dict.fromkeys(undone.aside + undone.back):
            self.journal("shell", "undone", "rules", str(path))

    async def close(self) -> None:
        await asyncio.to_thread(self.box.stop)
        raising = self._raising
        self._stop_raising()
        if raising is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await raising


def _brief(step: Step) -> str:
    return (step.text or str(step.path or ""))[:300]


__all__ = ["Helper"]

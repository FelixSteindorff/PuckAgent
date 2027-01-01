"""A run on the disk while it is under way.

The conversation is saved as one file when a run ends. Writing all of it after every step would
hold everything else up in a long conversation, so a step only adds its own messages to a second
file beside it. That file names the save it goes on from: once the conversation is saved again,
or was changed, its lines count for nothing.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from nanomuse.logger import logger
from nanomuse.schema import Message


def journal_of(session_file: Path) -> Path:
    return session_file.with_suffix(".steps")


class Journal:
    def __init__(self) -> None:
        self.base = ""  # the save the lines go on from; "" while there is none
        self.count = 0  # messages that are on the disk, in the save or as lines
        self._fresh = True  # nothing of this save is in the file yet

    def begin(self) -> str:
        """The name for the next save of the whole conversation."""
        return uuid.uuid4().hex

    def go_on(self, base: str, count: int) -> None:
        """From a save that is on the disk. What the file still holds is of no use then, and
        may end in half a line: the first step begins the file anew."""
        self.base, self.count, self._fresh = base, count, True

    def saved(self, session_file: Path, base: str, count: int) -> None:
        self.go_on(base, count)
        try:
            journal_of(session_file).unlink(missing_ok=True)
        except OSError as exc:  # its lines name another save and are passed over
            logger.debug("could not remove the steps of a run: {}", exc)

    def add(
        self, session_file: Path, messages: list[Message], turns: int, private: bool = False
    ) -> bool:
        """Write down what came since the last time. False when only a save of everything will
        do. The system writes it to the disk in its own time: this is for a process that ends,
        and the conversation is synced to the disk when the run is over."""
        if not self.base or len(messages) < self.count:
            return False
        new = messages[self.count :]
        if not new:
            return True
        lines = [
            {
                "base": self.base,
                "at": self.count + n,
                "turns": turns,
                "private": private,
                "message": message.model_dump(mode="json"),
            }
            for n, message in enumerate(new)
        ]
        text = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
        how = os.O_TRUNC if self._fresh else os.O_APPEND
        base, self.base = self.base, ""  # a write that fails may leave half a line: save it all
        handle = os.open(journal_of(session_file), os.O_WRONLY | os.O_CREAT | how, 0o600)
        with os.fdopen(
            handle, "w", encoding="utf-8", errors="backslashreplace", newline="\n"
        ) as out:
            out.write(text)
        self.base, self._fresh = base, False
        self.count = len(messages)
        return True


def read_steps(session_file: Path, base: str, count: int) -> tuple[list[Message], int, bool]:
    """The messages after the save ``base`` of ``count`` messages, the turn they belong to, and
    whether private data had been read by then.
    A line the end of the process cut off ends it."""
    found: list[Message] = []
    turns, private = 0, False
    try:
        text = journal_of(session_file).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return found, turns, private
    # at line ends alone: a message can hold other characters that count as one elsewhere
    for line in text.split("\n")[:-1] if base else []:
        try:
            row: dict[str, Any] = json.loads(line)
            if row["base"] != base or row["at"] != count + len(found):
                continue
            found.append(Message.model_validate(row["message"]))
            turns, private = int(row["turns"]), private or row.get("private") is True
        except (ValueError, KeyError, TypeError):
            break
    return found, turns, private


__all__ = ["Journal", "journal_of", "read_steps"]

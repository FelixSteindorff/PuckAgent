"""Which messages of the web app are here already (docs/app.md, "A message is sent once").

The page gives every message an id and keeps it until the server says it has it. A line that
drops leaves the page in doubt, so it asks, and sends again under the same id; this is what the
answer rests on. The receipt outlives the message: a chat that was cleared meanwhile does not get
the same words a second time.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: the same shape the hub takes from a phone (nanomuse/hub/chat_turns.py)
MID = re.compile(r"[a-z0-9][a-z0-9._:-]{3,63}")
KEEP_DAYS = 90


class SentConflict(ValueError):
    """The id belongs to a message with other words."""


@dataclass
class Receipt:
    thread: str
    event: str
    digest: str


def digest(
    thread: str, text: str, files: list[str], via: str, about: dict[str, Any] | None = None
) -> str:
    said = [thread, text.strip(), files, via]
    raw = json.dumps([*said, about] if about else said, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


class SentMessages:
    def __init__(self, data_dir: Path):
        self.path = data_dir / "hub-turns.sqlite"

    def _db(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=2)
        db.execute("""CREATE TABLE IF NOT EXISTS web_messages (
            mid TEXT PRIMARY KEY, thread TEXT, event TEXT, digest TEXT, created REAL)""")
        return db

    def get(self, mid: str) -> Receipt | None:
        with contextlib.closing(self._db()) as db:
            row = db.execute(
                "SELECT thread, event, digest FROM web_messages WHERE mid=?", (mid,)
            ).fetchone()
        return Receipt(*row) if row else None

    def add(self, mid: str, receipt: Receipt) -> None:
        now = time.time()
        with contextlib.closing(self._db()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO web_messages VALUES (?,?,?,?,?)",
                (mid, receipt.thread, receipt.event, receipt.digest, now),
            )
            db.execute("DELETE FROM web_messages WHERE created < ?", (now - KEEP_DAYS * 86400,))

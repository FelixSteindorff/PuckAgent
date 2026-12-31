"""What the model calls cost: tokens, the share read from the provider's cache, and time.

One line of numbers per answered call in ``<data_dir>/usage.jsonl``, read by ``nanomuse usage``.
It holds the model, what the call was for (:data:`KINDS`) and its number within the turn; no
text, no title and nothing that names a chat. It stays on this computer. The file is kept
under :data:`MAX_BYTES`: the oldest lines go first.
"""

from __future__ import annotations

import json
import os
import statistics
import threading
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from nanomuse.llm import session
from nanomuse.logger import logger

FILE = "usage.jsonl"
MAX_BYTES = 4_000_000
#: what a call was for; ``background`` is every call that is not a step of a turn or a screen
KINDS = ("chat", "call", "routine", "feed", "goal", "device", "screen", "background")
_KIND_OF_RUN = {"person": "chat", "schedule": "routine", "hub": "device"}

_path: Path | None = None
_lock = threading.Lock()


def keep_in(data_dir: Path) -> None:
    """Where the lines go from now on; before this nothing is written."""
    global _path
    _path = Path(data_dir) / FILE


def _kind() -> str:
    if session.in_trajectory():
        return "screen"
    turn = session.current_turn()
    if turn is not None and session.answering():
        return "call" if turn.call else _KIND_OF_RUN.get(turn.run, turn.run)
    return "feed" if session.current_run() == "feed" else "background"


class Measured:
    """One model call from its start; :meth:`done` writes the line."""

    def __init__(self, step: int) -> None:
        self.step = step
        self.kind = _kind()
        self.started = time.monotonic()
        self.first: float | None = None

    def heard(self, on_delta: Callable[[str], None] | None) -> Callable[[str], None] | None:
        """``on_delta`` as before, noting when the first word came."""
        if on_delta is None:
            return None

        def delta(piece: str) -> None:
            if self.first is None and piece.strip():
                self.first = time.monotonic() - self.started
            on_delta(piece)

        return delta

    def done(self, asked: str, answered: str | None, usage: dict[str, Any] | None) -> None:
        seconds = time.monotonic() - self.started
        if _path is None:
            return
        line: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "model": _model(asked, answered),
            "kind": self.kind,
        }
        if self.step:
            line["step"] = self.step
        line.update(tokens(usage or {}))
        if self.first is not None:
            line["first_word_s"] = round(self.first, 2)
        line["total_s"] = round(seconds, 2)
        try:
            _append(_path, json.dumps(line, ensure_ascii=False) + "\n")
        except OSError as exc:  # a full disk is no reason to lose the answer
            logger.debug("usage not written: {}", exc)


def _model(asked: str, answered: str | None) -> str:
    """The model that answered. The names of the own address (``chat:<chat>``) are not models
    and say which chat it was."""
    for name in (answered or "", asked):
        if name and name not in ("chat", "background") and not name.startswith(("chat:", "call:")):
            # a local server may answer with the path of its file
            return name.replace("\\", "/").rsplit("/", 1)[-1] if name[0] in "/\\" else name[:120]
    return "unknown"


def tokens(usage: dict[str, Any]) -> dict[str, int]:
    """``in``, ``cached`` and ``out``, as far as the provider reports them. A cache it does not
    speak of is left out, which is not the same as nothing cached."""

    def number(*names: str) -> int | None:
        return next((int(v) for n in names if isinstance(v := usage.get(n), int | float)), None)

    details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    if cached is None:
        cached = number("cached_tokens", "prompt_cache_hit_tokens")
    found = {
        "in": number("prompt_tokens", "input_tokens"),
        "cached": int(cached) if isinstance(cached, int | float) else None,
        "out": number("completion_tokens", "output_tokens"),
    }
    return {k: v for k, v in found.items() if v is not None}


def _append(path: Path, line: str) -> None:
    with _lock:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            size = fh.tell()
        if size > MAX_BYTES:
            kept = path.read_bytes()[-MAX_BYTES // 2 :]
            short = path.with_suffix(".tmp")
            short.write_bytes(kept[kept.find(b"\n") + 1 :])
            os.replace(short, path)


def read(path: Path, days: float = 0) -> list[dict[str, Any]]:
    """The lines of the last ``days``; of all there are with 0."""
    since = (datetime.now(UTC) - timedelta(days=days)).isoformat() if days else ""
    out = []
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(line, dict) and str(line.get("ts", "")) >= since:
                    out.append(line)
    except FileNotFoundError:
        pass
    return out


def summary(lines: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """One entry per model and kind, the most used first. The share from the cache counts only
    the calls whose provider spoke of a cache; the times are medians."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for line in lines:
        key = (str(line.get("model", "unknown")), str(line.get("kind", "background")))
        groups.setdefault(key, []).append(line)
    out = []
    for (model, kind), calls in groups.items():
        told = [c for c in calls if "cached" in c and c.get("in")]
        read_in = sum(c["in"] for c in told)
        entry: dict[str, Any] = {
            "model": model,
            "kind": kind,
            "calls": len(calls),
            "in": sum(c.get("in", 0) for c in calls),
            "out": sum(c.get("out", 0) for c in calls),
            "cached_percent": round(100 * sum(c["cached"] for c in told) / read_in)
            if read_in
            else None,
        }
        for field in ("first_word_s", "total_s"):
            values = [c[field] for c in calls if field in c]
            entry[field] = round(statistics.median(values), 1) if values else None
        out.append(entry)
    return sorted(out, key=lambda e: (-e["in"], e["model"], e["kind"]))


__all__ = ["FILE", "KINDS", "MAX_BYTES", "Measured", "keep_in", "read", "summary", "tokens"]

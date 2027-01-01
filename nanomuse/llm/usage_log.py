"""What the model calls cost: tokens, the share read from the provider's cache, and time.

One line of numbers per call in ``<data_dir>/usage.jsonl``, read by ``nanomuse usage`` and the
page *Models*. It holds the model, what the call was for (:data:`KINDS`) and its number within the
turn, how often it was asked again, whose place the model took, and the reason in one word when
nobody answered; no text, no title and nothing that names a chat. It stays on this computer. The
file is kept under :data:`MAX_BYTES`: the oldest lines go first.
"""

from __future__ import annotations

import functools
import json
import os
import statistics
import threading
import time
from collections import Counter
from collections.abc import Callable, Coroutine, Iterable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

from nanomuse.llm import session
from nanomuse.logger import logger

FILE = "usage.jsonl"
MAX_BYTES = 4_000_000
#: what a call was for; ``background`` is every call that is not a step of a turn or a screen
KINDS = ("chat", "call", "routine", "feed", "goal", "device", "screen", "background")
_KIND_OF_RUN = {"person": "chat", "schedule": "routine", "hub": "device"}

_path: Path | None = None
_lock = threading.Lock()
#: the call being made in this context, until its line is written
_open: ContextVar[Measured | None] = ContextVar("nanomuse_measured", default=None)
P = ParamSpec("P")
T = TypeVar("T")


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
    """One model call from its start; :meth:`done` writes the line, or :meth:`failed`."""

    def __init__(self, step: int) -> None:
        self.step = step
        self.kind = _kind()
        self.started = time.monotonic()
        self.first: float | None = None
        self.retries = 0
        _open.set(self)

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
        stood = session.stepped_in()
        instead = {"instead": _model(stood[1], None)} if stood is not None else {}
        self._write(_model(asked, answered), {**tokens(usage or {}), **instead})

    def failed(self, asked: str, exc: BaseException) -> None:
        """Nobody answered. The own address names the model it asked."""
        from nanomuse.server.failures import reason_of

        answer = getattr(exc, "response", None)
        named = session.asked_model(getattr(answer, "headers", None))
        self._write(_model(asked, named), {"error": reason_of(exc)})

    def _write(self, model: str, facts: dict[str, Any]) -> None:
        _open.set(None)
        seconds = time.monotonic() - self.started
        if _path is None:
            return
        line: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "model": model,
            "kind": self.kind,
        }
        if self.step:
            line["step"] = self.step
        line.update(facts)
        if self.retries:
            line["retries"] = self.retries
        if self.first is not None:
            line["first_word_s"] = round(self.first, 2)
        line["total_s"] = round(seconds, 2)
        try:
            _append(_path, json.dumps(line, ensure_ascii=False) + "\n")
        except OSError as exc:  # a full disk is no reason to lose the answer
            logger.debug("usage not written: {}", exc)


def again() -> None:
    """The call being made is asked once more, because the last try failed."""
    if (call := _open.get()) is not None:
        call.retries += 1


def counted(ask: Callable[P, Coroutine[Any, Any, T]]) -> Callable[P, Coroutine[Any, Any, T]]:
    """Around a client's ``ask``: a call that ends in an error is written down too. One that was
    broken off is none, and neither is finding out that a model takes no tools."""

    @functools.wraps(ask)
    async def asked(*args: P.args, **kwargs: P.kwargs) -> T:
        from nanomuse.llm.base import ToolsUnsupported

        _open.set(None)
        try:
            return await ask(*args, **kwargs)
        except ToolsUnsupported:
            raise
        except Exception as exc:
            if (call := _open.get()) is not None:
                call.failed(str(args[0].settings.model), exc)  # type: ignore[attr-defined]
            raise

    return asked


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
    """One entry per model and kind, the most used first."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for line in lines:
        key = (str(line.get("model", "unknown")), str(line.get("kind", "background")))
        groups.setdefault(key, []).append(line)
    out = []
    for (model, kind), calls in groups.items():
        out.append({"model": model, "kind": kind, **together(calls)})
    return sorted(out, key=lambda e: (-e["in"], e["model"], e["kind"]))


def together(calls: list[dict[str, Any]]) -> dict[str, Any]:
    """The numbers of these calls as one. ``calls`` counts the answered ones, ``errors`` the others
    by their reason, and ``instead`` the answers given in another model's place. The share from the
    cache counts only the calls whose provider spoke of a cache; the times are medians."""
    answered = [c for c in calls if "error" not in c]
    told = [c for c in answered if "cached" in c and c.get("in")]
    read_in = sum(c["in"] for c in told)
    entry: dict[str, Any] = {
        "calls": len(answered),
        "in": sum(c.get("in", 0) for c in answered),
        "out": sum(c.get("out", 0) for c in answered),
        "cached_percent": round(100 * sum(c["cached"] for c in told) / read_in)
        if read_in
        else None,
    }
    for field in ("first_word_s", "total_s"):
        values = [c[field] for c in answered if field in c]
        entry[field] = round(statistics.median(values), 1) if values else None
    entry["retries"] = sum(c.get("retries", 0) for c in calls)
    entry["errors"] = dict(Counter(str(c["error"]) for c in calls if "error" in c).most_common())
    entry["instead"] = dict(
        Counter(str(c["instead"]) for c in calls if "instead" in c).most_common()
    )
    return entry


def overview(path: Path) -> dict[str, Any]:
    """For the page *Models*: today since midnight and the last seven days, all in one and by model
    and kind."""
    week = read(path, 7)
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    since = midnight.astimezone(UTC).isoformat()
    today = [line for line in week if line["ts"] >= since]
    return {
        name: {"all": together(lines), "each": summary(lines)}
        for name, lines in (("today", today), ("week", week))
    }


__all__ = [
    "FILE",
    "KINDS",
    "MAX_BYTES",
    "Measured",
    "again",
    "counted",
    "keep_in",
    "overview",
    "read",
    "summary",
    "together",
    "tokens",
]

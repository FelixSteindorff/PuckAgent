"""What the person said yes or no to.

An answer holds for the task under way and one kind of step (:mod:`nanomuse.permissions`); it is
kept in memory and nowhere else. The kinds that are asked about every time are not kept at all.

Earlier versions also kept standing permissions ("always for example.com"). They are retired at
the first start: Puck asks again rather than go by an answer nobody can see any more. One sort
stays, because it is about a device and not about a step: another computer or phone of the same
account that may use this one without asking. No new ones are made; the page lists what is left
and takes it back.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nanomuse.logger import logger
from nanomuse.permissions import Kind
from nanomuse.schema import STEP_KEY

#: another device of the account operating this computer; the target is its id
REMOTE_CONTROL = "remote_control"
#: how many tasks' answers are remembered
KEEP_TASKS = 200


@dataclass
class Grant:
    key: str
    tool: str
    target: str | None
    scope: str
    granted_at: float

    def to_dict(self) -> dict[str, Any]:
        at = datetime.fromtimestamp(self.granted_at, UTC).isoformat(timespec="seconds")
        return {**asdict(self), "granted_at": at, "expires_at": None}


def grant_key(tool: str, target: str | None) -> str:
    return f"{tool}:{target}" if target else tool


def wire_grant_target(tool: str, target: str | None, args: dict[str, Any]) -> dict[str, Any]:
    """A bounded, stable identity for a relayed approval.

    ``resource`` is the Sentinel target the local grant would cover. ``action`` fingerprints
    the complete canonical arguments, excluding the human-facing ``step`` label, so two calls
    with the same preview prefix remain distinct without putting their full arguments on the
    wire or in another device's grant store.
    """
    canonical = json.dumps(
        {name: value for name, value in args.items() if name != STEP_KEY},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    digest = hashlib.sha256(f"{tool}\0{canonical}".encode()).hexdigest()
    return {
        "version": 1,
        "tool": tool,
        "resource": target or "",
        "action": f"sha256:{digest}",
    }


def normalize_wire_grant_target(value: Any) -> dict[str, Any] | None:
    """The supported wire shape, or ``None`` for a legacy or malformed event."""
    if not isinstance(value, dict) or value.get("version") != 1:
        return None
    tool, resource, action = value.get("tool"), value.get("resource"), value.get("action")
    if not isinstance(tool, str) or not tool.strip() or len(tool) > 200:
        return None
    if not isinstance(resource, str) or len(resource) > 4096:
        return None
    if (
        not isinstance(action, str)
        or len(action) != 71
        or not action.startswith("sha256:")
        or any(ch not in "0123456789abcdef" for ch in action[7:])
    ):
        return None
    return {"version": 1, "tool": tool.strip(), "resource": resource, "action": action}


class GrantStore:
    def __init__(self, path: Path | None = None):
        self.path = path
        self._grants: list[Grant] = []
        self._answers: OrderedDict[str, dict[tuple[Kind, str], bool]] = OrderedDict()
        #: how many standing permissions of an earlier version were retired at this start
        self.retired = 0
        self._load()

    # ------------------------------------------------------------------ this task
    def answer(self, task: str, kind: Kind, place: str, yes: bool) -> None:
        answers = self._answers.setdefault(task, {})
        self._answers.move_to_end(task)
        answers[(kind, place)] = yes
        while len(self._answers) > KEEP_TASKS:
            self._answers.popitem(last=False)

    def answered(self, task: str, kind: Kind, place: str = "") -> bool | None:
        """Yes, no, or None where nobody was asked in this task."""
        return self._answers.get(task, {}).get((kind, place))

    def ask_again(self, task: str) -> None:
        """The person wrote something new: a no may have become a yes, so it is asked anew."""
        answers = self._answers.get(task)
        if answers:
            self._answers[task] = {key: yes for key, yes in answers.items() if yes}

    def carry_over(self, task: str, new: str) -> None:
        """A part of ``task`` goes on by itself, and its answers hold there too."""
        for (kind, place), yes in dict(self._answers.get(task, {})).items():
            self.answer(new, kind, place, yes)

    # ------------------------------------------------------------------ devices, from before
    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        items = data.get("grants", []) if isinstance(data, dict) else data
        for item in items if isinstance(items, list) else []:
            target = item.get("target") if isinstance(item, dict) else None
            if (
                isinstance(item, dict)
                and item.get("tool") == REMOTE_CONTROL
                and item.get("scope") == "always"
                and target
            ):
                try:
                    at = float(item.get("granted_at") or time.time())
                except (TypeError, ValueError):
                    at = time.time()
                key = grant_key(REMOTE_CONTROL, str(target))
                self._grants.append(Grant(key, REMOTE_CONTROL, str(target), "always", at))
            else:
                self.retired += 1
        if self.retired:
            try:
                self.path.replace(self.path.with_suffix(".old.json"))
                self._save()
            except OSError as exc:
                logger.warning("could not put the earlier standing permissions aside: {}", exc)
            logger.info("{} standing permissions of an earlier version retired", self.retired)

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        rows = [asdict(g) for g in self._grants]
        self.path.write_text(json.dumps({"version": 2, "grants": rows}, indent=1), "utf-8")

    def match(self, key: str) -> Grant | None:
        return next((g for g in self._grants if g.key == key), None)

    def active(self) -> list[Grant]:
        return list(self._grants)

    def revoke(self, key: str) -> bool:
        before = len(self._grants)
        self._grants = [g for g in self._grants if g.key != key]
        if len(self._grants) != before:
            self._save()
            return True
        return False

    def clear(self) -> None:
        self._grants.clear()
        self._answers.clear()
        self._save()


__all__ = [
    "REMOTE_CONTROL",
    "Grant",
    "GrantStore",
    "grant_key",
    "normalize_wire_grant_target",
    "wire_grant_target",
]

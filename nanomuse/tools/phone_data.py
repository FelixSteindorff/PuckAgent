"""``phone_data``: one thing of the user's iPhone at a time, asked straight from this computer.

The phone answers a ``phone.tool`` call (docs/hub.md) with its own photo library, location,
Health, HomeKit, calendar and so on. Nothing thinks there and no Linux system starts: the app
runs the one command, behind the permissions the person gave it on the phone, and sends back
what it printed and the file it exported.

Where the person is goes sealed past the relay, and so does everything a closed phone is asked:
it fetches such a question itself (:mod:`nanomuse.phone_questions`).

Risk is judged here, before anything is sent. Looking is safe but private; a new entry is
moderate; what deletes, operates the home or cannot be told is sensitive.
"""

from __future__ import annotations

import base64
import re
import shlex
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ConfigDict

from nanomuse.hub import actions
from nanomuse.hub.client import HubError
from nanomuse.permissions import Kind
from nanomuse.phone_events import PLACES, SOURCES, PhoneEvents, render
from nanomuse.phone_questions import PhoneQuestions
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.sentinel.gate import current_task
from nanomuse.sources import phone_part
from nanomuse.tools.base import CallAssessment
from nanomuse.tools.devices import _DeviceTool, _slug
from nanomuse.workspace import read_inside, write_inside

if TYPE_CHECKING:
    from nanomuse.hub.service import HubService

ACTION = "phone.tool"
#: the phone fetches what it is asked, sealed
LOOK = "phone.look"
CALL_TIMEOUT_S = 150.0
#: an open Puck says at once that it heard; after this long iOS has put it to sleep, though the
#: relay may take it for connected for more than a minute yet
THERE_S = 6.0
MAX_OUTPUT = 60_000

# what each part of the phone can be asked: (looking, adding or changing). Any other word is
# sent as well, after a question to the person.
AREAS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "photos": (
        ("list", "near", "albums", "album", "stats", "export"),
        ("import", "create-album", "add-to-album", "favorite"),
    ),
    "location": (
        ("current", "history", "places", "geocode", "forward"),
        ("remember", "forget-place"),
    ),
    "movement": (("current",), ()),
    "health": (
        (
            "history",
            *("steps", "basal-energy", "heart-rate", "resting-heart-rate", "vo2-max", "sleep"),
            *("workouts", "cadence", "elevation", "weight", "blood-oxygen", "blood-glucose"),
            *("hrv", "nutrition", "summary", "characteristic", "ecg", "audiogram", "vision-rx"),
            *("assessment", "state-of-mind", "types", "batch"),
        ),
        ("log", "log-blood-pressure"),
    ),
    "homekit": (("list", "search", "get", "scenes"), ()),
    "calendar": (
        ("list", "reminders", "freebusy", "calendars"),
        ("create", "update", "remind", "update-reminder", "complete-reminder"),
    ),
    "reminders": (("list",), ("create", "update", "complete")),
    "weather": (("current", "hourly", "minute", "daily", "alerts", "report"), ()),
    "maps": (("search", "route", "eta"), ()),
    "clipboard": (("get", "status"), ("set",)),
    "shortcuts": (("list",), ()),
    "alarm": (("list",), ("set", "timer")),
    "notification": (("pending", "delivered", "settings"), ("schedule",)),
    "device": (("info", "battery", "storage"), ()),
}
#: where the person is: never readable for the relay, whether Puck is open there or not
SEALED = ("location", "movement")
#: what a closed phone can be asked: that, and a look at these
CLOSED = (*SEALED, "health", "calendar", "reminders", "device")
#: a lock, a gate or an alarm by its name or its characteristic
_OPENS = re.compile(
    r"lock|door|gate|garage|alarm|security|schloss|schlösser|tür|tor\b|门|門|锁|鎖|鍵|ドア|警報|警报",
    re.IGNORECASE,
)
# what an area does when it is named without a word
DEFAULTS = {
    "shortcuts": "list",
    "location": "current",
    "weather": "current",
    "clipboard": "get",
    "device": "info",
    "movement": "current",
}


#: the areas that are answered here, from what the phone told
_KEPT = {area: source for source, area in SOURCES.items()}


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _verb(area: str, words: list[str]) -> str:
    """The word the phone will act on, read the way its commands read it: the first that is
    not an option. A leading option leaves it open what follows, so that is not guessed."""
    if not words:
        return DEFAULTS.get(area, "")
    if words[0].startswith("-"):
        return "help" if set(words) & {"--help", "-h"} else ""
    return words[0]


class PhoneData(_DeviceTool):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    name: str = "phone_data"
    description: str = (
        "Ask the user's iPhone for its own data, or change it there: photos, location, movement, health, "
        "HomeKit, calendar, reminders, weather, maps, clipboard, alarms, Puck's own notifications "
        "there (not those of other apps), device. "
        "One `area` and one `command` per call; the answer is JSON. `command` is a word and "
        "options, for example: photos `list --days 7 --limit 10`, then "
        "`export --id <id> --size medium` to look at one (medium is enough to see it, original "
        "is the file itself); location `current`, `history --days 2` (the places it came to and left, kept here), "
        "`places` (those with a name), `remember --name <n>` (the place the iPhone is at now gets "
        "that name; a routine can wait for it), `forget-place --name <n>`; movement `current` "
        "(walking, driving, still); health `history --days 7` (each night and workout in a few words, kept here), `steps --days 7`, `batch --types "
        "steps,sleep,heart-rate --days 7`, `types`; homekit `list`, `set --name <accessory> "
        "--characteristic power --value 1`, `trigger --name <scene>`; calendar `list --days 7`, "
        "`create --title <t> --start <iso> --end <iso>`; reminders `create --title <t> --due "
        "<iso>`; weather `report`; maps `search --query <q> --lat <n> --lon <n>`. "
        "`--help` lists every option of an area. Works while Puck is open on the iPhone; closed, "
        "it can be woken for location, movement and a look at health, calendar, reminders and "
        "device, which iOS does not always allow. "
        "shortcuts `list --days 7 --limit 20` is what shortcuts there have told Puck; it is kept "
        "here. That and the `history` of location and health work at any time."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "area": {"type": "string", "enum": list(AREAS)},
            "command": {"type": "string", "description": "a word and its options"},
            "file": {
                "type": "string",
                "description": "photos `import` only: the picture or video, a workspace path",
            },
            "device": {"type": "string", "description": "only with more than one iPhone: its name"},
        },
        "required": ["area", "command"],
    }
    risk: RiskLevel = RiskLevel.SENSITIVE
    reads_private_data: bool = True
    workspace: Path
    # told what the phone said of where it is; the weather keeps the town of it, nothing finer
    on_location: Callable[[str], None] | None = None
    #: what the phone told earlier, kept here
    events: PhoneEvents | None = None
    questions: PhoneQuestions | None = None

    def source_of(self, args: dict[str, Any]) -> str:
        return phone_part(str(args.get("area") or ""))

    def source_parts(self) -> dict[str, str]:
        return {area: part for area in AREAS if (part := phone_part(area))}

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        area = str(args.get("area") or "")
        words = _words(str(args.get("command") or ""))
        verb = _verb(area, words)
        looking, changing = AREAS.get(area, ((), ()))
        if verb in looking or verb == "help":
            risk = RiskLevel.SAFE
        elif verb in changing:
            risk = RiskLevel.MODERATE
        else:
            risk = RiskLevel.SENSITIVE
        said = " ".join(words)[:160]
        kind = {RiskLevel.SAFE: Kind.READ, RiskLevel.MODERATE: Kind.CHANGE}.get(risk)
        if kind is None and verb.startswith(("delete", "remove")):
            kind = Kind.DESTROY
        elif kind is None and area == "homekit":
            # a lamp is a lamp; what opens the house is asked about every time
            kind = Kind.DESTROY if _OPENS.search(said) else Kind.REPLACE
        return CallAssessment(
            risk=risk,
            kind=kind,
            # one event, reminder or notification less is asked about like before
            loses=verb.startswith(("delete", "remove")) and area in ("contacts", "photos"),
            reads_private_data=verb != "help" and area not in ("weather", "maps", "device"),
            target=f"{area} {verb}".strip(),
            summary=f"on the iPhone: {area} {said}".strip(),
        )

    def _phone(self, query: str) -> dict[str, Any]:
        """The iPhone that is meant and there. A phone is on the hub only while Puck is open."""
        hub: HubService = self.hub
        if not hub.client or not hub.client.connected.is_set():
            raise HubError("not_connected", "this computer is not connected to the hub")
        if query:
            named = hub.find(query)
            phones = [named] if named else []
        else:
            phones = [d for d in hub.others() if d.get("kind") == "phone"]
        able = [d for d in phones if d.get("online") and ACTION in (d.get("actions") or [])]
        if len(able) == 1:
            return able[0]
        if able:
            names = ", ".join(str(d.get("name")) for d in able)
            raise HubError("which_device", f"more than one iPhone is there, name one: {names}")
        if any(d.get("online") and d.get("actions") for d in phones):
            raise HubError(
                "unsupported",
                f"{phones[0].get('name')} does not share its data this way; Puck there may be "
                "an older version",
            )
        raise HubError(
            "phone_closed",
            "Puck is closed on the iPhone, so its data cannot be read right now. Tell the user "
            "to open Puck on the iPhone and ask again",
        )

    def _upload(self, area: str, words: list[str], path: str) -> dict[str, Any]:
        if area != "photos" or _verb(area, words) not in ("import", "save"):
            raise HubError("usage", "`file` goes with photos `import` only")
        root = self.workspace.resolve()
        local = (root / path).resolve()
        if not local.is_relative_to(root) or not local.is_file():
            raise HubError("no_file", f"{path} is not a file in the workspace")
        if local.stat().st_size > actions.FILE_LIMIT:
            raise HubError("too_large", f"{local.name} is over {actions.FILE_LIMIT} bytes")
        return {"name": local.name, "data": base64.b64encode(read_inside(root, local)).decode()}

    async def _run(
        self, area: str = "", command: str = "", file: str = "", device: str = "", **_: Any
    ) -> ToolResult:
        if area not in AREAS:
            return ToolResult.fail(f"area is one of: {', '.join(AREAS)}")
        words = _words(command)
        if area == "shortcuts" or (area in _KEPT and _verb(area, words) == "history"):
            return self._earlier(_KEPT[area], area, words)
        call: dict[str, Any] = {"area": area, "args": words}
        if file:
            call["file"] = self._upload(area, words, file)
        try:
            phone = self._phone(device.strip())
        except HubError as exc:
            if exc.code != "phone_closed":
                raise
            return await self._wake(area, words, device.strip(), exc)
        if self.questions and LOOK in (phone.get("actions") or []):
            looking = area in CLOSED and _verb(area, words) in AREAS[area][0]
            try:
                if area in SEALED:
                    return await self._look(area, words, phone)
                if looking:
                    await self._call(phone, LOOK, {}, timeout=THERE_S)
            except HubError as exc:
                if exc.code not in ("timeout", "device_offline"):
                    raise
                name = str(phone.get("name") or "")
                gone = HubError("phone_closed", f"{name} does not answer: Puck sleeps there")
                return await self._wake(area, words, name, gone)
        try:
            r = await self._call(phone, ACTION, call, timeout=CALL_TIMEOUT_S)
        except HubError as exc:
            if exc.code == "device_offline":
                raise HubError(
                    "phone_closed",
                    f"{phone.get('name')} is gone: Puck was closed there before it answered. "
                    "If this was to change something, look first whether it happened",
                ) from None
            raise
        return self._said(area, words, str(phone.get("name") or "phone"), r)

    async def _look(self, area: str, words: list[str], phone: dict[str, Any]) -> ToolResult:
        """Puck is open there: it is told over the hub, and fetches the question itself."""
        assert self.questions is not None

        async def look() -> None:
            await self._call(phone, LOOK, {}, timeout=THERE_S)

        said = await self.questions.ask(area, words, str(phone["id"]), look, CALL_TIMEOUT_S)
        if said is None:
            raise HubError("no_answer", f"{phone.get('name')} did not answer in time")
        return self._said(area, words, str(phone.get("name") or "phone"), said)

    async def _wake(self, area: str, words: list[str], device: str, closed: HubError) -> ToolResult:
        """Puck is closed there: a silent push, and half a minute for the answer."""
        questions = self.questions
        looking = _verb(area, words) in AREAS[area][0]
        if area not in CLOSED or not (looking or area in SEALED):
            raise closed
        named = self.hub.find(device) if device else None
        phones = [named] if named else self.hub.others()
        if not any(LOOK in (d.get("actions") or []) for d in phones if d.get("kind") == "phone"):
            raise closed
        why = "iOS decides whether it wakes Puck, and did not in time"
        if questions is None or questions.wake is None:
            raise closed
        task = current_task()
        if not questions.allowed(task is not None and task.run == "person"):
            why = "it was woken twice in the last hour already without the user asking for it"
        else:
            told = 1

            async def look() -> None:
                nonlocal told
                told = await questions.wake() if questions.wake else 0
                if not told:
                    raise HubError("phone_closed", "")

            try:
                said = await questions.ask(area, words, str(named["id"]) if named else "", look)
            except HubError:
                said = None
            if said is not None:
                return self._said(area, words, str(said.get("device") or "phone"), said)
            if not told:
                why = "it cannot be woken: notifications from Puck are off there"
        raise HubError(
            "phone_closed",
            f"Puck is closed on the iPhone, and there is no answer: {why}. "
            + self._last(area)
            + "Say so; opening Puck on the iPhone and asking again always works",
        )

    def _last(self, area: str) -> str:
        """What is known from before, with its time."""
        source = PLACES if area in SEALED else _KEPT.get(area)
        if source is None or self.events is None:
            return ""
        found = self.events.list(source, limit=1)
        return f"Last known, at {found[0].render()}. " if found else ""

    def _said(self, area: str, words: list[str], name: str, r: dict[str, Any]) -> ToolResult:
        output = str(r.get("output") or "").strip()
        if area == "location" and _verb(area, words) == "current" and r.get("ok") is not False:
            if self.on_location is not None:
                self.on_location(output)
        if len(output) > MAX_OUTPUT:
            output = output[:MAX_OUTPUT] + "\n… (cut; ask for fewer with --limit)"
        saved, images = self._save(name, r.get("files"))
        if saved:
            output += ("\n" if output else "") + "saved to: " + ", ".join(saved)
        if r.get("ok") is False:
            return ToolResult(output=output, error=str(r.get("error") or "the iPhone refused"))
        return ToolResult(output=output or "done", images=images or None)

    def _earlier(self, source: str, area: str, words: list[str]) -> ToolResult:
        """What is kept here of what the phone told. No phone is asked."""
        if _verb(area, words) not in ("list", "history") or self.events is None:
            return ToolResult.fail(f"{area} knows `list --days <n> --limit <n>` only")

        def number(name: str, usual: int, most: int) -> int:
            at = words.index(name) + 1 if name in words else len(words)
            said = words[at] if at < len(words) else ""
            return min(most, max(1, int(said))) if said.isdigit() else usual

        since = time.time() - number("--days", 7, 3650) * 86_400
        found = self.events.list(source, since, limit=number("--limit", 20, 200))
        return ToolResult(output=render(found) or "nothing in that time")

    def _save(self, name: str, files: Any) -> tuple[list[str], list[str]]:
        root = self.workspace.resolve()
        folder = root / "from-devices" / _slug(name)
        saved, images = [], []
        for f in files if isinstance(files, list) else []:
            if not isinstance(f, dict):
                continue
            plain = re.sub(r"[^\w.-]+", "_", str(f.get("name") or "")).strip("._") or "file"
            try:
                data = base64.b64decode(str(f.get("data") or ""), validate=True)
                folder.mkdir(parents=True, exist_ok=True)
                dest, n = folder / plain, 1
                while dest.exists() and read_inside(root, dest) != data:
                    dest = folder / f"{Path(plain).stem}-{n}{Path(plain).suffix}"
                    n += 1
                write_inside(root, dest, data)
            except (ValueError, OSError):
                continue
            saved.append(dest.relative_to(root).as_posix())
            if str(f.get("mime") or "").startswith("image/"):
                images.append(str(dest))
        return saved, images


__all__ = ["ACTION", "AREAS", "PhoneData"]

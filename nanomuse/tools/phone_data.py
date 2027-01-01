"""``phone_data``: one thing of the user's iPhone at a time, asked straight from this computer.

The phone answers a ``phone.tool`` call (docs/hub.md) with its own photo library, location,
Health, HomeKit, calendar and so on. Nothing thinks there and no Linux system starts: the app
runs the one command, behind the permissions the person gave it on the phone, and sends back
what it printed and the file it exported.

Risk is judged here, before anything is sent. Looking is safe but private; a new entry is
moderate; what deletes, operates the home or cannot be told is sensitive.
"""

from __future__ import annotations

import base64
import re
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ConfigDict

from nanomuse.hub import actions
from nanomuse.hub.client import HubError
from nanomuse.permissions import Kind
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools.base import CallAssessment
from nanomuse.tools.devices import _DeviceTool, _slug
from nanomuse.workspace import read_inside, write_inside

if TYPE_CHECKING:
    from nanomuse.hub.service import HubService

ACTION = "phone.tool"
CALL_TIMEOUT_S = 150.0
MAX_OUTPUT = 60_000

# what each part of the phone can be asked: (looking, adding or changing). Any other word is
# sent as well, after a question to the person.
AREAS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "photos": (
        ("list", "near", "albums", "album", "stats", "export"),
        ("import", "create-album", "add-to-album", "favorite"),
    ),
    "location": (("current", "geocode", "forward"), ()),
    "health": (
        (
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
    "alarm": (("list",), ("set", "timer")),
    "notification": (("pending", "delivered", "settings"), ("schedule",)),
    "device": (("info", "battery", "storage"), ()),
}
#: a lock, a gate or an alarm by its name or its characteristic
_OPENS = re.compile(
    r"lock|door|gate|garage|alarm|security|schloss|schlösser|tür|tor\b|门|門|锁|鎖|鍵|ドア|警報|警报",
    re.IGNORECASE,
)
# what an area does when it is named without a word
DEFAULTS = {"location": "current", "weather": "current", "clipboard": "get", "device": "info"}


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
        "Ask the user's iPhone for its own data, or change it there: photos, location, health, "
        "HomeKit, calendar, reminders, weather, maps, clipboard, alarms, Puck's own notifications "
        "there (not those of other apps), device. "
        "One `area` and one `command` per call; the answer is JSON. `command` is a word and "
        "options, for example: photos `list --days 7 --limit 10`, then "
        "`export --id <id> --size medium` to look at one (medium is enough to see it, original "
        "is the file itself); location `current`; health `steps --days 7`, `batch --types "
        "steps,sleep,heart-rate --days 7`, `types`; homekit `list`, `set --name <accessory> "
        "--characteristic power --value 1`, `trigger --name <scene>`; calendar `list --days 7`, "
        "`create --title <t> --start <iso> --end <iso>`; reminders `create --title <t> --due "
        "<iso>`; weather `report`; maps `search --query <q> --lat <n> --lon <n>`. "
        "`--help` lists every option of an area. Works while Puck is open on the iPhone."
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
        if any(d.get("online") for d in phones):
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
        call: dict[str, Any] = {"area": area, "args": words}
        if file:
            call["file"] = self._upload(area, words, file)
        phone = self._phone(device.strip())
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
        output = str(r.get("output") or "").strip()
        if area == "location" and _verb(area, words) == "current" and r.get("ok") is not False:
            if self.on_location is not None:
                self.on_location(output)
        if len(output) > MAX_OUTPUT:
            output = output[:MAX_OUTPUT] + "\n… (cut; ask for fewer with --limit)"
        saved, images = self._save(str(phone.get("name") or "phone"), r.get("files"))
        if saved:
            output += ("\n" if output else "") + "saved to: " + ", ".join(saved)
        if r.get("ok") is False:
            return ToolResult(output=output, error=str(r.get("error") or "the iPhone refused"))
        return ToolResult(output=output or "done", images=images or None)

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

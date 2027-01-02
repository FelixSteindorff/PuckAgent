"""What Puck may read, and when: one answer for every source (docs/app.md, "What Puck uses").

A source is a mailbox, a calendar, a part of the iPhone, a connected service. For each of them, or
for a group of them, a person says: off, only on request, or automatic. Automatic is also for
routines, goals, the Feed and the reviews in the background. On request is a run a person started
in the chat or on a call, and what it reads stays in that conversation (``only_when_asked``). Off
is off, for writing and sending as well.

This is about reading. What is asked about before it is sent, bought or deleted stays as it is.
The gate asks here before every call, and so does everything that reads without a call.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from nanomuse import connector_access, connectors
from nanomuse.config import SOURCE_GROUPS, MCPServerSettings

if TYPE_CHECKING:
    from nanomuse.config import Settings
    from nanomuse.tools.base import BaseTool


class Reach(str, Enum):
    OFF = "off"
    ASKED = "on_request"
    AUTO = "automatic"


#: as a source's own answer: whatever its group says
AS_GROUP = "group"
GROUPS = SOURCE_GROUPS
DEFAULTS = {"messages": Reach.ASKED}
MAIL, CALENDAR, CONTACTS = "mail", "calendar", "contacts"
#: where the connectors page keeps each of them, in the settings and in app-settings.json
_SECTIONS = {MAIL: "email", CALENDAR: "calendar", CONTACTS: "contacts"}
#: the parts of an iPhone that hold something personal, and the areas of ``phone_data`` in each
PHONE = {
    "photos": ("photos",),
    "location": ("location",),
    "health": ("health",),
    "homekit": ("homekit",),
    "calendar": ("calendar", "reminders"),
    "clipboard": ("clipboard",),
    "shortcuts": ("shortcuts",),
    "movement": ("movement",),
}
_AREA = {area: f"phone.{part}" for part, areas in PHONE.items() for area in areas}
_CATALOGUE = {
    "gmail": "mail",
    "google-calendar": "calendar",
    "google-contacts": "calendar",
    "calcom": "calendar",
}
#: what the phone's own app offers a runtime that runs on it: Android, which has its own switches
_ON_THE_PHONE = "device"
_MESSAGES = "#messages"

#: what the model is told about a tool it may use only when a person asks
WHEN_ASKED = (
    "\n(Only when the person asks for it. What it returns stays in this conversation: do not "
    "save, post or hand on any of it unless they say so themselves.)"
)
SWITCHED_OFF = (
    "the person switched this source off under *Sources* in the settings; when they ask for it, "
    "tell them that"
)


@dataclass(frozen=True)
class Source:
    id: str
    group: str
    name: str = ""  # of a service; the apps have words for the others
    server: str = ""


def phone_part(area: str) -> str:
    return _AREA.get(area, "")


def server_source(server: str, messages: bool = False) -> str:
    return "" if server == _ON_THE_PHONE else f"mcp:{server}{_MESSAGES if messages else ''}"


def group_of(cfg: MCPServerSettings) -> str:
    row = connector_access.service_of(cfg)
    if row is None:
        return "other"
    if "auth" not in row and "service" not in row:
        return "home"
    return _CATALOGUE.get(row["id"], "other")


class Sources:
    def __init__(
        self,
        settings: Settings,
        tools: Callable[[], Iterable[BaseTool]] = tuple,
        readable: Callable[[str], bool] = lambda _value: True,
    ) -> None:
        self.settings = settings
        self._tools = tools
        #: whether a value from the settings has its secret (a mailbox that was disconnected has not)
        self._readable = readable
        #: whether anybody is in the address book
        self.people: Callable[[], bool] = lambda: False
        #: whether an iPhone of the account could be asked
        self.phone: Callable[[], bool] = lambda: False
        #: and whether it answers now: it does while Puck is open there
        self.phone_open: Callable[[], bool] = lambda: False
        #: how much there is of what the phone told earlier, which is read without asking it
        self.phone_kept: Callable[[], dict[str, int]] = lambda: {}

    # ------------------------------------------------------------------ which ones there are
    def connected(self, source: str) -> bool:
        c = self.settings.connectors
        if source == MAIL:
            return any(b.imap_host and self._readable(b.address) for b in (c.email, *c.email.more))
        if source == CALENDAR:
            return bool(c.calendar.feeds)
        if source == CONTACTS:
            return bool(c.contacts.sources) or self.people()
        return True

    def all(self) -> list[Source]:
        found = [Source(s, "mail" if s == MAIL else "calendar") for s in _SECTIONS]
        found = [s for s in found if self.connected(s.id)]
        if self.phone():
            found += [Source(f"phone.{part}", "phone") for part in PHONE]
        for cfg in self.settings.mcp.servers:
            name = connectors.called(cfg.name)
            found.append(Source(server_source(cfg.name), group_of(cfg), name, cfg.name))
            if cfg.name in self.messengers():
                found.append(Source(server_source(cfg.name, True), "messages", name, cfg.name))
        return found

    def messengers(self) -> dict[str, list[str]]:
        """The servers that speak for a messenger, and the tools of each that read messages: those
        there now, and what was seen of the others when they last were."""
        found = dict(self.settings.sources.messengers)
        live: dict[str, list[str]] = {}
        for tool in self._tools():
            if server := getattr(tool, "server", ""):
                names = live.setdefault(server, [])
                if getattr(tool, "messages", False):
                    found[server] = names
                    if not getattr(tool, "delivers", False):
                        names.append(str(getattr(tool, "original_name", "")))
        for server in live:
            if server in found and found[server] is not live[server]:
                del found[server]  # it has none any more
        return found

    def exceptions(self, server: str) -> list[str]:
        """The tools with a rule of their own in config.toml."""
        cfg = self._server(server)
        return sorted(
            name for name, p in (cfg.tools if cfg else {}).items() if p.only_when_asked is not None
        )

    def _server(self, name: str) -> MCPServerSettings | None:
        return next((m for m in self.settings.mcp.servers if m.name == name), None)

    # ------------------------------------------------------------------ what was chosen
    def group(self, group: str) -> Reach:
        return _group(self.settings.sources.groups, group)

    def own(self, source: str) -> Reach | None:
        """The source's own answer, None while it goes by its group. Without one, what was set
        before there were these three still counts."""
        said = self.settings.sources.own.get(source)
        if said is not None:
            return None if said == AS_GROUP else Reach(said)
        if source in _SECTIONS:
            section: Any = getattr(self.settings.connectors, _SECTIONS[source])
            on = section.enabled or (source == MAIL and any(b.enabled for b in section.more))
            return None if on or not self.connected(source) else Reach.OFF
        cfg = self._server(source.removeprefix("mcp:").removesuffix(_MESSAGES))
        return Reach.ASKED if cfg is not None and cfg.only_when_asked else None

    def reach(self, source: str) -> Reach:
        return self.own(source) or self.group(self._group_of(source))

    def _group_of(self, source: str) -> str:
        if source in _SECTIONS:
            return "mail" if source == MAIL else "calendar"
        if source.startswith("phone."):
            return "phone"
        if source.endswith(_MESSAGES):
            return "messages"
        cfg = self._server(source.removeprefix("mcp:"))
        return group_of(cfg) if cfg is not None else "other"

    def automatic(self, source: str) -> bool:
        """Whether it may be read with nobody asking."""
        return self.reach(source) is Reach.AUTO

    # ------------------------------------------------------------------ for a tool
    def of_tool(self, tool: BaseTool, args: dict[str, Any] | None = None) -> Reach | None:
        """None for a tool that reads no source."""
        source = tool.source_of(args or {})
        if not source:
            return None
        reach = self.reach(source)
        if reach is Reach.OFF or (own := getattr(tool, "asked_rule", None)) is None:
            return reach
        # config.toml says it for this one tool
        return Reach.ASKED if own else Reach.AUTO

    def stays(self, tool: BaseTool, args: dict[str, Any]) -> bool:
        """Whether what this call returns stays in its conversation."""
        return tool.only_when_asked or (
            self.of_tool(tool, args) is Reach.ASKED and not tool.delivering(args)
        )

    def note(self, tool: BaseTool) -> str | None:
        """What the model is told with the tool; None when it is not told of the tool at all."""
        parts = tool.source_parts()
        if parts:
            reached = {name: self.reach(source) for name, source in parts.items()}
            asked = [n for n, r in reached.items() if r is Reach.ASKED]
            off = [n for n, r in reached.items() if r is Reach.OFF]
            return (f"\nOnly when the person asks: {', '.join(asked)}." if asked else "") + (
                f"\nSwitched off: {', '.join(off)}." if off else ""
            )
        reach = self.of_tool(tool)
        if reach is Reach.OFF:
            return None
        asked_now = reach is Reach.ASKED and not tool.only_when_asked and not tool.delivering({})
        return WHEN_ASKED if asked_now else ""


def _group(groups: Mapping[str, str], group: str) -> Reach:
    return Reach(groups.get(group) or DEFAULTS.get(group, Reach.AUTO))


# ---------------------------------------------------------------------- the file, for 1.3.0
def for_older(data: dict[str, Any]) -> dict[str, Any]:
    """app-settings.json as it is written. 1.3.0 keeps the part about the sources and does not
    know it, so what is not automatic is also said in its words, as near as they come and never
    freer, for what was connected in the app. ``kept`` has what stood there."""
    chosen = data.get("sources") or {}
    if not chosen:
        return data
    own, groups = chosen.get("own") or {}, chosen.get("groups") or {}

    def reach(source: str, group: str) -> Reach:
        said = own.get(source)
        try:
            return Reach(said) if said and said != AS_GROUP else _group(groups, group)
        except ValueError:  # as it is read: a word nobody knows opens nothing
            return Reach.ASKED

    out, kept = deepcopy(data), {}
    for source, key in _SECTIONS.items():
        if reach(source, "mail" if source == MAIL else "calendar") is Reach.AUTO:
            continue
        section = out.setdefault(key, {})
        kept[key] = section.get("enabled")
        section["enabled"] = False
        for box in (section.get("more") or []) if source == MAIL else []:
            box["enabled"] = False
    for raw in (out.get("mcp") or {}).get("servers") or []:
        try:
            cfg = MCPServerSettings.model_validate(raw)
        except ValueError:
            continue
        if reach(server_source(cfg.name), group_of(cfg)) is not Reach.AUTO:
            kept.setdefault("servers", {})[cfg.name] = bool(raw.get("only_when_asked"))
            raw["only_when_asked"] = True
        reading = (chosen.get("messengers") or {}).get(cfg.name) or []
        if reading and reach(server_source(cfg.name, True), "messages") is not Reach.AUTO:
            policies = raw.setdefault("tools", {})
            for name in reading:
                if (policies.get(name) or {}).get("only_when_asked") is None:
                    policies[name] = {**(policies.get(name) or {}), "only_when_asked": True}
                    kept.setdefault("tools", {}).setdefault(cfg.name, []).append(name)
    if kept:
        out["sources"]["kept"] = kept
    return out


def from_older(data: dict[str, Any]) -> dict[str, Any]:
    """The reverse, as it is read."""
    kept = (data.get("sources") or {}).pop("kept", None)
    if not kept:
        return data
    for key in _SECTIONS.values():
        section = data.get(key)
        if key not in kept or not isinstance(section, dict):
            continue
        for box in section.get("more") or []:
            box.pop("enabled", None)
        if section.get("enabled") is False:  # else it was connected again meanwhile
            if kept[key] is None:
                del section["enabled"]
            else:
                section["enabled"] = kept[key]
        if not section:
            del data[key]
    for raw in (data.get("mcp") or {}).get("servers") or []:
        name = raw.get("name")
        if name in (kept.get("servers") or {}) and raw.get("only_when_asked"):
            raw["only_when_asked"] = kept["servers"][name]
        for tool in (kept.get("tools") or {}).get(name) or []:
            policy = (raw.get("tools") or {}).get(tool)
            if policy:
                policy["only_when_asked"] = None
    return data


__all__ = [
    "AS_GROUP",
    "CALENDAR",
    "CONTACTS",
    "GROUPS",
    "MAIL",
    "PHONE",
    "SWITCHED_OFF",
    "WHEN_ASKED",
    "Reach",
    "Source",
    "Sources",
    "for_older",
    "from_older",
    "group_of",
    "phone_part",
    "server_source",
]

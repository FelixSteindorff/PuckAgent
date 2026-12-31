"""The built-in skills that are off until somebody wants them.

They are for services in China. A new installation has them in *Skills*, switched off, and
they are not in the prompt. An installation from before 1.1.0 had them on: the first start
looks once at what was used there and leaves exactly those on. The answer is kept in
``app-settings.json`` (``skills.on``), so it is asked once and a later choice stands.
"""

from __future__ import annotations

import re
from pathlib import Path

from nanomuse.config import Settings, load_app_settings, save_app_settings
from nanomuse.logger import logger
from nanomuse.skills.library import OPTIONAL

_NAMES = "|".join(OPTIONAL)
#: Traces of a use in the audit log and the kept conversations: the `skills` tool reading one,
#: a message that began with its name, a call of its server's tools.
_USED = re.compile(
    (
        rf"skills use \\?'(?P<audit>{_NAMES})\\?'"
        rf"|invoked the skill `(?P<slash>{_NAMES})`"
        rf'|\\?"action\\?": ?\\?"use\\?", ?\\?"name\\?": ?\\?"(?P<call>{_NAMES})\\?"'
        rf'|\\?"name\\?": ?\\?"(?P<turned>{_NAMES})\\?", ?\\?"action\\?": ?\\?"use\\?"'
        r'|"(?P<server>amap|kuaidi100|12306)__'
    ).encode()
)
_SERVER = {server: skill for skill, servers in OPTIONAL.items() for server in servers}


def used(settings: Settings) -> set[str]:
    """The optional skills this installation has used or has set up."""
    found = {_SERVER[s.name] for s in settings.mcp.servers if s.name in _SERVER}
    files = [settings.audit_file]
    for folder in ("sessions", "threads"):
        files += sorted((settings.data_dir / folder).glob("*.json"))
    for file in files:
        if len(found) == len(OPTIONAL):
            break
        found |= _in(file)
    return found


def _in(file: Path) -> set[str]:
    found: set[str] = set()
    try:
        with file.open("rb") as lines:
            for line in lines:
                for m in _USED.finditer(line):
                    name = m[m.lastgroup or 0].decode()
                    found.add(_SERVER.get(name, name))
    except OSError as exc:
        logger.debug("{} was not read for the skills it used: {}", file.name, exc)
    return found


def settle(settings: Settings) -> None:
    """Decide once which optional skills are on here, and remember it."""
    data = load_app_settings(settings.data_dir)
    kept = data.get("skills")
    kept = kept if isinstance(kept, dict) else {}
    if isinstance(kept.get("on"), list):
        return
    if not settings.data_dir.is_dir():  # nothing was ever done here
        return
    on = sorted(used(settings))
    settings.skills.on = sorted(set(settings.skills.on) | set(on))
    data["skills"] = {"disabled": [], **kept, "on": on}
    try:
        save_app_settings(settings.data_dir, data)
    except OSError as exc:  # asked again at the next start
        logger.warning("which skills are on could not be kept: {}", exc)


__all__ = ["settle", "used"]

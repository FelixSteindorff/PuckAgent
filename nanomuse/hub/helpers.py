"""The server's side of a helper: a computer that carries out steps and does not think
(:mod:`nanomuse.helper`). It gets its key here, hears the level the person chose, and is given
the time a question at that computer takes. What it does and refuses it decides itself."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from nanomuse.cloud import CloudError, hub_url
from nanomuse.hub.client import HubError
from nanomuse.logger import logger
from nanomuse.permissions import MODES

if TYPE_CHECKING:
    from nanomuse.hub.service import HubService

#: the action only a helper announces: it is told the level
LEVEL = "level"
#: how much longer a call may take where the person may be asked first
QUESTION_S = 200.0
KEY_DAYS = 90
#: the steps a question may stand before
_ASKED = frozenset({"shell", "file.put", "file.get", "files", "open"})


def is_helper(device: dict[str, Any] | None) -> bool:
    return bool(device) and LEVEL in ((device or {}).get("actions") or [])


def refusal(device: dict[str, Any], action: str) -> str:
    """Why a device cannot do something, for the model to pass on; empty where it can, or where
    the device says nothing about itself."""
    offered = device.get("actions") or []
    name = device.get("name") or "that computer"
    if action in offered:
        return ""
    if not is_helper(device):
        if action == "task" and offered and device.get("kind") == "computer":
            return f"{name} takes no tasks from other devices"
        return ""
    if action == "task":
        return (
            f"no Puck runs on {name}, only a helper that carries out single steps. Do the job "
            "yourself with device_files, device_get, device_put, device_shell and device_open."
        )
    return f"the helper on {name} does not do that ({action})"


#: what a device announces, and the tool that uses it
_TOOLS = {
    "phone.tool": "phone_data",
    "phone.look": "phone_data",
    "shell": "device_shell",
    "files": "device_files",
    "file.get": "device_get",
    "file.put": "device_put",
    "open": "device_open",
    "screen": "device_screen",
    "notify": "device_notify",
    "task": "delegate",
}


def not_offered(device: dict[str, Any], action: str) -> str:
    """As :func:`refusal`, for the tools of the model: any device that says what it offers, and
    not this. It is told what works there instead."""
    offered = device.get("actions") or []
    if not offered or action in offered:
        return ""
    name = device.get("name") or "that device"
    why = refusal(device, action) or f"{name} does not offer this ({action})"
    able = [tool for known, tool in _TOOLS.items() if known in offered]
    return f"{why.rstrip('.')}. Nothing was done there. What works with {name}: " + (
        f"{', '.join(able)}." if able else "nothing of this kind."
    )


def _here_only(address: str) -> bool:
    return (urlsplit(address).hostname or "") in ("127.0.0.1", "localhost", "::1", "0.0.0.0")


class Helpers:
    def __init__(self, hub: HubService):
        self.hub = hub
        self._told: dict[str, str] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def level(self) -> str:
        return MODES[self.hub.settings.sentinel.mode].value

    def tell_level(self) -> None:
        """Tell each helper that is online the level, once for each connection and change."""
        client = self.hub.client
        if client is None or not client.connected.is_set():
            self._told.clear()
            return
        online = {str(d["id"]) for d in client.others() if d.get("online") and is_helper(d)}
        self._told = {k: v for k, v in self._told.items() if k in online}
        level = self.level
        for device in online:
            if self._told.get(device) != level:
                self._told[device] = level
                task = asyncio.get_running_loop().create_task(self._tell(device, level))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    async def _tell(self, device: str, level: str) -> None:
        try:
            await self.hub.call(device, LEVEL, {LEVEL: level}, timeout=30)
        except HubError as exc:
            logger.info("the level did not reach a helper: {}", exc.message)
            if self._told.get(device) == level:
                del self._told[device]  # with the next list of devices, again

    async def key(self, name: str) -> dict[str, Any]:
        """A key for one computer of the person that ends by itself, and what its helper needs
        to know: where the hub is, and which device may call it. The address is the one the
        relay names for the world: this server may reach it under a name of its own."""
        hub = self.hub
        if not hub.signed_in or not hub.settings.hub.enabled:
            raise CloudError(409, "no_hub", "This Puck server is not signed in to an account yet.")
        hub.cloud.api_key = hub._key()
        me = await hub.cloud.me()
        issued = await hub.cloud.session_key(name, KEY_DAYS * 86400)
        base = str(me.get("base_url") or "")
        if not base or (_here_only(base) and not _here_only(hub.cloud.base_url)):
            base = hub.cloud.base_url  # the relay was not told its own address
        return {
            "api_key": issued["api_key"],
            "expires_at": issued["expires_at"],
            "base_url": base,
            "hub": hub_url(base),
            "server": hub.device_id,
            "level": self.level,
        }

    def patience(self, device: str, action: str) -> float:
        return QUESTION_S if action in _ASKED and is_helper(self.hub.device(device)) else 0.0


__all__ = ["KEY_DAYS", "LEVEL", "Helpers", "is_helper", "not_offered", "refusal"]

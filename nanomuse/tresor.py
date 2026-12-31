"""The key to the guard in front of the password manager (tresor/README.md).

The guard hands out passwords, so a command the model runs must not get hold of this key: it
would go around the Sentinel. It comes from :mod:`nanomuse.launch` and stays in this process.
"""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass, field
from typing import Any

import httpx

from nanomuse.logger import logger

_PR_SET_DUMPABLE = 4
URL = "http://tresor:8788"


@dataclass(frozen=True)
class TresorKey:
    url: str
    token: str = field(repr=False)


_key: TresorKey | None = None


def _close_process() -> bool:
    """Close this process's memory to others of the same user. The programs it starts are not
    affected."""
    if sys.platform == "linux":
        try:
            return bool(ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) == 0)
        except (OSError, AttributeError):
            pass
    return False


def keep_key(token: str) -> None:
    global _key
    if not _close_process():
        logger.warning("tresor: not used, this system cannot keep its key from other programs")
        return
    _key = TresorKey(os.environ.get("NANOMUSE_TRESOR_URL", "").strip().rstrip("/") or URL, token)


def take_key() -> TresorKey | None:
    """The key, once. None without a guard."""
    global _key
    key, _key = _key, None
    return key


class TresorError(Exception):
    """``code`` is the guard's word for why not."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Tresor:
    """The guard's calls (tresor/puck_tresor/server.py)."""

    def __init__(self, key: TresorKey, transport: httpx.AsyncBaseTransport | None = None):
        self._key = key
        self._transport = transport

    async def call(self, name: str, **body: Any) -> dict[str, Any]:
        try:
            # opening the vault for the first time takes a while: it is fetched meanwhile
            async with httpx.AsyncClient(
                trust_env=False, timeout=120, transport=self._transport
            ) as client:
                answer = await client.post(
                    f"{self._key.url}/v1/{name}",
                    json=body,
                    headers={"Authorization": f"Bearer {self._key.token}"},
                )
            out = answer.json()
        except (httpx.HTTPError, ValueError):
            raise TresorError("unreachable") from None
        if not isinstance(out, dict):
            raise TresorError("unreachable")
        if answer.status_code != 200:
            raise TresorError(str(out.get("error") or "failed"))
        return out

    async def view(self) -> dict[str, Any]:
        """For the person's own device: whether something waits, and the key to seal for."""
        return {"available": True, **await self.call("status"), **await self.call("public")}

    async def person(self, sealed: dict[str, Any]) -> dict[str, Any]:
        """Passes on what the device sealed for the guard. Nobody here can read it."""
        return await self.call("person", **sealed)


def sealed_message(raw: Any) -> dict[str, Any]:
    """The four fields of a sealed message and nothing else."""
    if not isinstance(raw, dict):
        raise TresorError("unreadable")
    out: dict[str, Any] = {name: raw.get(name) for name in ("key", "nonce", "data")}
    if not all(isinstance(value, str) and len(value) < 60_000 for value in out.values()):
        raise TresorError("unreadable")
    return {**out, "pair": raw.get("pair") is True}


__all__ = ["Tresor", "TresorError", "TresorKey", "keep_key", "sealed_message", "take_key"]

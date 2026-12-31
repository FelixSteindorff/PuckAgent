"""Model providers shared by the account's devices (``/v1/me/providers``, Hub ``providers`` frames).

The phone and the desktop app already keep their own-key providers in step this way. This is
the same for the runtime: a provider entered on another device becomes an endpoint here
(:class:`nanomuse.server.endpoints.Endpoints`), one entered here reaches the others, and a
removal travels too.

A ChatGPT sign-in cannot be copied from device to device: its refresh token changes with every
use, so two holders would sign each other out. The runtime keeps the one sign-in, refreshes it
alone and offers it as an OpenAI-compatible provider at ``<share_url>/chatgpt/v1``, with a key
that opens nothing else. That needs ``[server] share_url`` (``NANOMUSE_SHARE_URL``), the address
the other devices reach this runtime at; without it the sign-in stays here.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import secrets
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from nanomuse.cloud import CloudError, model_url
from nanomuse.config import resolve_provider
from nanomuse.llm import catalogue
from nanomuse.llm.chatgpt import BUILTIN_MODELS
from nanomuse.logger import logger

if TYPE_CHECKING:
    from nanomuse.hub.service import HubService

PATH = "/v1/me/providers"
STATE_KEY = "provider_sync"
CHATGPT_SHARE_KEY = "CHATGPT_SHARE_KEY"
CHATGPT_LABEL = "ChatGPT (subscription)"
PUSH_DELAY_S = 1.0
#: vendors whose own protocol the runtime does not speak, and their OpenAI-compatible address
COMPATIBLE = {
    "api.anthropic.com": "https://api.anthropic.com/v1",
    "generativelanguage.googleapis.com": (
        "https://generativelanguage.googleapis.com/v1beta/openai"
    ),
}


def is_loopback(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return (
        host in ("", "localhost", "::1", "0.0.0.0")
        or host.endswith(".localhost")
        or host.startswith(("127.", "::ffff:127."))
    )


def normalized(url: str) -> str:
    """The address as every client hashes it: no default port, no trailing ``/v1``."""
    parts = urlsplit(url.strip().rstrip("/"))
    default = {"http": 80, "https": 443}.get(parts.scheme)
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port and parts.port != default else ""
    path = parts.path.rstrip("/")
    if path.lower().endswith("/v1"):
        path = path[:-3].rstrip("/")
    return f"{parts.scheme}://{host}{port}{path}"


def sync_id(base_url: str, protocol: str = "openai") -> tuple[str, str]:
    """``(id, vendor)``: the catalogue's id at a vendor's own address, else a hash of the
    address. The same rule on every device, so one provider entered twice is one record."""
    entry = catalogue.load().by_base_url(base_url)
    if entry is not None and entry.id != "custom":
        return entry.id, entry.id
    digest = hashlib.sha256(f"{protocol}|{normalized(base_url)}".encode()).hexdigest()
    return f"custom-{digest[:12]}", "custom"


def fingerprint(payload: dict[str, Any]) -> str:
    keys = ("label", "protocol", "base_url", "api_key", "models", "enabled")
    kept = {k: payload.get(k) for k in keys}
    return hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()


def reachable_url(item: dict[str, Any]) -> str:
    """The record's address as the runtime calls it; "" when it cannot speak to it."""
    url = str(item.get("base_url") or "").strip().rstrip("/")
    if not url or is_loopback(url):
        return ""
    protocol = str(item.get("protocol") or "openai")
    if protocol in ("anthropic", "gemini"):
        return COMPATIBLE.get((urlsplit(url).hostname or "").lower(), "")
    if protocol != "openai" or item.get("azure_mode"):
        return ""
    if item.get("append_v1") and not re.search(r"/v\d+(beta)?$", url, re.I):
        url += "/v1"
    return url


class AccountSync:
    """What the syncs of an account's own lists share: one round at a time, soon after a change."""

    LABEL = "sync"

    def __init__(self, hub: HubService) -> None:
        self.hub = hub
        self.unsupported = False
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._again = False
        self._applying = False

    async def sync(self) -> bool:
        raise NotImplementedError

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def on_frame(self, frame: dict[str, Any]) -> None:
        if str(frame.get("device") or "") == self.hub.device_id:
            return
        self.soon(0)

    def soon(self, delay: float = PUSH_DELAY_S) -> None:
        """One round shortly; a change during a round gets another one after it."""
        if self._applying or self.unsupported or not self.hub.signed_in:
            return
        if self._task is not None and not self._task.done():
            self._again = True
            return

        async def run() -> None:
            await asyncio.sleep(delay)
            while True:
                self._again = False
                try:
                    await self.sync()
                except Exception as exc:  # noqa: BLE001 - the next change or start tries again
                    logger.warning("{} failed: {}", self.LABEL, exc)
                if not self._again:
                    return

        with contextlib.suppress(RuntimeError):
            self._task = asyncio.get_running_loop().create_task(run(), name=self.LABEL)

    async def _request(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        self.hub.cloud.api_key = self.hub._key()
        headers = {"X-Nanomuse-Device": self.hub.device_id}
        return await self.hub.cloud._request(method, path, body, headers=headers)


class ProviderSync(AccountSync):
    LABEL = "provider-sync"

    def __init__(self, hub: HubService) -> None:
        super().__init__(hub)
        self.rev = 0

    # ------------------------------------------------------------------ state
    @property
    def endpoints(self) -> Any:
        return self.hub.svc.connections.endpoints

    @property
    def vault(self) -> Any:
        return self.hub.svc.app.vault

    def _state(self) -> dict[str, Any]:
        """What was last agreed with the relay: ``hashes`` by record id. No key is in it."""
        state = self.hub.data.setdefault(STATE_KEY, {})
        state.setdefault("hashes", {})
        return state

    def forget(self) -> None:
        self.unsupported = False
        self.rev = 0
        if self.hub.data.pop(STATE_KEY, None) is not None:
            self.hub._save()

    # ------------------------------------------------------------------ the shared sign-in
    def share_url(self) -> str:
        url = self.hub.settings.server.share_url.strip().rstrip("/")
        return "" if not url or is_loopback(url) else f"{url}/chatgpt/v1"

    def share_key(self) -> str:
        """The key of ``/chatgpt/v1``: it answers with the plan and opens nothing else."""
        key = self.vault.get(CHATGPT_SHARE_KEY)
        if not key:
            key = "nmgpt-" + secrets.token_urlsafe(32)
            self.vault.set(CHATGPT_SHARE_KEY, key)
        return str(key)

    async def _shared_chatgpt(self) -> dict[str, Any] | None:
        url = self.share_url()
        if not url or not self.hub.svc.chatgpt.signed_in():
            return None
        state = self._state()
        # when OpenAI does not answer: what it listed last time
        listed = await self.hub.svc.chatgpt.listed()
        if listed:
            state["chatgpt_about"] = self.hub.svc.chatgpt.about()
        models = listed or state.get("chatgpt_models") or list(BUILTIN_MODELS)
        state["chatgpt_models"] = models
        return self._payload(CHATGPT_LABEL, url, self.share_key(), models)

    # ------------------------------------------------------------------ rows <-> records
    @staticmethod
    def _payload(
        label: str, url: str, key: str, models: list[str], protocol: str = "openai"
    ) -> dict[str, Any]:
        return {
            "provider": sync_id(url, protocol)[1],
            "label": label,
            "protocol": protocol,
            "base_url": url,
            "append_v1": url.lower().endswith("/v1"),
            "api_key": key,
            "models": models,
            "custom_models": True,
            "capabilities": ["chat", "vision"],
            "enabled": True,
        }

    def _local(self) -> tuple[dict[str, dict[str, Any]], set[str]]:
        """Record id → payload for every endpoint here that another device could use, and the
        ids whose key cannot be read right now (neither sent nor taken for removed)."""
        out: dict[str, dict[str, Any]] = {}
        held: set[str] = set()
        for row in self.endpoints.rows():
            url = str(row.get("base_url") or "")
            if not url or is_loopback(url):
                continue
            key = str(self.vault.resolve(str(row.get("api_key") or ""), strict=False) or "")
            rid = self._rid(row)
            if self.vault.has_placeholders(key):
                held.add(rid)
                continue
            payload = self._payload(
                str(row.get("label") or ""),
                url,
                key,
                [str(m) for m in row.get("models") or []],
            )
            origin = row.get("sync_origin")
            if isinstance(origin, dict) and origin.get("url") == url:
                # entered elsewhere: its address, protocol and extras stay as they were there
                payload.update(origin["fields"])
            out.setdefault(rid, payload)
        return out, held

    def _slots(self) -> dict[str, dict[str, Any]]:
        """The same for a vendor typed straight into a model slot of the app (a catalogue row
        with a key), which is no endpoint."""
        out: dict[str, dict[str, Any]] = {}
        relay = model_url(self.hub.cloud.base_url).rstrip("/")
        for name in ("llm", "gui", "image", "video"):
            data = self.hub.data.get(name)
            slot = getattr(self.hub.settings, name)
            url = str(slot.endpoint or "").rstrip("/") if data else ""
            if not url or url == relay or is_loopback(url) or self.endpoints.id_for(url):
                continue
            key = str(self.vault.resolve(str(slot.api_key or ""), strict=False) or "")
            if not key or self.vault.has_placeholders(key):
                continue
            protocol = resolve_provider(slot.provider, slot.base_url)[0].replace("_", "-")
            if protocol not in ("openai", "openai-responses"):
                continue
            rid, vendor = sync_id(url, protocol)
            entry = catalogue.load().get(vendor)
            label = entry.name if entry is not None and vendor != "custom" else ""
            models = [slot.model] if slot.model else []
            out.setdefault(rid, self._payload(label, url, key, models, protocol))
        return out

    def _apply(self, rid: str, item: dict[str, Any]) -> bool:
        url = reachable_url(item)
        known = self._endpoint(rid)
        if url and item.get("enabled") is False and not known:
            return False
        if not url or url == model_url(self.hub.cloud.base_url).rstrip("/"):
            logger.info("provider {} is for another kind of client; not added here", rid)
            return False
        fields = {
            k: item[k]
            for k in (
                "provider",
                "protocol",
                "base_url",
                "append_v1",
                "custom_models",
                "capabilities",
                "custom_user_agent",
                "azure_mode",
                "enabled",
            )
            if k in item
        }
        self._applying = True
        try:
            self.endpoints.put_synced(
                rid,
                known,
                label=str(item.get("label") or ""),
                base_url=url,
                api_key=str(item.get("api_key") or ""),
                models=[str(m) for m in item.get("models") or []],
                origin={"url": url, "fields": fields},
            )
        finally:
            self._applying = False
        return True

    @staticmethod
    def _rid(row: dict[str, Any]) -> str:
        return str(row.get("sync_id") or "") or sync_id(str(row.get("base_url") or ""))[0]

    def _endpoint(self, rid: str) -> str:
        """The endpoint a record is here; "" when it is none yet."""
        return next((str(r["id"]) for r in self.endpoints.rows() if self._rid(r) == rid), "")

    def _drop(self, rid: str) -> bool:
        """Removed on another device. False when the chat still answers through it."""
        self._applying = True
        try:
            return bool(self.endpoints.remove(self._endpoint(rid)))
        except ValueError:
            return False
        finally:
            self._applying = False

    # ------------------------------------------------------------------ one round
    async def sync(self) -> bool:
        """Take what changed on the other devices, then send what changed here. When both
        changed one record, the other device's version is kept."""
        async with self._lock:
            if self.unsupported or not self.hub.signed_in:
                return False
            try:
                return await self._round()
            except CloudError as exc:
                if exc.status in (404, 405):
                    self.unsupported = True
                elif exc.code == "providers_sync_off":
                    self._state()["hashes"] = {}
                    self.hub._save()
                else:
                    logger.warning("provider sync failed: {}", exc)
                return False

    async def _round(self) -> bool:
        data = await self._request("GET", f"{PATH}?since_rev=0")
        state = self._state()
        hashes: dict[str, str] = state["hashes"]
        # records that came from a slot: when the slot moves on, the provider stays, as an endpoint
        from_slot: set[str] = set(state.get("slots") or [])
        if not data.get("enabled", True):
            hashes.clear()
            self.hub._save()
            return False
        self.rev = int(data.get("rev") or 0)
        shared = await self._shared_chatgpt()
        share_id = sync_id(self.share_url())[0] if self.share_url() else ""
        local, held = self._local()
        slots = {r: p for r, p in self._slots().items() if r not in local and r not in held}
        for item in data.get("providers") or []:
            rid = str(item.get("id") or "")
            if not rid or rid == share_id or rid in held:
                continue
            if item.get("deleted"):
                if rid not in hashes:
                    continue
                if rid in slots:  # in use here: kept, and not sent again
                    local[rid] = slots.pop(rid)
                    hashes[rid] = fingerprint(local[rid])
                elif rid in local and not self._drop(rid):
                    logger.info("provider {} still answers the chat here; kept", rid)
                    hashes[rid] = fingerprint(local[rid])
                else:
                    hashes.pop(rid)
                    from_slot.discard(rid)
                    local.pop(rid, None)
                continue
            mark = fingerprint(item)
            if rid in slots and slots[rid]["api_key"] == item.get("api_key"):
                slots.pop(rid)
                hashes[rid] = mark
                from_slot.add(rid)
                local[rid] = item
                continue
            if hashes.get(rid) == mark and (rid in local or rid in slots or rid not in from_slot):
                continue  # known; a row missing here was removed here and goes below
            slots.pop(rid, None)
            if self._apply(rid, item):
                hashes[rid] = mark
                from_slot.discard(rid)
                local[rid] = item
        from_slot |= set(slots)
        local.update(slots)
        if shared is not None:
            local[share_id] = shared
        for rid, payload in local.items():
            mark = fingerprint(payload)
            if hashes.get(rid) != mark:
                try:
                    await self._request("PUT", f"{PATH}/{rid}", payload)
                except CloudError as exc:
                    if exc.status != 400:
                        raise
                    logger.warning("provider {} was not taken by the relay: {}", rid, exc)
                    continue
                hashes[rid] = mark
        for rid in [r for r in hashes if r not in local and r not in held]:
            await self._request("DELETE", f"{PATH}/{rid}")
            hashes.pop(rid)
        state["slots"] = sorted(from_slot & set(hashes))
        state["at"] = int(time.time())
        self.hub._save()
        return True


__all__ = ["CHATGPT_SHARE_KEY", "ProviderSync", "fingerprint", "reachable_url", "sync_id"]

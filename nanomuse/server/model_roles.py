"""Which model does what, chosen once for every device: ``chat`` and ``background``.

``chat`` is the chat model slot of the app; ``background`` answers the runs nobody waits for
(goals, routines, the Feed, tidying). The model in the config file stands in for either when it
is not chosen or does not answer: signed out, over its limit, unreachable.

:func:`build_router` serves both as the models ``chat`` and ``background`` of one
OpenAI-compatible address, ``/models/v1``, behind a key of its own. The account's relay takes it
as its upstream, so a device on the account's model follows the choice without knowing about
it; this runtime calls the same address, so the stand-in works the same everywhere. Any other
model id goes to the config file's model. Switched on by ``[server] share_url``.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from nanomuse.cloud import model_url
from nanomuse.config import CHATGPT_PROVIDER, LLMSettings
from nanomuse.hub.provider_sync import CHATGPT_SHARE_KEY
from nanomuse.llm.chatgpt_proxy import bearer_check
from nanomuse.logger import logger

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

ROLES = ("chat", "background")
DATA_KEY = "background_model"
GATEWAY_KEY = "MODEL_GATEWAY_KEY"
CHATGPT_LABEL = "ChatGPT"
#: how long a model that failed is left alone before it is asked again
REST_S = 120.0
#: how long it may take to begin its answer
FIRST_BYTE_S = 120.0


class ModelRoles:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        self._client: httpx.AsyncClient | None = None
        #: address and model → (when it failed, why)
        self._failed: dict[tuple[str, str], tuple[float, str]] = {}

    @property
    def on(self) -> bool:
        return bool(self.svc.settings.server.share_url)

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(600.0, connect=8.0), follow_redirects=False
            )
        return self._client

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    # ------------------------------------------------------------------ the choice
    @property
    def data(self) -> dict[str, Any]:
        return self.svc.connections.data

    def standin(self) -> LLMSettings:
        """The config file's model."""
        return self.svc.settings.file_llm or self.svc.settings.llm

    def chosen(self, role: str) -> LLMSettings | None:
        """What was chosen in the app; None while the stand-in does the role."""
        if role == "chat":
            if not self.data.get("llm"):
                return None
            # the file's extras were written for the file's model
            return self.svc.settings.llm.model_copy(update={"extra_body": {}, "extra_headers": {}})
        row = self.data.get(DATA_KEY)
        if not isinstance(row, dict) or not row.get("model"):
            return None
        if row.get("source") == CHATGPT_PROVIDER:
            return LLMSettings(provider=CHATGPT_PROVIDER, model=row["model"], base_url=None)
        try:
            fields: dict[str, Any] = self.svc.connections.endpoints.slot_fields(
                str(row.get("source") or "")
            )
        except ValueError:  # removed since
            return None
        return LLMSettings(**fields, model=row["model"])

    def choose(self, role: str, source: str, model: str) -> dict[str, Any]:
        """``source``: ``chatgpt``, an endpoint's id, or "" for the config file's model."""
        if role not in ROLES:
            raise ValueError("role must be 'chat' or 'background'")
        source, model = source.strip(), model.strip()
        if source:
            options = {c["source"]: c["models"] for c in self.choices()}
            if source not in options:
                raise ValueError(f"no model provider {source!r}")
            if not model or (options[source] and model not in options[source]):
                raise ValueError(f"{source} has no model {model!r}: {', '.join(options[source])}")
        conn = self.svc.connections
        if role == "background":
            if source:
                self.data[DATA_KEY] = {"source": source, "model": model}
            else:
                self.data.pop(DATA_KEY, None)
            conn._save()
        elif source == CHATGPT_PROVIDER:
            conn.set_llm({"provider": CHATGPT_PROVIDER, "model": model})
        elif source:
            conn.set_llm({"endpoint": source, "model": model})
        else:
            self.data.pop("llm", None)
            conn._save()
            for name, value in self.standin():
                setattr(self.svc.settings.llm, name, value)
        self._failed.clear()
        conn._swap_llm()
        conn._publish()
        return self.view()

    def choices(self) -> list[dict[str, Any]]:
        out = []
        if self.svc.chatgpt.signed_in():
            state = self.data.get("provider_sync") or {}
            models = state.get("chatgpt_models") or self.svc.chatgpt.status()["models"]
            out.append({"source": CHATGPT_PROVIDER, "label": CHATGPT_LABEL, "models": models})
        for e in self.svc.connections.endpoints.view():
            out.append({"source": e["id"], "label": e["label"], "models": e["models"]})
        return out

    def view(self) -> dict[str, Any]:
        """For the app and the agent: the choice, and why the stand-in answers when it does."""
        standin = self.standin()
        roles = {}
        for role in ROLES:
            slot = self.chosen(role)
            failed = self._resting(slot) if slot is not None else ""
            roles[role] = {
                "chosen": slot is not None,
                "source": self._source(slot),
                "model": (slot or standin).model,
                "provider": self._label(slot or standin),
                "answers": standin.model if failed or slot is None else slot.model,
                "failed": failed,
            }
        return {
            "on": self.on,
            "roles": roles,
            "standin": {
                "model": standin.model,
                "name": standin.model.split(":")[0],
                "provider": self._label(standin),
            },
            "choices": self.choices(),
        }

    def _source(self, slot: LLMSettings | None) -> str:
        """As :meth:`choose` takes it; ``other`` for a vendor typed straight into the chat slot."""
        if slot is None:
            return ""
        if slot.provider == CHATGPT_PROVIDER:
            return CHATGPT_PROVIDER
        return self.svc.connections.endpoints.id_for(slot.endpoint) or "other"

    def _label(self, slot: LLMSettings) -> str:
        if slot.provider == CHATGPT_PROVIDER:
            return CHATGPT_LABEL
        endpoints = self.svc.connections.endpoints
        row = endpoints.get(endpoints.id_for(slot.endpoint))
        return str((row or {}).get("label") or httpx.URL(slot.endpoint or "").host)

    # ------------------------------------------------------------------ this runtime's own calls
    def key(self) -> str:
        vault = self.svc.app.vault
        # A key set from outside is the one the relay was given at installation (server/install.sh).
        key = os.environ.get("NANOMUSE_GATEWAY_KEY", "").strip() or vault.get(GATEWAY_KEY)
        if not key:
            key = "nmgw-" + secrets.token_urlsafe(32)
            vault.set(GATEWAY_KEY, key)
        return str(key)

    def route(self, role: str) -> LLMSettings | None:
        """The slot this runtime's client for the role is built from; None: the stand-in itself."""
        slot = self.chosen(role)
        if not self.on or slot is None:
            return None if role == "chat" else self.standin()
        if self._target(slot) is None:
            return slot  # a protocol the address below does not carry: asked directly
        return slot.model_copy(
            update={
                "provider": "openai",
                "base_url": f"http://127.0.0.1:{self.svc.settings.server.port}/models/v1",
                "api_key": self.key(),
                "model": role,
                "proxy": "",
            }
        )

    # ------------------------------------------------------------------ the address
    def _target(self, slot: LLMSettings) -> tuple[str, str, LLMSettings] | None:
        """``(url, key, slot)``; None for a slot that does not speak chat completions."""
        if slot.provider == CHATGPT_PROVIDER:
            url = f"http://127.0.0.1:{self.svc.settings.server.port}/chatgpt/v1"
            return url, str(self.svc.app.vault.get(CHATGPT_SHARE_KEY) or ""), slot
        base = (slot.endpoint or "").rstrip("/")
        if slot.protocol != "openai" or not base:
            return None
        if base == model_url(self.svc.settings.cloud.base_url).rstrip("/"):
            return None  # the relay asks here: a circle
        key = str(self.svc.app.vault.resolve(slot.api_key or "", strict=False) or "")
        return base, "" if self.svc.app.vault.has_placeholders(key) else key, slot

    @staticmethod
    def _mark(slot: LLMSettings) -> tuple[str, str]:
        return slot.provider + "|" + (slot.endpoint or ""), slot.model

    def _resting(self, slot: LLMSettings) -> str:
        at, why = self._failed.get(self._mark(slot), (0.0, ""))
        return why if at and time.monotonic() - at < REST_S else ""

    def _targets(self, model: str) -> list[tuple[str, str, LLMSettings]]:
        slots: list[LLMSettings] = []
        slot = self.chosen(model) if model in ROLES else None
        if slot is not None and not self._resting(slot):
            slots.append(slot)
        slots.append(self.standin())
        return [t for s in slots if (t := self._target(s)) is not None]

    async def answer(self, body: dict[str, Any]) -> Response:
        targets = self._targets(str(body.get("model") or ""))
        for i, (url, key, slot) in enumerate(targets):
            last = i == len(targets) - 1
            sent = {**slot.extra_body, **body, "model": slot.model}
            headers = dict(slot.extra_headers)
            if key:
                headers["Authorization"] = f"Bearer {key}"
            request = self.client.build_request(
                "POST",
                f"{url}/chat/completions",
                json=sent,
                headers=headers,
                timeout=httpx.Timeout(600.0 if last else FIRST_BYTE_S, connect=8.0),
            )
            why = ""
            response: httpx.Response | None = None
            try:
                response = await self.client.send(request, stream=True)
            except httpx.HTTPError as exc:
                why = f"not reachable ({type(exc).__name__})"
            else:
                if response.status_code < 400:
                    self._failed.pop(self._mark(slot), None)
                    return StreamingResponse(
                        _pass_on(response),
                        response.status_code,
                        media_type=response.headers.get("content-type"),
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                    )
                await response.aread()
                await response.aclose()
                if last:
                    kind = response.headers.get("content-type")
                    return Response(response.content, response.status_code, media_type=kind)
                why = _reason(response)
            if last:
                return _error(502, f"{slot.model}: {why}")
            logger.warning("model {} did not answer: {}; the stand-in does", slot.model, why)
            if response is None or response.status_code not in (400, 413, 422):
                # not the fault of this one request
                self._failed[self._mark(slot)] = (time.monotonic(), why)
        return _error(503, "no model is set up")


async def _pass_on(response: httpx.Response) -> AsyncIterator[bytes]:
    try:
        async for chunk in response.aiter_bytes():
            yield chunk
    finally:
        await response.aclose()


def _reason(response: httpx.Response) -> str:
    try:
        error = response.json().get("error")
        text = error.get("message") if isinstance(error, dict) else error
    except (ValueError, AttributeError):
        text = ""
    return f"HTTP {response.status_code} {str(text or '')[:200]}".strip()


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": "upstream"}}, status_code=status)


def build_router(roles: ModelRoles) -> APIRouter:
    router = APIRouter()

    async def guard(request: Request) -> bool:
        if not roles.on:
            return False
        await bearer_check(roles.key())(request)
        return True

    @router.get("/v1/models")
    async def models(request: Request) -> Any:
        if not await guard(request):
            return _error(404, "off")
        ids = [*ROLES, roles.standin().model]
        return {"object": "list", "data": [{"id": i, "object": "model"} for i in ids]}

    @router.get("/v1/roles")
    async def show(request: Request) -> Any:
        """The choice, for the account's devices: the relay hands it on."""
        return roles.view() if await guard(request) else _error(404, "off")

    @router.put("/v1/roles")
    async def choose(request: Request) -> Any:
        if not await guard(request):
            return _error(404, "off")
        try:
            body = json.loads(await request.body())
            return roles.choose(*(str(body.get(k) or "") for k in ("role", "source", "model")))
        except (ValueError, AttributeError) as exc:
            return _error(400, str(exc))

    @router.get("/v1/plan")
    async def plan(request: Request) -> Any:
        """The goals and routines, for the account's devices."""
        return roles.svc.shared_plan.view() if await guard(request) else _error(404, "off")

    @router.post("/v1/plan")
    async def change_plan(request: Request) -> Any:
        """One change to them (:mod:`nanomuse.server.shared_plan`); the other devices hear of it."""
        if not await guard(request):
            return _error(404, "off")
        try:
            body = json.loads(await request.body())
            if not isinstance(body, dict):
                raise ValueError("the body is not a JSON object")
            answer = roles.svc.shared_plan.apply(body)
        except KeyError as exc:
            return _error(410, str(exc.args[0]))
        except ValueError as exc:
            return _error(400, str(exc))
        await roles.svc.hub.docs.push_plan()
        return answer

    @router.get("/v1/rooms")
    async def rooms(request: Request) -> Any:
        """Tasks, ideas, triggers and saved posts, for the account's devices."""
        return roles.svc.rooms.view() if await guard(request) else _error(404, "off")

    @router.get("/v1/files")
    async def files(request: Request) -> Any:
        """The library: every file with what is starred and the chat it comes from."""
        if not await guard(request):
            return _error(404, "off")
        return {"files": roles.svc.rooms.files()}

    @router.get("/v1/files/{path:path}")
    async def file(path: str, request: Request) -> Any:
        """One file's bytes. What starts with a dot is not in the library and not here."""
        if not await guard(request):
            return _error(404, "off")
        try:
            target = roles.svc.resolve_workspace_path(path)
        except PermissionError:
            target = None
        hidden = target is not None and any(
            part.startswith(".") for part in target.relative_to(roles.svc.workspace()).parts
        )
        if target is None or hidden or not target.is_file():
            return _error(410, "no such file")
        return FileResponse(
            target, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
        )

    @router.post("/v1/chat/completions")
    async def completions(request: Request) -> Any:
        if not await guard(request):
            return _error(404, "off")
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return _error(400, "the body is not a JSON object")
        return await roles.answer(body)

    return router


__all__ = ["GATEWAY_KEY", "ROLES", "ModelRoles", "build_router"]

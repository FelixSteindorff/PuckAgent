"""Which model does what, chosen once for every device: ``chat`` and ``background``.

``chat`` is the chat model slot of the app; ``background`` answers the runs nobody waits for
(goals, routines, the Feed, tidying). The model in the config file stands in for either when it
is not chosen or does not answer: signed out, over its limit, unreachable. Another model can be
chosen to step in for one that does not answer (:meth:`ModelRoles.steps_in`).

Where the model asked first is decides who may step in. From the internet anybody may. For one at
home, one on the internet does only when the person allowed it: once in :attr:`ModelRoles.once`,
or for good with the switch on the page *Models* (:attr:`ModelRoles.internet_ok`). Until then it is
struck from the row before anything is sent, and the answer is an error that says so
(:data:`HELD`, :meth:`ModelRoles.held_back`).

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
import uuid
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from nanomuse.cloud import CLOUD_KEY, model_url
from nanomuse.config import CHATGPT_PROVIDER, GEMINI_OAUTH_PROVIDER, LLMSettings
from nanomuse.hub.provider_sync import CHATGPT_SHARE_KEY
from nanomuse.llm import effort, manners, window
from nanomuse.llm import session as llm_session
from nanomuse.llm.abilities import abilities
from nanomuse.llm.chatgpt_proxy import bearer_check
from nanomuse.logger import logger
from nanomuse.place import HERE, HOME, INTERNET, Places
from nanomuse.server import failures
from nanomuse.server.ask_note import Refused
from nanomuse.server.chat_models import CALL_PREFIX, CALLS, PREFIX
from nanomuse.server.phone_inbox import OPS as PHONE_OPS

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

ROLES = ("chat", "background")
DATA_KEY = "background_model"
#: who steps in for a model that does not answer, when it is not the config file's
STANDIN_KEY = "standin_model"
#: how long the chat's model thinks; absent for "as the provider does it"
EFFORT_KEY = "chat_effort"
#: the model for calls; absent for "as in the chat"
CALL_KEY = "call_model"
#: a model on the internet may step in for one at home; absent for no
INTERNET_KEY = "standin_internet"
GATEWAY_KEY = "MODEL_GATEWAY_KEY"
CHATGPT_LABEL = "ChatGPT"
#: what an app says it has words for on the page *Models*: the tasks for speech, who steps in, calls
KNOWS = ("speech", "standin", "call")
#: how long a model that failed is left alone before it is asked again
REST_S = 120.0
#: how long the look whether a server is back may take
LOOK_S = 5.0
#: how long it may take to begin its answer
FIRST_BYTE_S = 120.0


class ModelRoles:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        self._client: httpx.AsyncClient | None = None
        #: address and model → (when it failed, why)
        self._failed: dict[tuple[str, str], tuple[float, str]] = {}
        #: the ones whose last answer was a good one
        self._good: set[tuple[str, str]] = set()
        self.places = Places(lambda: self.data, lambda: svc.connections._save())
        #: the chats whose run under way may use a model on the internet this once
        self.once: set[str] = set()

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
        return self._row_slot(self.data.get(DATA_KEY))

    def own_standin(self) -> LLMSettings | None:
        """The model chosen to step in; None while the config file's does."""
        return self._row_slot(self.data.get(STANDIN_KEY)) if self.on else None

    def on_calls(self) -> LLMSettings | None:
        """The model chosen for calls; None while they go as in the chat."""
        return self._row_slot(self.data.get(CALL_KEY))

    def steps_in(self) -> LLMSettings:
        """Who answers when the model asked first does not."""
        return self.own_standin() or self.standin()

    # ------------------------------------------------------------------ from home to the internet
    @property
    def internet_ok(self) -> bool:
        return bool(self.data.get(INTERNET_KEY))

    def allow_internet(self, on: bool) -> None:
        if on:
            self.data[INTERNET_KEY] = True
        else:
            self.data.pop(INTERNET_KEY, None)
        self.svc.connections._save()
        self.svc.connections._publish()
        self.svc.hurry_waiting()

    def where(self, slot: LLMSettings) -> str:
        """``here``, ``home``, ``internet``, or "" when nobody knows."""
        address = slot.endpoint or slot.address
        if slot.provider in (CHATGPT_PROVIDER, GEMINI_OAUTH_PROVIDER) or not address:
            return INTERNET
        if address.rstrip("/") == model_url(self.svc.settings.cloud.base_url).rstrip("/"):
            return INTERNET  # the account's models are the relay's, wherever that stands
        # Ollama at home passes these on to its maker's servers
        if slot.model.endswith((":cloud", "-cloud")):
            return INTERNET
        return self.places.of(address)

    def keeps_home(self, first: LLMSettings, other: LLMSettings) -> bool:
        """Whether ``other`` may not step in for ``first``. In doubt the one asked first is at
        home, and the other one is not."""
        if self.internet_ok or self.where(first) == INTERNET:
            return False
        return not self.at_home(other)

    def at_home(self, slot: LLMSettings) -> bool:
        """For sure, that is."""
        return self.where(slot) in (HERE, HOME)

    def background_first(self) -> LLMSettings:
        """The model work in the background asks first."""
        if self.on:
            return self._wanted("background")[0]
        return self.chosen("background") or self.chosen("chat") or self.standin()

    async def someone_answers(self) -> bool:
        """Whether work in the background is worth beginning again. Asks a server at home for its
        list of models and nothing else, and one on the internet nothing at all."""
        slots = [t[2] for t in self._targets("background")] if self.on else []
        for slot in slots or [self.background_first()]:
            if self.where(slot) == INTERNET:
                return True
            if self._resting(slot):
                continue
            key = str(self.svc.app.vault.resolve(slot.api_key or "", strict=False) or "")
            send = key and not self.svc.app.vault.has_placeholders(key)
            try:
                answer = await self.client.get(
                    f"{(slot.endpoint or slot.address or '').rstrip('/')}/models",
                    headers={"Authorization": f"Bearer {key}"} if send else {},
                    timeout=LOOK_S,
                )
            except httpx.HTTPError:
                continue
            if answer.status_code < 500:
                return True
        return False

    async def look_around(self, asked: str = "") -> None:
        """Where the models are that ``asked`` leads to; without it, all that can be asked."""
        slots = [s for a in ([asked] if asked else ROLES) for s in self._wanted(a)]
        addresses = [str(s.endpoint or s.address or "") for s in [*slots, self.steps_in()]]
        if not asked:
            rows = self.svc.connections.endpoints.rows()
            addresses += [str(row.get("base_url") or "") for row in rows]
        await self.places.look(addresses)

    # ------------------------------------------------------------------ how long it thinks
    def about(self, slot: LLMSettings) -> list[str]:
        """What the provider's own list said about the slot's model."""
        if slot.provider == CHATGPT_PROVIDER:
            known = (self.data.get("provider_sync") or {}).get("chatgpt_about")
        else:
            endpoints = self.svc.connections.endpoints
            row = endpoints.get(endpoints.id_for(slot.endpoint)) or {}
            known = row.get("about")
        return list((known or {}).get(slot.model) or [])

    def effort(self) -> dict[str, Any]:
        """For the chat's model: the ``levels`` it has, the one ``chosen`` ("" for automatic,
        also when the model does not have it) and what ``automatic`` is, where that is known."""
        slot = self.chosen("chat") or self.standin()
        levels, automatic = effort.levels(slot, self.about(slot))
        levels = [x for x in levels if not manners.refuses_level(self._at(slot), slot.model, x)]
        chosen = str(self.data.get(EFFORT_KEY) or "")
        return {
            "levels": levels,
            "chosen": chosen if chosen in levels else "",
            "automatic": automatic,
        }

    @staticmethod
    def _at(slot: LLMSettings) -> str:
        return (
            CHATGPT_PROVIDER if slot.provider == CHATGPT_PROVIDER else slot.endpoint or slot.address
        )

    def choose_effort(self, level: str) -> None:
        if level and level not in self.effort()["levels"]:
            raise ValueError(f"the chat's model has no level {level!r}")
        if level:
            self.data[EFFORT_KEY] = level
        else:
            self.data.pop(EFFORT_KEY, None)
        self.svc.connections._save()
        self.svc.connections._swap_llm()

    def settle_effort(self) -> None:
        """Another chat model: a level it does not have is forgotten."""
        if self.data.get(EFFORT_KEY) and not self.effort()["chosen"]:
            self.data.pop(EFFORT_KEY)
            self.svc.connections._save()

    def forget_refused(self) -> None:
        """A level the chat's model turned out not to take is no choice any more: the page says
        *Automatic*, which is what the model is asked with since."""
        said = str(self.data.get(EFFORT_KEY) or "")
        if said:
            chat = self.chosen("chat") or self.standin()
            if manners.refuses_level(self._at(chat), chat.model, said):
                self.settle_effort()

    def _thinking(self, slot: LLMSettings) -> LLMSettings:
        """The slot with the level chosen for the chat's model in every request, when it is that
        model. A chat's own model, whoever steps in and the background keep their own way."""
        self.forget_refused()
        chat = self.chosen("chat") or self.standin()
        level = self.effort()["chosen"]
        if not level or self._mark(slot) != self._mark(chat):
            return slot
        return slot.model_copy(
            update={"extra_body": {**slot.extra_body, **effort.fields(slot, level)}}
        )

    def _row_slot(self, row: Any) -> LLMSettings | None:
        if not isinstance(row, dict) or not row.get("model"):
            return None
        if row.get("source") == CHATGPT_PROVIDER:
            return LLMSettings(provider=CHATGPT_PROVIDER, model=row["model"], base_url=None)
        if row.get("source") == "gemini":
            return LLMSettings(provider=GEMINI_OAUTH_PROVIDER, model=row["model"], base_url=None)
        if row.get("source") == "account":
            return LLMSettings(
                provider="openai",
                model=row["model"],
                base_url=model_url(self.svc.settings.cloud.base_url),
                api_key="{{vault:" + CLOUD_KEY + "}}",
            )
        try:
            fields: dict[str, Any] = self.svc.connections.endpoints.slot_fields(
                str(row.get("source") or "")
            )
        except ValueError:  # removed since
            return None
        return LLMSettings(**fields, model=row["model"])

    def choose(
        self, role: str, source: str, model: str, *, checked: bool = False
    ) -> dict[str, Any]:
        """``source``: ``chatgpt``, an endpoint's id, or "" for the config file's model.
        ``checked``: the page *Models* has looked at the source and the model already."""
        if role not in ROLES:
            raise ValueError("role must be 'chat' or 'background'")
        source, model = source.strip(), model.strip()
        if source and not checked:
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
        self.forget()
        conn._swap_llm()
        conn._publish()
        return self.view()

    def choose_standin(self, source: str, model: str) -> None:
        """As the page *Models* has looked at them; "" for the config file's model."""
        if source:
            self.data[STANDIN_KEY] = {"source": source, "model": model}
        else:
            self.data.pop(STANDIN_KEY, None)
        self.svc.connections._save()
        self.forget()
        self.svc.connections._swap_llm()

    def choose_for_calls(self, source: str, model: str) -> None:
        """As the page *Models* has looked at them; "" for "as in the chat"."""
        if source:
            self.data[CALL_KEY] = {"source": source, "model": model}
        else:
            self.data.pop(CALL_KEY, None)
        self.svc.connections._save()
        self.svc.chat_models.answered(CALLS)
        self.forget()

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
        standin, steps_in = self.standin(), self.steps_in()
        roles = {}
        for role in ROLES:
            slot = self.chosen(role)
            failed = self._resting(slot) if slot is not None else ""
            other = steps_in if failed and not self.held_back(role) else slot or standin
            roles[role] = {
                "chosen": slot is not None,
                "source": self._source(slot),
                "model": (slot or standin).model,
                "provider": self._label(slot or standin),
                "answers": other.model,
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
            "choices": self._talkers(),
        }

    def _talkers(self) -> list[dict[str, Any]]:
        """The choices without what is known not to talk: an app from before the page *Models*
        offers them for the chat. What is chosen stays."""
        used = {(self._source(s), s.model) for r in ROLES if (s := self.chosen(r)) is not None}
        out = []
        for choice in self.choices():
            row = self.svc.connections.endpoints.get(choice["source"]) or {}
            about = row.get("about") or {}
            models = [
                m
                for m in choice["models"]
                if (choice["source"], m) in used or "talk" in abilities(m, about.get(m))
            ]
            if models or not choice["models"]:
                out.append({**choice, "models": models})
        return out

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

    def routed(self, slot: LLMSettings, name: str) -> LLMSettings:
        """The slot by the address below under ``name``, so that somebody can step in for it; the
        slot itself where that address is off or does not carry its protocol."""
        if not self.on or self._target(slot) is None:
            return slot if name == "background" else self._thinking(slot)
        return slot.model_copy(
            update={
                "provider": "openai",
                "base_url": f"http://127.0.0.1:{self.svc.settings.server.port}/models/v1",
                "api_key": self.key(),
                "model": name,
                "proxy": "",
                # `answer` below takes it out again for whoever does not want it
                "pass_reasoning": slot.pass_reasoning or manners.wants_thoughts(slot.endpoint),
            }
        )

    def route(self, role: str) -> LLMSettings | None:
        """The slot this runtime's client for the role is built from; None: the stand-in itself."""
        slot = self.chosen(role)
        if slot is None and self.own_standin() is not None:
            slot = self.standin()  # by the address below, so that the other one can step in
        thinks = role == "chat" and bool(self.effort()["chosen"])
        if slot is None and thinks and self.on:
            slot = self.standin()  # by the address below, which knows how long to think
        if not self.on or slot is None:
            if role != "chat":
                return self.standin()
            return self._thinking(self.svc.settings.llm) if thinks else None
        return self.routed(slot, role)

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

    def forget(self) -> None:
        """Another choice: what was seen of the models before says nothing about it."""
        self._failed.clear()
        self._good.clear()
        self.svc.hurry_waiting()

    def note(self, slot: LLMSettings, ok: bool) -> None:
        """A model answered, or did not."""
        mark = self._mark(slot)
        if ok:
            self._failed.pop(mark, None)
            self._good.add(mark)
        else:
            self._good.discard(mark)

    def answered(self, slot: LLMSettings) -> bool:
        return self._mark(slot) in self._good

    def _first(self, asked: str) -> dict[str, LLMSettings]:
        """The models a chat or a call chose for itself, by who chose (``ChatModels.first``)."""
        for prefix in (PREFIX, CALL_PREFIX):
            if asked.startswith(prefix):
                chat = asked.removeprefix(prefix)
                return self.svc.chat_models.first(chat, prefix == CALL_PREFIX)
        return {}

    @staticmethod
    def _role(asked: str) -> str:
        """ "" for a model asked for by its own name: that is the config file's."""
        if asked.startswith((PREFIX, CALL_PREFIX)):
            return "chat"  # also when the choice went away while the turn was running
        return asked if asked in ROLES else ""

    def _wanted(self, asked: str) -> list[LLMSettings]:
        """The models chosen for it, the first one first: the one for calls, the chat's own, then
        the one for all chats, or for the background."""
        role = self._role(asked)
        if not role:
            return [self.standin()]
        row: dict[tuple[str, str], LLMSettings] = {}
        for slot in [*self._first(asked).values(), self.chosen(role) or self.standin()]:
            row.setdefault(self._mark(slot), self._thinking(slot) if role == "chat" else slot)
        return list(row.values())

    def _may(self, asked: str, slot: LLMSettings) -> bool:
        """Whether the slot may answer what the first of them was asked."""
        if asked.startswith(PREFIX) and asked.removeprefix(PREFIX) in self.once:
            return True
        first = self._wanted(asked)[0]
        return self._mark(slot) == self._mark(first) or not self.keeps_home(first, slot)

    def held_back(self, asked: str) -> tuple[LLMSettings, LLMSettings] | None:
        """The model asked first and the one on the internet that may not step in for it; None
        when nobody is held back."""
        wanted = self._wanted(asked)
        others = [*wanted[1:], self.steps_in()] if self._role(asked) else []
        return next(((wanted[0], s) for s in others if not self._may(asked, s)), None)

    def _targets(self, asked: str) -> list[tuple[str, str, LLMSettings]]:
        """Who is asked, one after the other: not who failed a moment ago, and not who may not.
        Somebody always is: who steps in, or the first when that one may not."""
        wanted, last = self._wanted(asked), self.steps_in()
        slots = [s for s in wanted if not self._resting(s) and self._may(asked, s)]
        if self._role(asked) and self._may(asked, last):
            if not slots or self._mark(last) not in map(self._mark, wanted):
                slots.append(last)
        slots = slots or wanted[:1]
        return [t for s in slots if (t := self._target(s)) is not None]

    async def answer(self, body: dict[str, Any], shortens: bool = False) -> Response:
        """``shortens``: the caller makes it shorter when it is too long for a model, so that is
        no reason to ask another one."""
        self.forget_refused()
        asked = str(body.get("model") or "")
        await self.look_around(asked)
        held, targets = self.held_back(asked), self._targets(asked)
        first, wanted = self._first(asked), self._wanted(asked)[0]
        i, said = 0, ""
        reasons: dict[tuple[str, str], str] = {}
        while i < len(targets):
            url, key, slot = targets[i]
            last = i == len(targets) - 1
            sent = manners.fit({**slot.extra_body, **body, "model": slot.model}, url)
            sent = _with_cache_key(sent, slot, url)
            if not slot.pass_reasoning and not manners.wants_thoughts(url):
                sent = _without_thoughts(sent)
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
                    self.note(slot, True)
                    for who, one in first.items():
                        if self._mark(one) == self._mark(slot):
                            self.svc.chat_models.answered(who)
                            break
                        why = reasons.get(self._mark(one)) or self._resting(one)
                        self.svc.chat_models.missed(
                            who, slot.model, failures.why(why) == "too_long"
                        )
                    extra = {}
                    if self._mark(slot) != self._mark(wanted):
                        extra = llm_session.stepped_in_header(slot.model, wanted.model)
                    return StreamingResponse(
                        _pass_on(response),
                        response.status_code,
                        media_type=response.headers.get("content-type"),
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", **extra},
                    )
                await response.aread()
                await response.aclose()
                if manners.learn(sent, url, response.status_code, _reason(response)):
                    self.forget_refused()
                    continue  # the same one again, without the field it does not take
                fits = shortens and window.window_of(_reason(response)) is not None
                if fits or (last and held is None):
                    kind = response.headers.get("content-type")
                    return Response(
                        response.content,
                        response.status_code,
                        media_type=kind,
                        headers=llm_session.asked_header(slot.model),
                    )
                why = _reason(response)
            if self._mark(slot) == self._mark(wanted):
                said = why
            if last and held is None:
                return _named(_error(502, f"{slot.model}: {why}"), slot.model)
            logger.warning("model {} did not answer: {}", slot.model, why)
            if response is None or response.status_code not in (400, 413, 422):
                # not the fault of this one request
                self.note(slot, False)
                self._failed[self._mark(slot)] = (time.monotonic(), why)
            reasons[self._mark(slot)] = why
            i += 1
        if held is not None:
            return self._held(*held, said or self._resting(held[0]))
        return _error(503, "no model is set up")

    def _held(self, first: LLMSettings, other: LLMSettings, said: str) -> Response:
        """The first one failed, and the other one was not asked. As 400, which nobody tries
        again and whose words the relay hands on to the account's devices."""
        why = failures.why(said)
        text = failures.HELD[why].format(model=first.model, other=other.model)
        german = failures.HELD_DE[why].format(model=first.model, other=other.model)
        facts = {"code": failures.HOME_ONLY, "why": why, "model": first.model, "other": other.model}
        answer = _error(400, self.svc._push_words(text, german), **facts, detail=said)
        return _named(answer, first.model)


def _with_cache_key(body: dict[str, Any], slot: LLMSettings, url: str) -> dict[str, Any]:
    """The conversation's key for the vendors that keep the beginning of a chat by it. One the
    person set for this model stands; anybody else is not sent the field. A device that sends
    none (through the relay) gets one from the account and the first message of its chat."""
    if "prompt_cache_key" in slot.extra_body:
        return {**body, "prompt_cache_key": slot.extra_body["prompt_cache_key"]}
    if slot.provider == CHATGPT_PROVIDER or llm_session.takes_cache_key(url):
        if body.get("prompt_cache_key") or not (first := _first_message(body)):
            return body
        key = uuid.uuid5(uuid.NAMESPACE_URL, json.dumps([body.get("user"), first], default=str))
        return {**body, "prompt_cache_key": str(key)}
    return {k: v for k, v in body.items() if k != "prompt_cache_key"}


def _first_message(body: dict[str, Any]) -> Any:
    """What the person wrote first; it stays while the chat grows."""
    messages = body.get("messages")
    for m in messages if isinstance(messages, list) else []:
        if isinstance(m, dict) and m.get("role") == "user":
            return m.get("content")
    return None


def _without_thoughts(body: dict[str, Any]) -> dict[str, Any]:
    messages = body.get("messages")
    if not isinstance(messages, list):
        return body
    kept = [
        {k: v for k, v in m.items() if k != "reasoning_content"} if isinstance(m, dict) else m
        for m in messages
    ]
    return {**body, "messages": kept}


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


def _error(status: int, message: str, **facts: Any) -> JSONResponse:
    error = {"message": message, "type": "upstream", **facts}
    return JSONResponse({"error": error}, status_code=status)


def _named(answer: Response, model: str) -> Response:
    """With the name of the model that did not answer, for the count of it."""
    answer.headers.update(llm_session.asked_header(model))
    return answer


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

    @router.get("/v1/page")
    async def page(request: Request) -> Any:
        """The page *Models* (:mod:`nanomuse.server.models_page`), for the account's devices."""
        if not await guard(request):
            return _error(404, "off")
        # an app that does not say so was made before speech and has no words for it
        asks = request.query_params
        page = roles.svc.models_page
        return page.opened(**{k: asks.get(k) == "1" for k in KNOWS})

    @router.post("/v1/page")
    async def change_page(request: Request) -> Any:
        if not await guard(request):
            return _error(404, "off")
        try:
            body = json.loads(await request.body())
            if not isinstance(body, dict):
                raise ValueError("the body is not a JSON object")
            knows = {k: body.get(k) is True for k in KNOWS}
            return await roles.svc.models_page.act({**body, **knows})
        except ValueError as exc:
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
            if body.get("op") in PHONE_OPS:
                return roles.svc.phone_inbox.apply(body)  # no change of the plan
            answer = roles.svc.shared_plan.apply(body)
        except Refused as exc:
            return _error(410, str(exc.args[0]), **exc.facts)
        except KeyError as exc:
            return _error(410, str(exc.args[0]))
        except ValueError as exc:
            return _error(400, str(exc))
        await roles.svc.hub.docs.push_plan()
        return answer

    @router.get("/v1/avatar")
    async def avatar(request: Request) -> Any:
        """The avatar studio (:mod:`nanomuse.avatar.studio`), for the account's phones."""
        return roles.svc.avatar.remote() if await guard(request) else _error(404, "off")

    @router.post("/v1/avatar")
    async def change_avatar(request: Request) -> Any:
        if not await guard(request):
            return _error(404, "off")
        try:
            body = json.loads(await request.body())
            if not isinstance(body, dict):
                raise ValueError("the body is not a JSON object")
            return await roles.svc.avatar.act(body)
        except ValueError as exc:
            return _error(400, str(exc))

    @router.get("/v1/avatar/{session}/{index}")
    async def candidate(session: str, index: int, request: Request) -> Any:
        """One of the pictures to choose from."""
        if not await guard(request):
            return _error(404, "off")
        target = roles.svc.avatar.candidate(session, index)
        if target is None:
            return _error(410, "no such picture")
        return FileResponse(target, media_type="image/webp", headers={"Cache-Control": "no-store"})

    @router.get("/v1/watches")
    async def watches(request: Request) -> Any:
        """The public sources the runtime follows, for the account's phones."""
        if not await guard(request):
            return _error(404, "off")
        return roles.svc.context_watch.watches.view()

    @router.post("/v1/watches")
    async def change_watches(request: Request) -> Any:
        if not await guard(request):
            return _error(404, "off")
        try:
            body = json.loads(await request.body())
            if not isinstance(body, dict):
                raise ValueError("the body is not a JSON object")
            return roles.svc.context_watch.watches.act(body)
        except ValueError as exc:
            return _error(400, str(exc))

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
        return await roles.answer(body, window.SHORTENS in request.headers)

    return router


__all__ = ["GATEWAY_KEY", "ROLES", "ModelRoles", "build_router"]

"""The page *Models*: every provider and every task that needs a model, for the whole server.

One view and one list of changes, the same for the web app (``/api/models/page``) and, through
the relay, for the account's other devices (``/v1/me/models/page``): :meth:`ModelsPage.view` and
:meth:`ModelsPage.act`. Nothing is stored here. The choices live where they always did (the chat
slot, ``background_model``, ``standin_model``, ``gui``, ``image``, ``video``, ``embeddings``,
``sentinel_review``), so what was set before shows up as it is and older apps keep reading and
writing it.

A provider is a sign-in, an address of the endpoint list, the config file's model, or an address
that only stands in one slot (``slot:<task>``). The last kind joins the list when its slot is
given another provider, so that changing a task never loses one.

The model lists keep themselves up to date: :meth:`ModelsPage.opened` and :meth:`ModelsPage.tick`
have every provider's list read again, a few minutes apart at the least and once a day. Only
lists are read, no model is asked, and no choice ever changes by that.

What takes longer than an answer (a check, reading the memories in again, looking around the
network) runs here and is followed in the view. A refused change comes back as ``error`` in the
view, by a code the apps have words for.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import time
from collections.abc import Awaitable, Callable, Iterator
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx

from nanomuse.background import spawn
from nanomuse.cloud import CLOUD_KEY, model_url
from nanomuse.config import (
    CHATGPT_PROVIDER,
    GEMINI_OAUTH_PROVIDER,
    SIGN_INS,
    LLMSettings,
    same_server,
)
from nanomuse.hub.provider_sync import COMPATIBLE, sync_id
from nanomuse.llm import catalogue, usage_log
from nanomuse.llm.abilities import abilities, narrowed, read_facts
from nanomuse.llm.chatgpt import ChatGPTError
from nanomuse.llm.factory import llm_ready
from nanomuse.llm.gemini_oauth import BUILTIN_MODELS as GEMINI_MODELS
from nanomuse.llm.gemini_oauth import TokenStore as GeminiStore
from nanomuse.memory.embeddings import KNOWN_WITHOUT, default_model, embedding_target
from nanomuse.place import place
from nanomuse.schema import Message
from nanomuse.server.connections import LLM_KEY, _modality, _model_ids, fetch_models, mask_proxy
from nanomuse.server.endpoints import host_label, key_name, typed_model_ids
from nanomuse.server.failures import describe_failure
from nanomuse.server.local_models import BadRange, LocalModels
from nanomuse.speech import client as speech
from nanomuse.speech import vendors as speech_vendors
from nanomuse.speech import wav

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService

#: task → what its model has to be able to do
NEEDS: dict[str, str] = {
    "chat": "talk",
    "background": "talk",
    "standin": "stand",
    "recall": "recall",
    "image": "image",
    "video": "video",
    "hands": "see",
    "review": "talk",
    "listen": "hear",
    "speak": "voice",
    "call": "talk",
}
#: these ask by the address the roles share, where a failure is seen and somebody can step in
TALKS = ("chat", "background", "call")
#: speech: off until something is chosen, and what is said goes to whoever is chosen
SPEECH = ("listen", "speak")
FILE = "file"
ACCOUNT = "account"
SLOT = "slot:"
OFF = "off"
GEMINI_LABEL = "Gemini"
CHECK_S = 45.0
CHUNK = 32
#: how often the lists are read again: when the page is opened at the most, and by itself
LISTS_S = 300.0
LISTS_DAILY_S = 86_400.0
#: the first time by itself, so that a start is not slowed down
LISTS_FIRST_S = 60.0
OLLAMA_PORT = 11434
#: kinds of voices, as Ollama names them, that have one speed only
WITHOUT_SPEED = ("phonon",)
#: a model that comes and goes in a list is not worth a word each time
TOLD_AGAIN_S = 30 * 86_400
SEEN_KEY = "models_seen"
TOLD_KEY = "models_missing"
#: a failure's code (:mod:`nanomuse.server.failures`) → the page's
_CODES = {
    "key": "key",
    "account": "key",
    "model": "model",
    "busy": "busy",
    "allowance": "busy",
    "timeout": "timeout",
    "network": "unreachable",
}
#: one second of silence is enough to see whether a service recognises speech
_PROBE = wav.write(wav.Sound(wav.RATE, 1, bytes(2 * wav.RATE)))


class Refused(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code, self.detail = code, detail


class ModelsPage:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        self.scan = LocalModels(own_port=svc.settings.server.port)
        #: task or provider → the last check of what it uses now
        self._checks: dict[str, dict[str, Any]] = {}
        #: (address, model) → the voices the service named itself, and whether it has a speed
        self._voices: dict[tuple[str, str], dict[str, Any]] = {}
        #: provider → how the last reading of its list went
        self._lists: dict[str, dict[str, Any]] = {}
        self._counted: tuple[Any, dict[str, Any]] | None = None
        self._reading: asyncio.Task[None] | None = None
        self._read_at: float | None = None
        self._made_at = time.monotonic()
        #: (address, model) that a task uses and its provider's list does not name
        self._gone: set[tuple[str, str]] = set()
        #: of these, what the person has yet to hear: → the provider's name
        self._untold: dict[tuple[str, str], str] = {}
        self.scan.known = self._neighbours
        self._recall: dict[str, Any] = {"state": "idle", "done": 0, "total": 0}
        self._recall_task: asyncio.Task[None] | None = None
        #: a test's transport for the questions asked here
        self.transport: httpx.AsyncBaseTransport | None = None

    async def close(self) -> None:
        await self.scan.stop()
        await self._stop_recall()
        reading, self._reading = self._reading, None
        if reading is not None and not reading.done():
            reading.cancel()
            await asyncio.gather(reading, return_exceptions=True)

    # ------------------------------------------------------------------ shorthands
    @property
    def conn(self) -> Any:
        return self.svc.connections

    @property
    def settings(self) -> Any:
        return self.svc.settings

    def _key(self, ref: str) -> str:
        key = str(self.svc.app.vault.resolve(ref or "", strict=False) or "")
        return "" if self.svc.app.vault.has_placeholders(key) else key

    def _relay(self) -> str:
        return model_url(self.settings.cloud.base_url).rstrip("/")

    def _gemini(self) -> bool:
        return GeminiStore.in_dir(self.svc.data_dir).load() is not None

    def _spare(self) -> LLMSettings | None:
        """The config file's model, when it can answer."""
        spare = self.svc.roles.standin()
        if self.settings.file_llm is None and self.conn.data.get("llm"):
            return None  # nothing is known of the file: what is there is the app's own choice
        ready = llm_ready(spare, self.svc.app.vault, self.svc.data_dir)
        return spare if spare.model and ready else None

    @property
    def _seen(self) -> dict[str, dict[str, Any]]:
        """Address → its models, for the providers that are no row of the endpoint list."""
        seen = self.conn.data.get(SEEN_KEY)
        return seen if isinstance(seen, dict) else {}

    def _steps_in(self) -> LLMSettings | None:
        """Who answers when the chat's or the background's model does not."""
        return self.svc.roles.own_standin() or self._spare()

    def _neighbours(self) -> list[ipaddress.IPv4Address]:
        """The connected providers that are named by an IPv4 address."""
        slots = [s for t in NEEDS if (s := self.slot(t)) is not None]
        slots += [s for s in [self._spare()] if s is not None]
        used = {str(r.get("base_url") or "") for r in self.conn.endpoints.rows()}
        out = []
        for address in used | {s.address for s in slots}:
            with contextlib.suppress(ValueError):
                out.append(ipaddress.IPv4Address(urlsplit(address).hostname or ""))
        return out

    # ------------------------------------------------------------------ what stands where
    def slot(self, task: str) -> LLMSettings | None:
        """What the task was given, as a slot with its key by reference; None while it follows
        the default."""
        s = self.settings
        if task in ("chat", "background"):
            return self.svc.roles.chosen(task)
        if task == "standin":
            return self.svc.roles.own_standin()
        if task == "call":
            return self.svc.roles.on_calls()
        if task == "recall":
            m = s.memory
            if not m.embedding_base_url or m.embeddings == OFF:
                return None
            address, key = embedding_target(m, s.llm)
            model = m.embedding_model or default_model(address)
            return LLMSettings(provider="openai", model=model, base_url=address, api_key=key)
        if task == "review":
            review = s.sentinel.review
            return self.svc.app.review_llm_settings(review) if review.configured else None
        if task == "hands":
            gui = s.gui
            if not gui.model:
                return None
            provider, address = gui.provider, gui.endpoint
            if provider not in SIGN_INS and not address:
                provider, address = s.llm.provider, s.llm.endpoint
            key = gui.api_key or (s.llm.api_key if same_server(address, s.llm.address) else "")
            return LLMSettings(provider=provider, model=gui.model, base_url=address, api_key=key)
        media = getattr(s, task)
        if not media.configured:
            return None
        address = media.endpoint or s.llm.endpoint
        entry = catalogue.load().by_base_url(address)
        return LLMSettings(
            provider="openai",
            model=media.model or (entry.defaults.get(task) if entry else "") or "",
            base_url=address or None,
            api_key=media.api_key or (s.llm.api_key if same_server(address, s.llm.address) else ""),
        )

    def _source(self, slot: LLMSettings | None, task: str) -> str:
        """The provider a slot stands on, by its id in the view."""
        if slot is None:
            return ""
        if slot.provider == CHATGPT_PROVIDER:
            return CHATGPT_PROVIDER
        if slot.provider == GEMINI_OAUTH_PROVIDER:
            return "gemini"
        address = (slot.endpoint or "").rstrip("/")
        if found := self.conn.endpoints.id_for(address):
            return str(found)
        if address == self._relay():
            return ACCOUNT
        spare = self._spare()
        if spare is not None and address == (spare.endpoint or "").rstrip("/"):
            return FILE
        for other in NEEDS:
            held = slot if other == task else self.slot(other)
            if held is not None and (held.endpoint or "").rstrip("/") == address:
                return SLOT + other
        return SLOT + task

    def _tasks(self) -> list[str]:
        out = [t for t in NEEDS if t != "review" or self.settings.sentinel.review.mode != "off"]
        if not self.svc.roles.on:
            out.remove("standin")
        if not self.settings.server.voice_url:
            out.remove("call")
        return out if self.svc.app.memory is not None else [t for t in out if t != "recall"]

    # ------------------------------------------------------------------ the providers
    def _models(
        self, ids: list[str], address: str, facts: dict[str, list[str]] | None = None
    ) -> list[dict[str, Any]]:
        return [
            {"id": m, "for": narrowed(abilities(m, (facts or {}).get(m)), address)}
            for m in dict.fromkeys(ids)
        ]

    def providers(self) -> list[dict[str, Any]]:
        slots = {t: self.slot(t) for t in NEEDS}
        sources = {t: self._source(s, t) for t, s in slots.items()}
        spare = self._spare()
        rows: list[dict[str, Any]] = []

        def add(pid: str, kind: str, label: str, address: str, key: str, models: Any) -> None:
            tasks = [t for t, s in sources.items() if s == pid]
            if pid == FILE:  # it also does what nothing was chosen for
                tasks += [t for t in ("chat", "background") if self._follows_file(t)]
            listed = {m["id"] for m in models}
            for t in tasks:  # what a task uses is there, listed or not
                slot = slots[t]
                if slot is not None and slot.model and slot.model not in listed:
                    listed.add(slot.model)
                    models = [*models, *self._models([slot.model], address)]
            if pid not in ("gemini", ACCOUNT):  # the address the roles share carries the others
                for m in models:
                    if "talk" in m["for"]:
                        m["for"] = {**m["for"], "stand": m["for"]["talk"]}
            last = pid not in (FILE, ACCOUNT) and "chat" in tasks and spare is None
            fixed = pid in (FILE, ACCOUNT) or (
                pid.startswith(SLOT) and not all(self._from_app(t) for t in tasks)
            )
            where = self.svc.roles.places.of(address) or place(address)
            rows.append(
                {
                    "id": pid,
                    "kind": kind,
                    "label": label,
                    "address": address,
                    # its name in the account's list of providers (/v1/me/providers)
                    "record": self._record(pid, address),
                    "place": where,
                    "key": key,
                    "models": models,
                    "tasks": tasks,
                    # why it cannot be removed: from the config file, or the chat has nothing else
                    "keep": "config" if fixed else "chat" if last else "",
                    "check": self._checks.get(pid),
                    # when the list was read, and why it could not be the last time
                    "list": self._lists.get(pid) or {"at": 0, "code": "", "detail": ""},
                }
            )

        if self.svc.chatgpt.signed_in():
            state = self.conn.data.get("provider_sync") or {}
            ids = state.get("chatgpt_models") or self.svc.chatgpt.status()["models"]
            models = [{"id": m, "for": {"talk": "yes", "see": "yes"}} for m in ids]
            add(CHATGPT_PROVIDER, "signin", "ChatGPT", "", "signin", models)
        if self._gemini():
            models = [{"id": m, "for": {"talk": "yes", "see": "yes"}} for m in GEMINI_MODELS]
            add("gemini", "signin", GEMINI_LABEL, "", "signin", models)
        for e in self.conn.endpoints.view():
            row = self.conn.endpoints.get(e["id"]) or {}
            models = self._models(e["models"], e["base_url"], row.get("about"))
            add(e["id"], "address", e["label"], e["base_url"], e["key_source"], models)
        known = {r["id"] for r in rows}
        if self.svc.app.cloud_models_on() and (
            not self.svc.roles.on or ACCOUNT in sources.values()
        ):
            add(ACCOUNT, "account", "Puck Server", self._relay(), "signin", self._account_models())
        if spare is not None and spare.address and not self.conn.endpoints.id_for(spare.endpoint):
            seen = self._seen.get(spare.address) or {}
            ids = [spare.model, *(seen.get("models") or [])]
            models = self._models(ids, spare.address, seen.get("about"))
            key = "config" if self._key(spare.api_key) else "none"
            add(FILE, "file", self._host_name(spare.address), spare.address, key, models)
        for source in dict.fromkeys(sources.values()):
            if source.startswith(SLOT) and source not in known:
                slot = slots[source.removeprefix(SLOT)]
                assert slot is not None
                seen = self._seen.get(slot.address) or {}
                models = self._models(seen.get("models") or [], slot.address, seen.get("about"))
                label = self._host_name(slot.address)
                add(
                    source,
                    "address",
                    label,
                    slot.address,
                    self.conn._key_source(slot.api_key),
                    models,
                )
        return rows

    def _record(self, pid: str, address: str) -> str:
        sync = self.svc.hub.providers
        if pid == CHATGPT_PROVIDER:
            url = sync.share_url()
            return sync_id(url)[0] if url else ""
        if pid == ACCOUNT or not address:
            return ""
        return sync._rid(self.conn.endpoints.get(pid) or {"base_url": address})

    def _follows_file(self, task: str) -> bool:
        if self.slot(task) is not None:
            return False
        return task == "chat" or self.svc.roles.on or self.slot("chat") is None

    def _account_models(self) -> list[dict[str, Any]]:
        out = []
        for m in self.svc.hub.models or []:
            kind = _modality(m)
            fits = {"talk": "yes", "see": "unknown"} if kind == "chat" else {kind: "yes"}
            if "image" in ((m.get("architecture") or {}).get("input_modalities") or []):
                fits["see"] = "yes"
            out.append({"id": str(m["id"]), "for": fits})
        return out

    def _from_app(self, task: str) -> bool:
        key = {
            "chat": "llm",
            "background": "background_model",
            "standin": "standin_model",
            "recall": "embeddings",
            "hands": "gui",
            "review": "sentinel_review",
            "call": "call_model",
        }.get(task, task)
        return bool(self.conn.data.get(key))

    def _provider(self, pid: str) -> dict[str, Any]:
        found = next((p for p in self.providers() if p["id"] == pid), None)
        if found is None:
            raise Refused("no_provider")
        return found

    # ------------------------------------------------------------------ the tasks
    def _default(self, task: str) -> tuple[str, str]:
        """``(provider label, model)`` of a task that was given nothing of its own; ("", "")
        when nothing does it then."""
        roles = self.svc.roles
        if task in ("chat", "background", "standin"):
            spare = self._spare()
            if task == "background" and not roles.on:
                return self._default_or("chat")
            return (self._label(spare), spare.model) if spare is not None else ("", "")
        if task == "recall":
            chat, emb = self.settings.llm, self.svc.app.embedder
            known = emb is not None and emb.base_url == chat.address and emb.available is False
            if known or not chat.address or any(h in chat.address for h in KNOWN_WITHOUT):
                return "", ""
            return self._label(chat), default_model(chat.address)
        if task == "hands":
            where, model = self.svc.app.hands_choice(default_only=True)
            return ("Puck Server" if where == "cloud" else self._label(self.settings.llm)), model
        if task in ("review", "call"):
            return self._default_or("chat")
        used = self.svc.providers.slots().get(task)
        if not used or (task == "video" and not self._clips()):
            return "", ""
        if used["provider"] == catalogue.CLOUD_PROVIDER:
            return "Puck Server", used["model"]
        entry = catalogue.load().get(used["provider"])
        label = entry.name if entry is not None and entry.id != "custom" else ""
        return label or self._label(self.settings.llm), used["model"]

    def _default_or(self, task: str) -> tuple[str, str]:
        slot = self.slot(task)
        return (self._label(slot), slot.model) if slot is not None else self._default(task)

    def _clips(self) -> bool:
        ep = self.svc.avatar.endpoint()
        return bool(ep is not None and ep.clips)

    def _label(self, slot: LLMSettings) -> str:
        """As :meth:`providers` names it."""
        if slot.provider == CHATGPT_PROVIDER:
            return "ChatGPT"
        if slot.provider == GEMINI_OAUTH_PROVIDER:
            return GEMINI_LABEL
        if (slot.endpoint or "").rstrip("/") == self._relay():
            return "Puck Server"
        endpoints = self.conn.endpoints
        row = endpoints.get(endpoints.id_for(slot.endpoint)) or {}
        return str(row.get("label") or "") or self._host_name(slot.address)

    @staticmethod
    def _host_name(address: str) -> str:
        # the catalogue knows a local server by its host alone, whatever runs there
        entry = catalogue.load().by_base_url(address) if place(address) == "internet" else None
        return entry.name if entry is not None else host_label(address)

    def _task(self, task: str, rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
        slot = self.slot(task)
        source = self._source(slot, task)
        off = task == "recall" and self.settings.memory.embeddings == "off"
        provider, model = (
            (self._label(slot), slot.model) if slot is not None else self._default(task)
        )
        by_itself = self._default(task)
        address = (slot.endpoint or "").rstrip("/") if slot is not None else ""
        view: dict[str, Any] = {
            "id": task,
            "needs": NEEDS[task],
            "source": OFF if off else source,
            "provider": "" if off else provider,
            "model": "" if off else model,
            # who does it when nothing is chosen
            "automatic": {"provider": by_itself[0], "model": by_itself[1]},
            # untried | checking | ok | failed | none (nothing does it) | off
            "state": OFF if off else "untried" if model else "none",
            "code": "",
            "detail": "",
            "fit": "yes",
            # who steps in when it does not answer, and whether that is so right now
            "standin": None,
            "standin_answers": False,
            # the provider's list does not name the model, and it has not answered since
            "unlisted": False,
        }
        if task == "speak":
            speak = self.settings.speak
            known = self._voices.get((address, slot.model if slot is not None else ""), {})
            view.update(voice=speak.voice, speed=speak.speed, voices=known.get("names", []))
            view["has_speed"] = known.get("speed", True)
            vendor = speech_vendors.at(address)
            # what a person reads for a voice, where that is not what a request names
            view["voice_names"] = known.get("shown", {})
            view["speeds"] = list(vendor.speeds) if vendor is not None else []
            # a vendor's voices are asked for when somebody looks at them (``op: voices``)
            view["voices_wait"] = vendor is not None and not view["voices"]
            view["goes_to"] = provider if address and place(address) == "internet" else ""
        if task == "chat":
            view["effort"] = self.svc.roles.effort()
        view["standin_held"] = None  # on the internet, and not allowed to step in for this one
        if off:
            return view
        if slot is not None and source in rows:
            found = next((m for m in rows[source]["models"] if m["id"] == slot.model), None)
            view["fit"] = (found or {"for": {}})["for"].get(NEEDS[task], "no")
        if (check := self._checks.get(task)) and check["what"] == self._mark(task):
            view.update({k: check[k] for k in ("state", "code", "detail")})
        roles = self.svc.roles
        used = self.slot("chat") if slot is None and task == "call" else slot
        if used is None and roles.own_standin() is not None and self._follows_file(task):
            used = self._spare()
        if task in TALKS and roles.on and used is not None:
            other = self._steps_in()
            chat = self.slot("chat") if slot is not None and task == "call" else None
            if chat and not roles._resting(chat) and roles._mark(chat) != roles._mark(used):
                other = chat  # as in the chat, before the stand-in
            if other is not None and roles._mark(other) == roles._mark(used):
                other = None
            if other is not None and roles.keeps_home(used, other):
                view["standin_held"] = {"provider": self._label(other), "model": other.model}
                other = None
            if other is not None:
                view["standin"] = {"provider": self._label(other), "model": other.model}
            # what happened in use says more than a check from before
            if why := roles._resting(used):
                if view["state"] != "checking":
                    self._checks.pop(task, None)
                view.update(state="failed", detail=why, standin_answers=other is not None)
                view["code"] = view["code"] or _http_code(why)
            elif roles.answered(used) and view["state"] != "checking":
                view.update(state="ok", code="", detail="")
        emb = self.svc.app.embedder
        if task == "recall" and emb is not None and view["state"] != "checking":
            if emb.available:
                view.update(state="ok", code="", detail="")
            elif emb.available is False and emb.base_url and slot is not None:
                view.update(state="failed", detail=emb.reason)
                view["code"] = view["code"] or _http_code(emb.reason)
        if (now := self._in_use(task)) is not None:
            view["unlisted"] = view["state"] != "ok" and self._name_of(now) in self._gone
        return view

    def _mark(self, task: str) -> str:
        """What a task uses, to tell whether a check still speaks of it."""
        slot = self.slot(task)
        if slot is None:
            return "|".join(("", *self._default(task)))
        voice = f"|{self.settings.speak.voice}" if task == "speak" else ""
        return f"{slot.provider}|{slot.address}|{slot.model}{voice}"

    def view(self, speech: bool = True, standin: bool = True, call: bool = True) -> dict[str, Any]:
        """``speech``: with the tasks for speech, ``standin``: with the choice of who steps in,
        ``call``: with the model for calls. An app from before them has no words for them, so it is only given them when it says that
        it knows them."""
        providers = self.providers()
        rows = {p["id"]: p for p in providers}
        if not call:
            for row in providers:
                row["tasks"] = [t for t in row["tasks"] if t != "call"]
        index = self._index()
        emb = index.status() if index is not None else {}
        signin = self.svc.chatgpt.status()
        return {
            "on": True,
            "usage": self._usage(),
            "providers": providers,
            "tasks": [
                self._task(t, rows)
                for t in self._tasks()
                if (speech or t not in SPEECH)
                and (standin or t != "standin")
                and (call or t != "call")
            ],
            # the providers' lists are being read again right now
            "reading": self._reading is not None and not self._reading.done(),
            "vendors": [
                {
                    "id": p.id,
                    "name": p.name,
                    "key_url": p.key_url_global or p.key_url,
                    # two places with keys of their own: ``region`` "global" or "cn"
                    "regions": bool(p.base_url_global),
                }
                for p in catalogue.load().providers
                if self._vendor_address(p)
            ]
            + [
                {"id": v.id, "name": v.name, "key_url": v.key_url, "regions": False}
                for v in speech_vendors.VENDORS
            ],
            "signin": {
                "pending": signin["pending"],
                "url": signin.get("url", ""),
                "paste": signin["pending"] and not signin.get("port_bound", True),
                # given up by the person: no failure
                "error": "" if signin.get("error_code") == "cancelled" else signin.get("error", ""),
            },
            "recall": {
                **self._recall,
                "indexed": emb.get("indexed", 0),
                "memories": emb.get("total", 0),
            },
            "scan": self.scan.view(),
            # a model on the internet may step in for one at home
            "standin_internet": self.svc.roles.internet_ok,
            "chat": self._chat_view(),
        }

    def _usage(self) -> dict[str, Any]:
        """What the models were asked and what it took (:mod:`nanomuse.llm.usage_log`). The page is
        asked for again and again while something runs: the file is read only when it has grown."""
        path = self.settings.data_dir / usage_log.FILE
        try:
            there = path.stat()
        except OSError:
            return {}
        now = (there.st_size, there.st_mtime_ns, datetime.now().date())
        if self._counted is None or self._counted[0] != now:
            self._counted = (now, usage_log.overview(path))
        return self._counted[1]

    def _chat_view(self) -> dict[str, Any] | None:
        """How the chat's provider is reached; None while the config file's model has it."""
        if not self.conn.data.get("llm"):
            return None
        llm = self.settings.llm
        return {"proxy": mask_proxy(llm.proxy), "tool_mode": llm.tool_mode or "auto"}

    def _index(self) -> Any:
        memory = self.svc.app.memory
        return memory.index if memory is not None else None

    @staticmethod
    def _vendor_address(p: catalogue.Provider, region: str = "global") -> str:
        """Where a catalogue vendor is asked the way this server speaks; "" for the ones that
        are no vendor (a local server, *custom*)."""
        address = (p.base_url_global if region == "global" else "") or p.base_url
        host = (urlsplit(address).hostname or "").lower()
        if not host or place(address) != "internet":
            return ""
        if compatible := COMPATIBLE.get(host):
            return compatible
        return address if catalogue.protocol_provider(p.protocol) is not None else ""

    # ------------------------------------------------------------------ the changes
    async def act(self, body: dict[str, Any]) -> dict[str, Any]:
        """One change, named by ``op``; the view afterwards, with ``error`` when it was refused."""
        ops = {
            "choose": self._choose,
            "check": self._check,
            "connect": self._connect,
            "change": self._change,
            "remove": self._remove,
            "signin": self._signin,
            "recall": self._read_again,
            "scan": self._scan,
            "chat": self._chat,
            "voice": self._voice,
            "voices": self._voices_looked_at,
            "effort": self._effort,
            "standin_internet": self._standin_internet,
            "thread": self._thread,
        }
        op = ops.get(str(body.get("op") or ""))
        if op is None:
            raise ValueError("no such change")
        await self.svc.roles.look_around()  # what follows depends on where the models are
        self.svc.roles.forget_refused()  # before another model is chosen
        error = None
        try:
            await op(body)
        except Refused as exc:
            error = {"code": exc.code, "detail": exc.detail}
        except ChatGPTError as exc:
            pasted = exc.code in ("bad_callback", "state_mismatch")
            error = {"code": "callback" if pasted else "other", "detail": str(exc)[:300]}
        except ValueError as exc:
            error = {"code": "other", "detail": str(exc)[:300]}
        self.svc.chat_models.settle()
        knows = {k: body.get(k) is not False for k in ("speech", "standin", "call")}
        view = {**self.view(**knows), "error": error}
        if body.get("op") == "thread":
            chat = self.svc.chat_models.find(str(body.get("chat") or ""))
            view["thread"] = self.svc.chat_models.view(chat) if chat is not None else None
        return view

    async def _choose(self, body: dict[str, Any]) -> None:
        """``task``, ``source`` ("" for the default, ``off`` for recall), ``model``;
        ``consent`` when the memories go to the internet from now on. With the chat, a memory
        search that nobody chose a provider for moves along: ``recall`` = ``off`` changes the
        chat and turns that search off."""
        task = str(body.get("task") or "")
        source = str(body.get("source") or "")
        model = str(body.get("model") or "").strip()[:200]
        if task not in self._tasks():
            raise Refused("no_task")
        before = self._source(self.slot(task), task)
        address = ""
        if source and source != OFF:
            row = self._provider(source)
            fits = next((m["for"] for m in row["models"] if m["id"] == model), None)
            if fits is None:
                raise Refused("no_model")
            if NEEDS[task] not in fits:
                raise Refused("unfit")
            address = row["address"]
            spare = self._spare() if task == "standin" and source == FILE else None
            if spare is not None and spare.model == model:
                source = ""  # it does that anyway, as the file has it
            told = task in SPEECH and source == before  # said when it was chosen
            asks = task == "recall" or (task in SPEECH and not told)
            if asks and place(address) == "internet" and body.get("consent") is not True:
                raise Refused("consent", row["label"])
        elif source == OFF and task != "recall":
            raise Refused("no_provider")
        elif not source and task == "chat":
            if (spare := self._spare()) is None:
                raise Refused("no_standin")
            address = spare.address
        elif not source and task == "recall":
            chat = self.settings.llm.address
            if chat and place(chat) == "internet" and body.get("consent") is not True:
                raise Refused("consent", self._label(self.settings.llm))

        async def change() -> None:
            await self._give(task, source, model, before)

        if task == "chat":
            after = self._texts_go() if source == before else self._texts_go(chat=address)
            await self._moving(after, body, change)
            return
        await change()
        if task == "recall":
            await self._recall_moved(source != OFF)

    async def _give(self, task: str, source: str, model: str, before: str) -> None:
        if before.startswith(SLOT) and source != before:
            self._adopt(before)
        if (source == FILE or source.startswith(SLOT)) and source != before:
            source = self._adopt(source)
        if source == ACCOUNT and task == "chat":
            await self.svc.hub.use_as_model(model)
        else:
            self._set(task, source, model, keep=bool(source) and source == before)
        if task == "speak":
            # a voice belongs to its service
            self._set_voice(self.settings.speak.voice if source == before else "", None)
            await self._voices_of_choice(looked_at=False)
        self._checks.pop(task, None)

    async def _standin_internet(self, body: dict[str, Any]) -> None:
        """``allow``: whether a model on the internet may step in for one at home."""
        if not isinstance(body.get("allow"), bool):
            raise ValueError("allow is true or false")
        self.svc.roles.allow_internet(body["allow"])

    async def _effort(self, body: dict[str, Any]) -> None:
        """``level``, how long the chat's model thinks before it answers; "" for automatic."""
        level = str(body.get("level") or "")
        if level and level not in self.svc.roles.effort()["levels"]:
            raise Refused("no_level")
        self.svc.roles.choose_effort(level)
        self._checks.pop("chat", None)

    async def _thread(self, body: dict[str, Any]) -> None:
        """The model of one ``chat``: ``source`` ("" for the choice above) and ``model``. Without
        a ``source`` nothing changes, and the answer's ``thread`` says how it is."""
        chat = self.svc.chat_models.find(str(body.get("chat") or ""))
        if chat is None:
            raise Refused("no_chat")
        if "source" not in body:
            return
        source, model = str(body["source"] or ""), str(body.get("model") or "").strip()[:200]
        if source:
            fits = {m["id"]: m["for"] for m in self._provider(source)["models"]}
            if model not in fits:
                raise Refused("no_model")
            if "talk" not in fits[model]:
                raise Refused("unfit")
            if source == FILE or source.startswith(SLOT):
                source = self._adopt(source)
        self.svc.chat_models.set(chat, source, model)

    async def _voice(self, body: dict[str, Any]) -> None:
        """``voice``, a name the service knows ("" for its own choice), and ``speed``."""
        speed = body.get("speed")
        self._set_voice(
            str(body.get("voice") or "").strip(), speed if isinstance(speed, int | float) else None
        )
        self._name_a_voice()

    def _set_voice(self, voice: str, speed: float | None) -> None:
        if self.settings.speak.configured:
            self.conn.set_media("speak", {"voice": voice, "speed": speed})

    # ------------------------------------------------------------------ where the memories go
    def _texts_go(self, chat: str | None = None) -> str:
        """The address the memories' texts are sent to, "" for none. ``chat``: were the chat's
        model there; a memory search with no provider of its own goes along with it."""
        m = self.settings.memory
        if self.svc.app.memory is None or m.embeddings == OFF:
            return ""
        if m.embedding_base_url:
            return str(m.embedding_base_url)
        address = self.settings.llm.address if chat is None else chat
        return "" if any(h in address for h in KNOWN_WITHOUT) else str(address)

    async def _moving(
        self,
        after: str,
        body: dict[str, Any],
        change: Callable[[], Awaitable[None]],
        always: bool = False,
    ) -> None:
        """Makes a change that lets the memories' texts go to ``after``. To another server on
        the internet only with ``consent``, or not at all with ``recall`` = ``off``; there (and
        everywhere with ``always``) every memory is read in again."""
        now = self._texts_go()
        moves = bool(after) and not (now and same_server(now, after))
        public = moves and place(after) == "internet"
        off = public and body.get("recall") == OFF
        if public and not off and body.get("consent") is not True:
            raise Refused("consent", self._name_at(after))
        if not off:
            await change()
            if moves and (public or always):
                await self._recall_moved(True)
            return
        # off before the change, so that nothing is sent in between; as it was if that fails
        mode = self.settings.memory.embeddings
        self.conn.set_embeddings({"mode": OFF})
        try:
            await change()
        except BaseException:
            self.conn.set_embeddings({"mode": mode})
            raise
        self._set("recall", OFF, "")
        await self._recall_moved(False)

    async def _recall_moved(self, read: bool) -> None:
        self._checks.pop("recall", None)
        await self._stop_recall()
        self._recall = {"state": "idle", "done": 0, "total": 0}
        if read:
            self._start_recall()

    def _name_at(self, address: str) -> str:
        return self._label(LLMSettings(provider="openai", model="", base_url=address))

    def _set(self, task: str, source: str, model: str, keep: bool = False) -> None:
        """Write a choice into the task's own slot. ``keep``: the provider stays, only the
        model changes, whatever the slot's address and key look like."""
        conn = self.conn
        fields: dict[str, Any] = {}
        if keep:
            fields = {"model": model}
        elif source in (CHATGPT_PROVIDER, "gemini"):
            name = CHATGPT_PROVIDER if source == CHATGPT_PROVIDER else GEMINI_OAUTH_PROVIDER
            fields = {"provider": name, "model": model, "base_url": "", "api_key": ""}
        elif source == ACCOUNT:
            ref = "{{vault:" + CLOUD_KEY + "}}"
            fields = {
                "provider": "openai",
                "model": model,
                "base_url": self._relay(),
                "api_key": ref,
            }
        elif source and source != OFF:
            fields = {"endpoint": source, "model": model}
        clear = {"provider": "", "model": "", "base_url": "", "api_key": ""}
        if task == "background":
            self.svc.roles.choose(task, source, model, checked=True)
        elif task == "standin":
            self.svc.roles.choose_standin(source, model)
        elif task == "call":
            self.svc.roles.choose_for_calls(source, model)
        elif task == "chat":
            if not source:
                self.svc.roles.choose(task, "", "")
            elif not keep and source not in (CHATGPT_PROVIDER, "gemini"):
                conn.set_llm(fields)
            else:
                # a sign-in has no key: nothing to remove from the vault for it
                conn.set_llm({k: v for k, v in fields.items() if k in ("provider", "model")})
            self.svc.roles.forget()
        elif task == "recall":
            if source == OFF:
                conn.set_embeddings({"mode": OFF, "model": "", "base_url": "", "api_key": ""})
                return
            mode = "auto" if self.settings.memory.embeddings == OFF else None
            conn.set_embeddings({"mode": mode, **(fields or {**clear})})
        elif task == "hands":
            conn.set_gui(fields or clear)
        elif task == "review":
            if "endpoint" in fields:
                fields = {**conn.endpoints.slot_fields(source), "model": model}
            self.svc.update_settings({"sentinel_review": fields or clear})
        else:
            conn.set_media(task, fields or clear)
            if not fields:
                # said here, so that a choice in the config file is not back after a restart
                conn.data[task] = clear
                conn._save()

    def _adopt(self, source: str) -> str:
        """An address that stood in one slot, or in the config file, as a row of the endpoint
        list: the same address, the same key under a name of its own. Every slot stays as it is."""
        slot = self._spare() if source == FILE else self.slot(source.removeprefix(SLOT))
        if slot is None:
            raise Refused("no_provider")
        endpoints = self.conn.endpoints
        address = (slot.endpoint or slot.address).rstrip("/")
        if found := endpoints.id_for(address):
            return str(found)
        seen = self._seen.get(slot.address) or {}
        pid = endpoints._new_id()
        row = {
            "id": pid,
            "label": self._host_name(address),
            "base_url": address,
            "api_key": "",
            "models": list(
                dict.fromkeys([*([slot.model] if slot.model else []), *(seen.get("models") or [])])
            ),
            "about": seen.get("about") or {},
            "at": int(time.time()),
        }
        if key := self._key(slot.api_key):
            self.svc.app.vault.set(key_name(pid), key)
            row["api_key"] = "{{vault:" + key_name(pid) + "}}"
        endpoints._write([*endpoints.rows(), row])
        return pid

    # ------------------------------------------------------------------ connecting
    async def _connect(self, body: dict[str, Any]) -> None:
        """``vendor`` (a catalogue id) or ``address``, with ``key``, ``label``, ``models``."""
        key = str(body.get("key") or "").strip()
        address, label = str(body.get("address") or "").strip(), str(body.get("label") or "")
        typed = own = typed_model_ids(body.get("models"))
        if vendor := str(body.get("vendor") or ""):
            entry = catalogue.load().get(vendor)
            if (speaker := speech_vendors.by_id(vendor)) is not None:
                address, name = speaker.address, speaker.name
            elif entry is not None:
                address = self._vendor_address(entry, str(body.get("region") or "global"))
                name = entry.name
                typed = typed or [m for m in dict.fromkeys(entry.defaults.values()) if m]
            if not address:
                raise Refused("no_provider")
            if not key:
                raise Refused("key_needed")
            label = label or name
        if not address:
            raise Refused("address_needed")
        if "://" not in address and place("http://" + address) != "internet":
            address = "http://" + address  # nobody has a certificate for a box at home
        address = self.conn.endpoints._check_url(address)
        if any(
            self.conn.endpoints._same(r.get("base_url"), address)
            for r in self.conn.endpoints.rows()
        ):
            raise Refused("known")
        models, about = await self._list(address, key, typed)
        await self.conn.endpoints.add(
            {"base_url": address, "label": label, "api_key": key, "models": own},
            models=models,
            about=about,
        )

    async def _list(
        self, address: str, key: str, known: list[str]
    ) -> tuple[list[str], dict[str, list[str]]]:
        """The models at an address (``known`` first) and what the server says about them.
        One that keeps no list is taken with the known ones; refused when there are none."""
        if (vendor := speech_vendors.at(address)) is not None:
            try:
                about = await vendor.models(
                    speech.vendor_send(vendor, address, key, self.transport)
                )
            except speech.SpeechError as exc:
                raise Refused(exc.code, exc.detail) from None
            except (ValueError, KeyError, AttributeError) as exc:
                raise Refused("other", type(exc).__name__) from None
            return list(about), about
        models, error = await fetch_models(address, key, transport=self.transport)
        code = _list_code(error)
        if code == "key" and key and urlsplit(address).hostname == "api.anthropic.com":
            models = await self._anthropic_list(address, key)
        if not models:
            if code != "no_list" or not known:
                raise Refused(code, error)
            return known, {}
        models = list(dict.fromkeys([*known, *models]))
        async with httpx.AsyncClient(
            follow_redirects=False, trust_env=place(address) == "internet", transport=self.transport
        ) as client:
            return models, await read_facts(address, key, models, client)

    async def _anthropic_list(self, address: str, key: str) -> list[str]:
        """The one vendor whose model list wants the key under another name than its chat."""
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        try:
            async with httpx.AsyncClient(
                follow_redirects=False, timeout=8.0, transport=self.transport
            ) as client:
                r = await client.get(f"{address}/models", headers=headers)
                return _model_ids(r.json()) if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return []

    def _note_models(self, pid: str, models: list[str], about: dict[str, list[str]]) -> None:
        endpoints = self.conn.endpoints
        endpoints._write(
            [
                {**r, "models": models, "about": about} if r.get("id") == pid else r
                for r in endpoints.rows()
            ]
        )

    async def _change(self, body: dict[str, Any]) -> None:
        """``provider`` with a new ``label``, ``address`` or ``key`` ("" removes the key).
        ``consent`` and ``recall`` as in :meth:`_choose`, when the memory search uses it."""
        pid = str(body.get("provider") or "")
        row = self._provider(pid)
        if row["kind"] != "address":
            raise Refused("no_provider")
        after = self._texts_go()
        if body.get("address"):
            endpoints = self.conn.endpoints
            url = endpoints._check_url(str(body["address"]))
            speaks = set(SPEECH) & set(row["tasks"]) and not same_server(url, row["address"])
            if speaks and place(url) == "internet" and body.get("consent") is not True:
                raise Refused("consent", self._name_at(url))
            if not endpoints._same(url, row["address"]):
                endpoints._check_unique(url, except_id=pid)
            own = self.settings.memory.embedding_base_url
            if endpoints._same(own or self.settings.llm.address, row["address"]):
                after = url if own and after else self._texts_go(chat=url)

        async def change() -> None:
            await self._rewrite(self._adopt(pid) if pid.startswith(SLOT) else pid, body)

        await self._moving(after, body, change, always=True)
        self._checks.pop(pid, None)
        if "speak" in row["tasks"] and (body.get("key") is not None or body.get("address")):
            slot = self.slot("speak")
            for address in {row["address"], (slot.endpoint or "") if slot is not None else ""}:
                for known in [k for k in self._voices if k[0] == address.rstrip("/")]:
                    del self._voices[known]  # they were another account's, perhaps
            await self._voices_of_choice(looked_at=bool(body.get("key")))

    async def _rewrite(self, pid: str, body: dict[str, Any]) -> None:
        fields = {
            "label": body.get("label"),
            "base_url": body.get("address"),
            "api_key": body.get("key"),
        }
        old = self.conn.endpoints.get(pid) or {}
        if fields["base_url"] and fields["api_key"] is None:
            if not same_server(
                self.conn.endpoints._check_url(str(fields["base_url"])), old["base_url"]
            ):
                fields["api_key"] = ""  # the key was for the server of before
        await self.conn.endpoints.update(pid, {k: v for k, v in fields.items() if v is not None})

    async def _remove(self, body: dict[str, Any]) -> None:
        """``provider``, with ``tasks``: the ones the person was told still use it. Another
        list than today's is refused, so nothing changes that was not said. ``consent`` and
        ``recall`` as in :meth:`_choose`, when the chat goes back to a model on the internet."""
        pid = str(body.get("provider") or "")
        row = self._provider(pid)
        if row["keep"]:
            raise Refused("needed" if row["keep"] == "chat" else "config")
        told = set(row["tasks"])
        if body.get("call") is False:
            told.discard("call")  # an app without a word for it was not told
        if set(body.get("tasks") or []) != told:
            raise Refused("in_use")
        after = self._texts_go()
        if "chat" in row["tasks"] and "recall" not in row["tasks"]:
            spare = self._spare()
            after = self._texts_go(chat=spare.address if spare is not None else "")

        async def change() -> None:
            await self._take_away(pid, row)

        await self._moving(after, body, change)

    async def _take_away(self, pid: str, row: dict[str, Any]) -> None:
        for task in row["tasks"]:
            # not back to the default: that could send the memories somewhere nobody chose
            self._set(task, OFF if task == "recall" else "", "")
            self._checks.pop(task, None)
        if pid == CHATGPT_PROVIDER:
            await self.svc.chatgpt.logout()
        elif pid == "gemini":
            GeminiStore.in_dir(self.svc.data_dir).delete()
        elif not pid.startswith(SLOT):
            self.conn.endpoints.remove(pid)
        elif "chat" in row["tasks"]:
            self.svc.app.vault.delete(LLM_KEY)
        self._checks.pop(pid, None)
        self.conn._publish()

    async def _signin(self, body: dict[str, Any]) -> None:
        """The ChatGPT sign-in: starts one, or takes the address (``url``) the browser ended
        on, or gives up (``stop``)."""
        if body.get("stop"):
            await self.svc.chatgpt.cancel()
        elif url := str(body.get("url") or "").strip():
            self.svc.chatgpt.callback(url)
        else:
            await self.svc.chatgpt.login()

    async def _chat(self, body: dict[str, Any]) -> None:
        """How the chat's provider is reached: ``proxy``, ``tool_mode``."""
        if self._chat_view() is None:
            raise Refused("config")
        self.conn.set_llm({k: body.get(k) for k in ("proxy", "tool_mode")})

    # ------------------------------------------------------------------ checking
    async def _check(self, body: dict[str, Any]) -> None:
        """``task``: does its model answer? ``provider``: is it there, and which models?"""
        if task := str(body.get("task") or ""):
            if task not in self._tasks():
                raise Refused("no_task")
            what, run = task, self._try_task(task)
        else:
            row = self._provider(str(body.get("provider") or ""))
            what, run = row["id"], self._try_provider(row)
        mark = self._mark(task) if task else what
        if (self._checks.get(what) or {}).get("state") == "checking":
            run.close()
            return
        self._checks[what] = {"what": mark, "state": "checking", "code": "", "detail": ""}

        async def go() -> None:
            state, code, detail = "failed", "other", ""
            try:
                code, detail = await asyncio.wait_for(run, CHECK_S)
                state = "ok"
            except Refused as exc:
                code, detail = exc.code, exc.detail
            except Exception as exc:  # noqa: BLE001 - every kind is the check's result
                code = _CODES.get(describe_failure(exc)[0], "other")
                detail = f"{type(exc).__name__}: {str(exc).strip()[:300]}"
            if self._checks.get(what, {}).get("what") == mark:  # not chosen anew meanwhile
                self._checks[what] = {"what": mark, "state": state, "code": code, "detail": detail}

        spawn(go(), f"checking the model for {what}")

    async def _try_provider(self, row: dict[str, Any]) -> tuple[str, str]:
        if row["kind"] == "signin":
            if row["id"] == CHATGPT_PROVIDER:
                usage = await self.svc.chatgpt.usage()
                if usage.get("error"):
                    raise Refused("signin", str(usage["error"])[:300])
            return "listed", str(len(row["models"]))
        slot: LLMSettings | None
        if row["id"] == FILE:
            slot = self._spare()
        elif row["id"].startswith(SLOT):
            slot = self.slot(row["id"].removeprefix(SLOT))
        else:
            ref = CLOUD_KEY if row["id"] == ACCOUNT else key_name(row["id"])
            saved = self.conn.endpoints.get(row["id"]) or {"api_key": "{{vault:" + ref + "}}"}
            slot = LLMSettings(base_url=row["address"], api_key=str(saved.get("api_key") or ""))
        if slot is None:
            raise Refused("no_provider")
        typed = [str(m) for m in (self.conn.endpoints.get(row["id"]) or {}).get("typed") or []]
        models, about = await self._list(row["address"], self._key(slot.api_key), typed)
        self._keep(row["id"], slot, models, about)
        self._lists[row["id"]] = {"at": int(time.time()), "code": "", "detail": ""}
        return "listed", str(len(models))

    def _keep(
        self, pid: str, slot: LLMSettings, models: list[str], about: dict[str, list[str]]
    ) -> None:
        """A list as it was read, unless its provider changed meanwhile or nothing is new."""
        row = self.conn.endpoints.get(pid)
        if row is not None:
            now = (str(row.get("base_url") or "").rstrip("/"), str(row.get("api_key") or ""))
            if now != ((slot.endpoint or "").rstrip("/"), slot.api_key):
                return
            old, known = row.get("models") or [], row.get("about") or {}
            if set(old) != set(models) or known != about:
                self._note_models(pid, models, about)
        elif pid == FILE or pid.startswith(SLOT):
            new = {"models": models, "about": about}
            if self._seen.get(slot.address) != new:
                used = {p["address"].rstrip("/") for p in self.providers()} | {slot.address}
                kept = {a: s for a, s in self._seen.items() if a.rstrip("/") in used}
                self.conn.data[SEEN_KEY] = {**kept, slot.address: new}
                self.conn._save()

    # ------------------------------------------------------------------ the lists by themselves
    def opened(self, **knows: bool) -> dict[str, Any]:
        """The page for somebody who looks at it: the lists are read again, unless that was
        just done, and the page does not wait for it."""
        if self._read_at is None or time.monotonic() - self._read_at >= LISTS_S:
            self.read_lists()
        return self.view(**knows)

    def tick(self) -> None:
        """From the scheduler, twice a minute: the daily reading, and what is still to be said."""
        due = (
            self._made_at + LISTS_FIRST_S
            if self._read_at is None
            else self._read_at + LISTS_DAILY_S
        )
        if time.monotonic() >= due:
            self.read_lists()
        spawn(self.svc.roles.look_around(), "looking up where the models are")
        self._tell()

    def read_lists(self) -> None:
        if self._reading is None or self._reading.done():
            self._read_at = time.monotonic()
            self._reading = spawn(self._read_all(), "reading the model lists")

    async def _read_all(self) -> None:
        async def one(row: dict[str, Any]) -> tuple[str, set[str]] | None:
            pid, code, detail = row["id"], "other", ""
            before = self._lists.get(pid) or {}
            try:
                listed = await asyncio.wait_for(self._listed(row), CHECK_S)
                self._lists[pid] = {"at": int(time.time()), "code": "", "detail": ""}
                return None if listed is None else (pid, listed)
            except Refused as exc:
                code, detail = exc.code, exc.detail
                if code == "no_list":
                    return None  # it keeps none, and that is all right
            except Exception as exc:  # noqa: BLE001 - the list of before stays
                code, detail = _CODES.get(describe_failure(exc)[0], "other"), type(exc).__name__
            self._lists[pid] = {"at": before.get("at", 0), "code": code, "detail": detail}
            return None

        read = await asyncio.gather(*(one(row) for row in self.providers()))
        await self._voices_of_choice(looked_at=False)
        self._compare(dict(r for r in read if r is not None))
        self.svc.chat_models.settle()
        self._tell()

    async def _listed(self, row: dict[str, Any]) -> set[str] | None:
        """Reads one provider's list; the models in it, None where there is nothing to read."""
        pid = row["id"]
        if pid == CHATGPT_PROVIDER:
            models = await self.svc.chatgpt.listed()
            if not models:
                raise Refused("unreachable")
            state = self.conn.data.setdefault("provider_sync", {})
            new = {"chatgpt_models": models, "chatgpt_about": self.svc.chatgpt.about()}
            if any(state.get(k) != v for k, v in new.items()):
                state.update(new)
                self.conn._save()
        elif pid == ACCOUNT:
            await self.svc.hub.refresh_chat_models()
        elif row["kind"] == "signin":
            return None  # Gemini's sign-in has no list to ask for
        else:
            await self._try_provider(row)
        if pid == CHATGPT_PROVIDER:
            return set(models)
        if pid == ACCOUNT:
            return {str(m["id"]) for m in self.svc.hub.models or []}
        # without what only a task put there
        saved = self.conn.endpoints.get(pid) or self._seen.get(row["address"]) or {}
        return {str(m) for m in saved.get("models") or []}

    def _in_use(self, task: str) -> LLMSettings | None:
        """What does the task now, when it is a model of a provider that is named here."""
        if (slot := self.slot(task)) is not None:
            return slot if slot.model else None
        return (
            self._spare() if task in ("chat", "background") and self._follows_file(task) else None
        )

    @staticmethod
    def _name_of(slot: LLMSettings) -> tuple[str, str]:
        return (slot.endpoint or slot.provider).rstrip("/"), slot.model

    def _answered(self, task: str) -> bool:
        check = self._checks.get(task) or {}
        return check.get("code") == "answers" and check.get("what") == self._mark(task)

    def _compare(self, read: dict[str, set[str]]) -> None:
        """Which models in use are missing from the lists just read."""
        told = self.conn.data.get(TOLD_KEY)
        told = told if isinstance(told, dict) else {}
        used: set[tuple[str, str]] = set()
        for task in self._tasks():
            slot = self._in_use(task)
            if slot is None:
                continue
            name = self._name_of(slot)
            used.add(name)
            source = self._source(slot, task)
            if source not in read:
                continue
            # Ollama leaves the usual tag out when it is asked, and names it in its list
            there = {slot.model, f"{slot.model}:latest", slot.model.removesuffix(":latest")}
            works = self.svc.roles.answered(slot) or self._answered(task)
            if there & read[source] or works:
                self._gone.discard(name)
                self._untold.pop(name, None)
                continue
            self._gone.add(name)
            if task == "call":
                continue  # said when it does not answer (``ChatModels.missed``)
            if time.time() - int(told.get("|".join(name)) or 0) > TOLD_AGAIN_S:
                self._untold[name] = self._label(slot)
        self._gone &= used
        self._untold = {k: v for k, v in self._untold.items() if k in used}

    def _tell(self) -> None:
        """Says once that a model in use is missing: not at night, and only when somebody can
        hear it. What the page shows does not depend on it."""
        svc = self.svc
        self._tell_of_chats()
        self._tell_of_calls()
        if not self._untold or not svc.push.reachable or svc.profile.in_quiet_hours():
            return
        now, told = time.time(), self.conn.data.get(TOLD_KEY)
        old = told.items() if isinstance(told, dict) else ()
        self.conn.data[TOLD_KEY] = {
            **{k: at for k, at in old if now - int(at) <= TOLD_AGAIN_S},
            **{"|".join(name): int(now) for name in self._untold},
        }
        self.conn._save()  # before the message: a restart does not repeat it
        what = ", ".join(f"{model} ({label})" for (_, model), label in self._untold.items())
        self._untold = {}
        svc.push.notify(
            svc._push_words("A model you use is missing", "Ein benutztes Modell fehlt"),
            svc._push_words(
                f"The provider's list does not name it: {what}. Puck changed nothing. If it "
                "does not answer, choose another one under Settings, Models.",
                f"In der Liste des Anbieters steht es nicht: {what}. Puck hat nichts umgestellt. "
                "Antwortet es nicht, wähle unter Einstellungen, Modelle ein anderes.",
            ),
            tag="models-missing",
            url="/#models",
            kind="background",
        )

    def _tell_of_calls(self) -> None:
        svc, chats = self.svc, self.svc.chat_models
        gone, away = chats.untold_call, chats.untold_call_away
        if not (gone or away) or not svc.push.reachable or svc.profile.in_quiet_hours():
            return
        chats.untold_call = chats.untold_call_away = ""
        if gone:
            svc.push.notify(
                svc._push_words("The model for calls is gone", "Das Modell für Anrufe ist weg"),
                svc._push_words(
                    f"{gone} is no longer available. Calls use the chat's model again.",
                    f"{gone} gibt es nicht mehr. Anrufe nutzen wieder das Modell des Chats.",
                ),
                tag="call-model-gone",
                url="/#models",
                kind="background",
            )
        if away:
            svc.push.notify(
                svc._push_words(
                    "The model for calls does not answer", "Das Modell für Anrufe antwortet nicht"
                ),
                svc._push_words(
                    f"{away} does not answer right now. Another model does, and calls keep it "
                    "for later.",
                    f"{away} antwortet gerade nicht. Ein anderes Modell springt ein, für Anrufe "
                    "bleibt es gewählt.",
                ),
                tag="call-model-away",
                url="/#models",
                kind="background",
            )

    def _tell_of_chats(self) -> None:
        svc, chats = self.svc, self.svc.chat_models
        if not (chats.untold or chats.untold_away):
            return
        if not svc.push.reachable or svc.profile.in_quiet_hours():
            return
        if chats.untold:
            what = ", ".join(dict.fromkeys(chats.untold))
            chats.untold.clear()
            svc.push.notify(
                svc._push_words("The model of a chat is gone", "Das Modell eines Chats ist weg"),
                svc._push_words(
                    f"{what} is no longer available. The chat uses the model chosen under Models "
                    "again.",
                    f"{what} gibt es nicht mehr. Der Chat nutzt wieder das Modell, das unter "
                    "Modelle gewählt ist.",
                ),
                tag="chat-model-gone",
                url="/",
                kind="background",
            )
        if chats.untold_away:
            what = ", ".join(dict.fromkeys(chats.untold_away))
            chats.untold_away.clear()
            svc.push.notify(
                svc._push_words(
                    "The model of a chat does not answer", "Das Modell eines Chats antwortet nicht"
                ),
                svc._push_words(
                    f"{what} does not answer right now. Another model does, and the chat keeps "
                    "its choice for later.",
                    f"{what} antwortet gerade nicht. Ein anderes Modell springt ein, der Chat "
                    "behält seine Wahl für später.",
                ),
                tag="chat-model-away",
                url="/",
                kind="background",
            )

    # ------------------------------------------------------------------ what use tells
    @contextlib.contextmanager
    def using(self, task: str) -> Iterator[None]:
        """Around a use of the speech services: how it went is what the page says of the task."""
        mark = self._mark(task)

        def note(state: str, code: str, detail: str = "") -> None:
            if (self._checks.get(task) or {}).get("state") != "checking":
                self._checks[task] = {"what": mark, "state": state, "code": code, "detail": detail}

        try:
            yield
        except speech.SpeechError as exc:
            if exc.code not in ("too_large", "silent"):  # these are about the recording
                note("failed", exc.code, exc.detail)
            raise
        note("ok", "answers")

    async def _try_task(self, task: str) -> tuple[str, str]:
        if task == "recall":
            emb = self.svc.app.embedder
            if emb is None or not emb.base_url:
                raise Refused("none")
            emb.reset()
            if await emb.embed(["a short probe"]) is None:
                raise Refused(_http_code(emb.reason), emb.reason[:300])
            return "answers", ""
        if task in ("image", "video"):
            return await self._try_media(task)
        if task in SPEECH:
            return await self._try_speech(task)
        slot: LLMSettings | None = None
        if task == "hands":
            llm = self.svc.app.make_gui_llm()
        else:
            slot = self.slot(task)
            if slot is None and (task == "call" or (task != "chat" and not self.svc.roles.on)):
                slot = self.slot("chat")
            if slot is None:
                slot = self._spare()
            if slot is None:
                raise Refused("none")
            asks = self.svc.roles._thinking(slot) if task in ("chat", "call") else slot
            llm = self.svc.app.make_llm(asks.model_copy(update={"max_retries": 0, "stream": False}))
        try:
            await llm.ask([Message.user("Reply with the single word OK.")], tools=None)
        except Exception:
            if slot is not None and task in TALKS:
                self.svc.roles.note(slot, False)
            raise
        finally:
            await llm.close()
        if slot is not None and task in TALKS:
            self.svc.roles.note(slot, True)
        return "answers", ""

    async def _try_media(self, task: str) -> tuple[str, str]:
        """Pictures and clips cost money: the provider is asked whether it has the model, and
        nothing is made."""
        ep = self.svc.avatar.endpoint()
        if ep is None or (task == "video" and not ep.clips):
            raise Refused("no_clips" if task == "video" and ep is not None else "none")
        model = ep.image_model if task == "image" else ep.video_model
        apart = task == "video" and ep.video_apart
        slot = self.slot(task)
        address = (slot.endpoint if slot is not None else None) or (
            ep.video_base_url if apart else ep.base_url
        )
        key = ep.video_key if apart else ep.api_key
        models, _ = await self._list(address, key, [])
        return ("listed_only" if model in models else "not_listed"), ""

    async def _try_speech(self, task: str) -> tuple[str, str]:
        """A second of silence to recognise, or one word to say."""
        slot = self.slot(task)
        if slot is None:
            raise Refused("none")
        key = self._key(slot.api_key)
        try:
            if task == "listen":
                await speech.transcribe(slot, key, _PROBE, transport=self.transport)
                return "answers", ""
            if speech_vendors.at((slot.endpoint or "").rstrip("/")) is None:
                await self._ask_voices(slot, key)
            said = self.settings.speak
            await speech.speak(
                slot, key, "OK.", voice=said.voice, speed=said.speed, transport=self.transport
            )
        except speech.SpeechError as exc:
            raise Refused(exc.code, exc.detail) from None
        return "answers", ""

    async def _ask_voices(self, slot: LLMSettings, key: str) -> None:
        """The voices by name. Not part of the open interface: some servers list them at an
        address of their own, Ollama says them of the model, and for the others the person
        writes the name."""
        address = (slot.endpoint or "").rstrip("/")
        if (vendor := speech_vendors.at(address)) is not None:
            try:
                shown = await vendor.voices(
                    speech.vendor_send(vendor, address, key, self.transport, timeout=5.0)
                )
            except (speech.SpeechError, ValueError, KeyError, AttributeError):
                return  # what was known stays
            self._voices[(address, slot.model)] = {"names": list(shown), "shown": shown}
            return
        parts = urlsplit(address)
        headers = {"Authorization": f"Bearer {key}"} if key else {}

        async def ask(method: str, url: str, body: Any = None) -> Any:
            try:
                r = await client.request(method, url, headers=headers, json=body)
                return r.json() if r.status_code == 200 else None
            except (httpx.HTTPError, ValueError):
                return None

        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=5.0,
            trust_env=place(address) == "internet",
            transport=self.transport,
        ) as client:
            told = None
            if parts.port == OLLAMA_PORT:
                url = f"{parts.scheme}://{parts.netloc}/api/show"
                told = await ask("POST", url, {"model": slot.model})
            said = told if isinstance(told, dict) else {}
            data = said if said.get("voices") else await ask("GET", f"{address}/audio/voices")
        rows = data.get("voices", data.get("data")) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            return  # it did not answer, or has no list: what was known stays
        names = [
            str(row.get("voice_id") or row.get("id") or row.get("name") or "")
            if isinstance(row, dict)
            else str(row)
            for row in rows
        ]
        details = said.get("details")
        family = str(details.get("family") or "") if isinstance(details, dict) else ""
        self._voices[(address, slot.model)] = {
            # "default" is what no choice means anyway
            "names": [n[:120] for n in dict.fromkeys(names) if n and n.lower() != "default"][:200],
            "speed": not any(f in family for f in WITHOUT_SPEED),
        }

    async def _voices_looked_at(self, body: dict[str, Any]) -> None:
        """Somebody looks at the voices: the account's are read now."""
        await self._voices_of_choice(looked_at=True)

    async def _voices_of_choice(self, *, looked_at: bool) -> None:
        """The voices of the service that reads aloud. A vendor's come from the person's account
        and are read only when they look at them or enter a key."""
        if (slot := self.slot("speak")) is not None and slot.model:
            if not looked_at and speech_vendors.at((slot.endpoint or "").rstrip("/")) is not None:
                self._name_a_voice()
                return
            await self._ask_voices(slot, self._key(slot.api_key))
            self._name_a_voice()

    def _name_a_voice(self) -> None:
        """A vendor that always wants a voice named gets the account's first one, so that
        *the service decides* does not mean asking for the list before every sentence."""
        slot = self.slot("speak")
        if slot is None or self.settings.speak.voice or speech_vendors.at(slot.endpoint) is None:
            return
        known = self._voices.get(((slot.endpoint or "").rstrip("/"), slot.model), {})
        if names := known.get("names"):
            self._set_voice(names[0], None)

    # ------------------------------------------------------------------ the memories
    async def _read_again(self, body: dict[str, Any]) -> None:
        if body.get("stop"):
            await self._stop_recall()
        else:
            self._start_recall()

    def _start_recall(self) -> None:
        if self._recall["state"] == "running":
            return
        emb = self.svc.app.embedder
        index = self._index()
        if emb is None or index is None or not emb.base_url:
            return
        emb.reset()
        self._recall = {"state": "running", "done": 0, "total": index.status()["total"]}
        self._recall_task = spawn(self._read_in(index), "reading the memories in again")

    async def _read_in(self, index: Any) -> None:
        """Every memory once more with the model chosen now, a few at a time, each as it is at
        that moment: one forgotten meanwhile is not sent."""
        state = self._recall
        try:
            ids = [m.id for m in index.store.all(limit=None)]
            state["total"] = len(ids)
            for start in range(0, len(ids), CHUNK):
                done = await index.renew(ids[start : start + CHUNK])
                if not done:
                    reason = index.embedder.reason
                    state.update(state="failed", code=_http_code(reason), detail=reason[:300])
                    return
                state["done"] = min(start + CHUNK, len(ids))
            if not ids and await index.embedder.embed(["a short probe"]) is None:
                reason = index.embedder.reason
                state.update(state="failed", code=_http_code(reason), detail=reason[:300])
                return
            state["state"] = "done"
        except Exception as exc:
            state.update(state="failed", code="other", detail=f"{type(exc).__name__}")
            raise
        finally:
            if state["state"] == "running":
                state["state"] = "stopped"

    async def _stop_recall(self) -> None:
        task, self._recall_task = self._recall_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    # ------------------------------------------------------------------ looking around
    async def _scan(self, body: dict[str, Any]) -> None:
        """``range`` (empty: this server's own network), or ``stop``."""
        if body.get("stop"):
            await self.scan.stop()
            return
        try:
            self.scan.start(str(body.get("range") or ""))
        except BadRange as exc:
            raise Refused(exc.code) from exc


def _list_code(error: str) -> str:
    """Why a provider listed no models (:func:`fetch_models`), as the page says it."""
    if error.startswith(("HTTP 401", "HTTP 403")):
        return "key"
    if error == "redirect to another host":
        return "redirect"
    if error in ("404", "empty list"):
        return "no_list"
    if "Timeout" in error:
        return "timeout"
    return "unreachable" if "Error" in error and not error.startswith("HTTP") else "other"


def _http_code(why: str) -> str:
    """The page's code for a failure that is only known by its words."""
    low = why.lower()
    for code, words in {
        "key": ("http 401", "http 403", "refused the key"),
        "busy": ("http 429", "rate limit"),
        "model": ("http 404", "has no model", "has no /embeddings", "no embeddings"),
        "timeout": ("timeout", "timed out"),
        "unreachable": ("not reachable", "could not reach", "connect"),
    }.items():
        if any(w in low for w in words):
            return code
    return "other"


__all__ = ["NEEDS", "ModelsPage"]

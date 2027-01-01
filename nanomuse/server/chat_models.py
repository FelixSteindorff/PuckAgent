"""A model for one chat, in place of the one chosen under *Models*.

Kept with the chat on the server (``Thread.model``), so it counts on every device. The routes: the
page *Models* takes the change (``op: thread``), which the relay passes on for the phones. Only what
a person writes in the chat runs on it; routines, goals and the Feed keep the background model. When
it does not answer, the one chosen under *Models* does for that message, and Puck says so once; the
chat keeps its choice. When the provider is gone, the chat goes back to the choice under *Models*.
Neither happens by itself when that leads from a model at home to one on the internet
(``ModelRoles.keeps_home``): the message is not answered then, and the notice asks (``HeldBack``).
A model for calls (``ModelRoles.on_calls``) goes before all that while the person is on the phone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from nanomuse.config import CHATGPT_PROVIDER, LLMSettings
from nanomuse.llm import BaseLLM
from nanomuse.llm.gemini_oauth import BUILTIN_MODELS as GEMINI_MODELS
from nanomuse.logger import logger
from nanomuse.place import INTERNET
from nanomuse.server.failures import HeldBack

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService, Thread

#: how the model gateway hears which chat asks (``ModelRoles``): ``chat:<thread id>``
PREFIX = "chat:"
#: the same for a turn of a call in it
CALL_PREFIX = "call:"
#: in place of a chat's id: the model chosen for calls
CALLS = "calls"
GONE_NOTICE = "{model} is no longer available. This chat uses the model chosen under Models again."
AWAY_NOTICE = (
    "{model} does not answer right now, so {other} does. This chat keeps {model} for later."
)
TOO_LONG_NOTICE = (
    "This is too long for {model}, so {other} answers. This chat keeps {model} for later."
)


class ChatModels:
    def __init__(self, svc: MuseService) -> None:
        self.svc = svc
        #: the models that went away and nobody was told of outside the chat yet
        self.untold: list[str] = []
        #: the same for the ones that did not answer
        self.untold_away: list[str] = []
        #: both for the model for calls
        self.untold_call = ""
        self.untold_call_away = ""
        #: chat or ``CALLS`` → its model, while another one answers in its place
        self._away: dict[str, str] = {}

    def find(self, chat: str) -> Thread | None:
        """A chat by its id here, or by the id the account's devices share. One that runs on
        another device has no model here."""
        thread = self.svc.threads.get(chat) or self.svc.sync.thread_of(chat)
        if thread is None or thread.device or not self.svc.sync.visible(thread):
            return None
        return thread

    def slot(self, thread_id: str) -> LLMSettings | None:
        """The connection of the model this chat was given, key placeholders and all; None when
        the choice under *Models* counts."""
        row = self._row(thread_id)
        return self.svc.roles._row_slot(row) if row else None

    def _row(self, who: str) -> dict[str, str] | None:
        if who == CALLS:
            return self.svc.roles.data.get("call_model")
        thread = self.svc.threads.get(who)
        return thread.model if thread else None

    def first(self, thread_id: str, on_call: bool) -> dict[str, LLMSettings]:
        """Who is asked before the model chosen under *Models*, in this order, by who chose it:
        on a call the model for calls (``CALLS``), then the chat's own."""
        slots = {CALLS: self.svc.roles.on_calls() if on_call else None}
        slots[thread_id] = self.slot(thread_id)
        return {who: slot for who, slot in slots.items() if slot is not None}

    def client(self, thread: Thread, on_call: bool = False) -> BaseLLM | None:
        """For one turn: the caller closes it (``MuseService._release_llm``)."""
        self.settle([thread])
        if not self.svc._own_llm:
            return None
        roles, once = self.svc.roles, thread.id in self.svc.roles.once
        general = roles.chosen("chat") or roles.standin()
        name = (CALL_PREFIX if on_call else PREFIX) + thread.id
        for who in (CALLS, thread.id) if on_call else (thread.id,):
            row = self._row(who)
            if row is None:
                continue
            slot = roles.on_calls() if who == CALLS else self.slot(who)
            if slot is None:  # gone, and kept by `settle`
                if once or not self._stays(row):
                    continue
                raise HeldBack(row["model"], general.model, "gone")
            if not roles.on and self._unlisted(row):
                # nobody could step in while it is asked: the next choice takes this one
                if not once and roles.keeps_home(slot, general):
                    raise HeldBack(slot.model, general.model, "away")
                self.missed(who, general.model)
                continue
            return self.svc.app.make_llm(roles.routed(slot, name))
        # by its own name, so that the gateway knows whose message may go out this once
        return self.svc.app.make_llm(roles.routed(general, name)) if once and roles.on else None

    def view(self, thread: Thread) -> dict[str, str]:
        """``source`` and ``model`` as the page *Models* names them; empty for its choice."""
        slot = self.slot(thread.id)
        if thread.model is None or slot is None:
            return {"source": "", "model": "", "provider": ""}
        return {**thread.model, "provider": self.svc.roles._label(slot)}

    def set(self, thread: Thread, source: str, model: str) -> None:
        """What the page has looked at; "" for the choice under *Models*."""
        thread.model = {"source": source, "model": model} if source else None
        self._away.pop(thread.id, None)
        self._keep(thread)

    def _keep(self, thread: Thread) -> None:
        self.svc._save_index()
        self.svc.bus.publish({"kind": "thread", "thread": thread.meta()})

    # ------------------------------------------------------------------ gone
    def leaving(self, endpoint_id: str) -> None:
        """Before an endpoint is removed: what used it remembers where it was."""
        for who in (CALLS, *self.svc.threads):
            row = self._row(who)
            if row and row["source"] == endpoint_id and (slot := self.svc.roles._row_slot(row)):
                row["place"] = self.svc.roles.where(slot)
        self.svc._save_index()  # the connections are saved with the removal

    def _stays(self, row: dict[str, str]) -> bool:
        """A model at home that is gone keeps its place while the next one is on the internet
        and the person has not allowed that. "" counts as home, as for any that was chosen."""
        roles = self.svc.roles
        general = roles.chosen("chat") or roles.standin()
        was = row.get("place", INTERNET)
        return was != INTERNET and not roles.internet_ok and not roles.at_home(general)

    def settle(self, threads: list[Thread] | None = None) -> None:
        """Chats whose model is gone go back to the choice under *Models*, and say so; calls
        whose model is gone go as in the chat again."""
        row = self._row(CALLS)
        if row and self._gone(row) and not self._stays(row):
            logger.info("the model for calls is gone: {}", row["model"])
            self.svc.roles.choose_for_calls("", "")
            self.untold_call = row["model"]
        for thread in threads if threads is not None else list(self.svc.threads.values()):
            if thread.model is None or not self._gone(thread.model):
                continue
            if self._stays(thread.model):
                continue
            model = thread.model["model"]
            logger.info("the model of chat {} is gone: {}", thread.id, model)
            thread.model = None
            self._away.pop(thread.id, None)
            self._keep(thread)
            self.untold.append(model)
            self._say(thread.id, "chat_model_gone", GONE_NOTICE, model=model)

    def _gone(self, row: dict[str, str]) -> bool:
        """The provider was removed, or the sign-in ended. A model that is only missing from the
        provider's list may be back tomorrow: a server at home names what it has loaded."""
        source, svc = row["source"], self.svc
        if source == CHATGPT_PROVIDER:
            return not svc.chatgpt.signed_in()
        if source == "gemini":
            return not svc.models_page._gemini()
        if source == "account":
            return not svc.app.cloud_models_on()
        return svc.connections.endpoints.get(source) is None

    def _unlisted(self, row: dict[str, str]) -> bool:
        """The provider has a list, and it does not name the model."""
        source, svc = row["source"], self.svc
        names: list[str]
        if source == CHATGPT_PROVIDER:
            state = svc.connections.data.get("provider_sync") or {}
            names = state.get("chatgpt_models") or []
        elif source == "gemini":
            names = list(GEMINI_MODELS)
        elif source == "account":
            names = [str(m["id"]) for m in svc.hub.models or []]
        else:
            names = (svc.connections.endpoints.get(source) or {}).get("models") or []
        # Ollama leaves its usual tag out when it is asked, and names it in its list
        model = row["model"].removesuffix(":latest")
        return bool(names) and not {model, f"{model}:latest"} & set(names)

    # ------------------------------------------------------------------ away for now
    def missed(self, who: str, other: str, too_long: bool = False) -> None:
        """The model of a chat, or the one for ``CALLS``, did not answer, ``other`` did. Said once,
        until it answers again; the one for calls only outside the conversation."""
        row = self._row(who)
        if row is None or self._away.get(who) == row["model"]:
            return
        model = self._away[who] = row["model"]
        if who == CALLS:
            if not too_long:
                self.untold_call_away = model
            return
        if too_long:
            self._say(who, "chat_model_too_long", TOO_LONG_NOTICE, model=model, other=other)
            return
        self.untold_away.append(model)
        self._say(who, "chat_model_away", AWAY_NOTICE, model=model, other=other)

    def answered(self, who: str) -> None:
        self._away.pop(who, None)

    def _say(self, thread_id: str, code: str, text: str, **names: str) -> None:
        self.svc.ui.emit(
            {
                "type": "notice",
                "level": "info",
                "code": code,
                "text": text,
                "vars": names,
                "thread": thread_id,
            }
        )


__all__ = [
    "AWAY_NOTICE",
    "CALLS",
    "CALL_PREFIX",
    "GONE_NOTICE",
    "PREFIX",
    "TOO_LONG_NOTICE",
    "ChatModels",
]

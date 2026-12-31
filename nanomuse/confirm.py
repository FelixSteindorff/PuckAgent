"""Buying and deleting for good take more than a yes: Face ID, a passkey or a PIN.

A yes to one of these steps (:func:`nanomuse.permissions.confirmed_by_hand`) can come from any
place that has the app's key, and a key can be stolen with a phone or a browser. Once the person
has set up a PIN, a passkey or an app's key here, such a yes counts only with a proof that is
checked on this server: for exactly the step that waits, once, and for a few minutes. Every way a
question is answered ends in one of two places, and both ask :meth:`Confirm.spend`. A no needs
nothing. Until something is set up all stays as it was (docs/sentinel.md, "Confirming by hand").

A device talks to this class in messages sealed for this server (tresor/puck_proof), so the relay
between them reads no PIN. Adding, changing or removing a means takes one that is there already.
When all are lost, ``nanomuse confirm reset`` on the machine itself and a restart end the setup.

Who has the password vault (nanomuse/tresor.py) can have its PIN, passkeys and phones count here
instead of a second set. The guard then checks each proof, for the same texts; this class only
knows which guard that is. A guard that is away confirms nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_der_private_key,
)
from puck_proof import people
from puck_proof.box import CONFIRM, BoxError, Envelope, b64, reply, unb64
from puck_proof.keys import Keys, NotProven
from puck_proof.people import NotThem

from nanomuse.logger import logger
from nanomuse.tresor import Tresor, TresorError, sealed_message

FILE = "confirm.json"
RESET = "confirm.reset"
#: how long the text a device shows and signs is good for; it fetches a new one after that
TEXT_S = 300
#: texts handed out and not used yet, for several devices that show the same question
TEXTS_MAX = 64
MAX_KEYS = 20
MEANS = ("pin", "passkeys", "devices")
#: the name of the setup that leaves it to the password vault
VAULT = "tresor"
#: what the guard says about a proof, in the words the devices know; all else is "not there"
SAID = {
    "wrong_pin": "wrong_pin",
    "pin_locked": "pin_locked",
    "not_confirmed": "not_confirmed",
    "unreadable": "not_confirmed",
    "code_needed": "code_needed",
    "web_off": "web_off",
}


def card_note(card: dict[str, Any]) -> dict[str, Any]:
    """What a question sent to another device says about the proof its yes may take."""
    if not card.get("by_hand"):
        return {}
    return {"by_hand": True, "kind": card.get("kind"), "amount": card.get("amount") or ""}


class ConfirmError(Exception):
    """``code`` is for the app that sent the message; docs/sentinel.md lists them."""

    def __init__(self, code: str, left: int | None = None):
        super().__init__(code)
        self.code, self.left = code, left


class ConfirmNeeded(ValueError):
    """A plain yes to a step that needs a proof. Its words are for the person."""

    code = "confirm_needed"


class Ticket:
    """What a checked proof turns into: good for one question, once. Only this module makes one."""

    def __init__(self, card: str):
        self.card = card


def _text(body: dict[str, Any], name: str, longest: int = 200) -> str:
    value = body.get(name, "")
    if not isinstance(value, str) or len(value) > longest:
        raise ConfirmError("bad_request")
    return value.strip()


def args_mark(args: dict[str, Any]) -> str:
    """Stands for all of a call's arguments, also those the card shortens."""
    whole = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(whole.encode()).hexdigest()


class Confirm:
    def __init__(self, folder: Path, now: Callable[[], float] = time.time):
        self._path, self._now = folder / FILE, now
        self._lock = threading.RLock()
        self._deciding = asyncio.Lock()
        #: what is asked, by the id of its card: None when no such step waits for a proof
        self.step: Callable[[str], dict[str, Any] | None] = lambda card: None
        #: gives the yes on; False when the question no longer stands
        self.agree: Callable[[str, Ticket, str], Any] | None = None
        #: something about the setup changed: what, and the name of it
        self.changed: Callable[[str, str], None] = lambda what, name: None
        #: the guard of the password vault, when this server has one
        self.tresor: Tresor | None = None
        self.was_reset = False
        reset = folder / RESET
        if reset.exists():
            self.was_reset = self._path.exists()
            self._path.unlink(missing_ok=True)
            reset.unlink()
        #: the file is there and cannot be read: nothing can be confirmed until it is dealt with
        #: on the machine, and no plain yes counts instead
        self.damaged = False
        try:
            state = self._read()
        except (OSError, ValueError, TypeError, KeyError, BoxError) as exc:
            logger.error("confirm: {} cannot be read: {}", self._path, type(exc).__name__)
            self.damaged, state = True, None
        if state is None:
            key = ec.generate_private_key(ec.SECP256R1())
            der = key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())
            state = {"id": secrets.token_hex(8), "key": b64(der)}
        # From here on the memory counts, not the file: what changes the file while this runs
        # changes nothing here
        self._state: dict[str, Any] = {
            **{"pin": None, "passkeys": [], "devices": [], VAULT: None},
            **state,
        }
        private = load_der_private_key(unb64(self._state["key"]), None)
        assert isinstance(private, ec.EllipticCurvePrivateKey)
        self._envelope = Envelope(private, CONFIRM)
        self._keys = Keys(self._state, self._save, self._lock, self._note, now)
        #: text id -> (what it is for, the text, until when)
        self._texts: OrderedDict[str, tuple[str, str, float]] = OrderedDict()
        self._tickets: set[Ticket] = set()

    # ------------------------------------------------------------------ what is kept
    def _read(self) -> dict[str, Any] | None:
        """A file that cannot be read is an error, not "nothing set up"."""
        if not self._path.exists():
            return None
        state = json.loads(self._path.read_text("utf-8"))
        # used as it is used later, so that what is broken shows here and not at a purchase
        private = load_der_private_key(unb64(state["key"]), None)
        pin, passkeys, devices = (state[kind] for kind in MEANS)
        texts = [state["id"], *(p["host"] for p in passkeys), *(p["credential"] for p in passkeys)]
        texts += [one[k] for one in (*passkeys, *devices) for k in ("id", "name", "key")]
        if pin is not None:
            texts += [unb64(pin["salt"]) and pin["salt"], unb64(pin["hash"]) and pin["hash"]]
            int(pin["failed"])
        if state.get(VAULT) is not None:
            texts += [state[VAULT]["id"], unb64(state[VAULT]["key"]) and state[VAULT]["key"]]
        if not isinstance(private, ec.EllipticCurvePrivateKey):
            raise ValueError("another kind of key")
        if not all(isinstance(text, str) for text in texts):
            raise ValueError("not whole")
        return dict(state)

    def _save(self) -> None:
        if self.damaged:
            return  # what is there is evidence, and ended by `nanomuse confirm reset` only
        with self._lock:
            new = self._path.with_suffix(".new")
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
                json.dump(self._state, file)
                file.flush()
                os.fsync(file.fileno())
            new.replace(self._path)

    @staticmethod
    def _note(what: str, **more: str) -> None:
        logger.info("confirm: {} {}", what, more.get("why", ""))

    # ------------------------------------------------------------------ for the server
    @property
    def active(self) -> bool:
        return self.damaged or any(self._state[kind] for kind in (*MEANS, VAULT))

    @staticmethod
    def damaged_words(german: bool) -> str:
        return (
            "Die Einrichtung der Freigabe am Server ist beschädigt. Kaufen und endgültiges Löschen "
            "bleiben gesperrt. Beende sie am Server mit nanomuse confirm reset, starte neu und "
            "richte sie dann neu ein."
            if german
            else "The setup of the confirmation on the server is damaged. Buying and deleting for "
            "good stay locked. End it on the server with nanomuse confirm reset, restart, and set "
            "it up again."
        )

    def public(self) -> dict[str, Any]:
        """Whether it is set up, by which means of its own, and the key to seal for."""
        state = self._state
        return {
            "id": state["id"],
            "key": b64(self._envelope.public),
            "active": self.active,
            **({"damaged": True} if self.damaged else {}),
            **({VAULT: dict(state[VAULT])} if state[VAULT] else {}),
            "pin": bool(state["pin"]),
            "pin_locked": bool(state["pin"]) and not self._keys.tries_left(),
            "passkeys": [
                {k: p[k] for k in ("id", "name", "host", "credential", "added")}
                for p in state["passkeys"]
            ],
            "devices": [{k: d[k] for k in ("id", "name", "added")} for d in state["devices"]],
        }

    async def view(self) -> dict[str, Any]:
        """For every device: as :meth:`public`, with the means of the vault where those count."""
        out, used = self.public(), self._state[VAULT]
        if used is None or self.damaged:
            return out
        try:
            there = await self._guard()
        except ConfirmError as exc:
            return {**out, "tresor_error": exc.code}
        if (there["id"], there["key"]) != (used["id"], used["key"]):
            return {**out, "tresor_error": "tresor_changed"}
        return {**out, **{k: there[k] for k in ("pin", "pin_locked", "passkeys", "devices")}}

    # ------------------------------------------------------------------ the password vault
    async def _guard(self) -> dict[str, Any]:
        """Which guard is there now, and what of it can confirm."""
        try:
            if self.tresor is None:
                raise TresorError("unreachable")
            there = await self.tresor.call("means")
            return {k: there[k] for k in ("id", "key", "pin", "pin_locked", "passkeys", "devices")}
        except TresorError as exc:
            # one from before this knows no such call
            raise ConfirmError("tresor_old" if exc.code == "not_found" else "tresor_away") from None
        except KeyError:
            raise ConfirmError("tresor_away") from None

    async def _proved_there(self, proof: Any, details: str) -> str:
        """The guard's word on who confirmed this text. What the person sealed is for its eyes."""
        try:
            sealed = sealed_message(proof.get("sealed") if isinstance(proof, dict) else None)
            del sealed["pair"]
            if self.tresor is None:
                raise TresorError("unreachable")
            said = await self.tresor.call("confirm", details=details, **sealed)
        except TresorError as exc:
            raise ConfirmError(SAID.get(exc.code, "tresor_away")) from None
        by, error = said.get("by"), said.get("error")
        if error or not isinstance(by, str) or not by:
            left = said.get("left")
            raise ConfirmError(
                SAID.get(str(error), "not_confirmed"), left if isinstance(left, int) else 0
            )
        return by

    def spend(self, card: str, ticket: Ticket | None) -> bool:
        """Whether this ticket is one of ours for that question; it is used up either way."""
        if ticket is None or ticket not in self._tickets:
            return False
        self._tickets.discard(ticket)
        return ticket.card == card

    def forget(self, card: str) -> None:
        """The question stands no longer: no text about it is good for anything."""
        self._texts = OrderedDict((k, t) for k, t in self._texts.items() if t[0] != f"step {card}")

    # ------------------------------------------------------------------ a person's device
    async def person(self, message: dict[str, Any]) -> dict[str, str]:
        """A sealed message, answered so that only the one who sent it can read it."""
        try:
            body, back = self._envelope.open(message)
        except BoxError:
            raise ConfirmError("unreadable") from None
        try:
            call = str(body.get("call"))
            if self.damaged and call != "state":
                raise ConfirmError("damaged")
            if call == "state":
                answer = await self.view()
            elif call == "step":
                answer = self._show(body)
            elif call == "begin":
                answer = await self._begin(body)
            elif call == "confirm":
                async with self._deciding:
                    answer = await self._confirm(body)
            elif call == "change":
                async with self._deciding:
                    answer = await self._change(body)
            else:
                raise ConfirmError("bad_request")
        except ConfirmError as exc:
            answer = {"error": exc.code}
            if exc.code == "wrong_pin":
                answer["left"] = self._keys.tries_left() if exc.left is None else exc.left
        return reply(back, answer)

    def _hand_out(self, about: str, details: dict[str, Any]) -> dict[str, Any]:
        """The text a device shows and proves with: one of its own for every time it asks."""
        one = secrets.token_hex(16)
        until = self._now() + TEXT_S
        text = json.dumps(
            {"server": self._state["id"], "nonce": one, "until": int(until), **details},
            ensure_ascii=False,
        )
        self._texts[one] = (about, text, until)
        while len(self._texts) > TEXTS_MAX:
            self._texts.popitem(last=False)
        return {"nonce": one, "details": text, "seconds": TEXT_S}

    async def _proved(
        self, body: dict[str, Any], about: str, by_vault: bool = False
    ) -> tuple[str, str]:
        """The text that was shown and who confirmed it. It is used up by a proof that fits;
        after a wrong PIN the same one may be tried again while it is good."""
        one = _text(body, "nonce")
        found = self._texts.get(one)
        if found is None or found[0] != about or self._now() >= found[2]:
            raise ConfirmError("too_late")
        try:
            if by_vault or self._state[VAULT]:
                by = await self._proved_there(body.get("proof"), found[1])
            else:
                # a PIN takes a tenth of a second to work out: not on the loop all runs on
                by = await asyncio.to_thread(
                    self._keys.prove, body.get("proof"), people.step_message(found[1])
                )
        except NotProven as exc:
            raise ConfirmError(exc.code) from None
        if self._texts.pop(one, None) is None:
            raise ConfirmError("too_late")
        return found[1], by

    # ------------------------------------------------------------------ one step
    def _waiting(self, body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        card = _text(body, "id")
        step = self.step(card)
        if step is None:
            raise ConfirmError("too_late")
        if not self.active:
            raise ConfirmError("not_set_up")
        return card, step

    def _show(self, body: dict[str, Any]) -> dict[str, Any]:
        card, step = self._waiting(body)
        return self._hand_out(f"step {card}", {"for": "step", "id": card, **step})

    async def _confirm(self, body: dict[str, Any]) -> dict[str, Any]:
        card, _ = self._waiting(body)
        text, by = await self._proved(body, f"step {card}")
        # still the very step the text was about
        said, step = json.loads(text), self.step(card)
        if step is None or any(said.get(k) != v for k, v in step.items()) or self.agree is None:
            raise ConfirmError("too_late")
        ticket = Ticket(card)
        self._tickets.add(ticket)
        try:
            agreed = self.agree(card, ticket, by)
            if asyncio.iscoroutine(agreed):
                agreed = await agreed
        finally:
            self._tickets.discard(ticket)
        if not agreed:
            raise ConfirmError("too_late")
        self.forget(card)
        return {"confirmed": True}

    # ------------------------------------------------------------------ the setup
    async def _wish(self, body: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
        """What is to be changed, in the words that are proved: with the new key's fingerprint,
        but nothing of a PIN, which would be easy to work out from one. And, where it is to be
        left to the vault, what is there."""
        what = _text(body, "what")
        ends = what == "remove" and body.get("kind") == VAULT
        if ends and self._state[VAULT]:
            return {"what": what, "kind": VAULT}, {}
        if self._state[VAULT] or ends:
            # its PIN, passkeys and phones are changed where they are kept
            raise ConfirmError("in_tresor" if self._state[VAULT] else "too_late")
        if what == VAULT:
            there = await self._guard()
            if not (there["pin"] or there["passkeys"] or there["devices"]):
                raise ConfirmError("tresor_empty")
            return {"what": what, "id": str(there["id"]), "key": str(there["key"])}, there
        return self._own_wish(body, what), {}

    @staticmethod
    def _own_wish(body: dict[str, Any], what: str) -> dict[str, str]:
        if what == "pin":
            return {"what": what}
        if what in ("passkey", "device"):
            name = _text(body, "name", 60)
            if not name:
                raise ConfirmError("bad_request")
            wish = {"what": what, "name": name}
            if what == "device":
                wish["key"] = hashlib.sha256(_text(body, "key", 1000).encode()).hexdigest()
            return wish
        if what == "remove" and body.get("kind") in MEANS:
            return {"what": what, "kind": str(body["kind"]), "id": _text(body, "id")}
        raise ConfirmError("bad_request")

    async def _begin(self, body: dict[str, Any]) -> dict[str, Any]:
        wish, there = await self._wish(body)
        more = {}
        if wish["what"] == "remove" and wish["kind"] not in ("pin", VAULT):
            more["name"] = str(self._one(wish)["name"])
        out = self._hand_out(
            "change " + json.dumps(wish, sort_keys=True), {"for": "change", **wish, **more}
        )
        if wish["what"] == "passkey":
            # what the browser makes the new passkey for: this very text
            out["challenge"] = b64(hashlib.sha256(out["details"].encode()).digest())
        if there:
            out["means"] = there  # where nothing is set up yet, one of these has to confirm it
        return out

    def _one(self, wish: dict[str, str]) -> dict[str, Any]:
        try:
            return self._keys.known(wish["kind"], "id", wish["id"])
        except NotThem:
            raise ConfirmError("too_late") from None

    async def _change(self, body: dict[str, Any]) -> dict[str, Any]:
        wish, _ = await self._wish(body)
        about = "change " + json.dumps(wish, sort_keys=True)
        first = not self.active
        # looked at before the text is used up: a weak PIN can be tried again with a better one
        self._possible(body, wish)
        if first and wish["what"] != VAULT:
            found = self._texts.pop(_text(body, "nonce"), None)
            if found is None or found[0] != about or self._now() >= found[2]:
                raise ConfirmError("too_late")
            text = found[1]
        else:
            text, _ = await self._proved(body, about, by_vault=first)
        name = self._carry_out(body, wish, text)
        self._save()
        self.changed("on" if first else "changed" if self.active else "off", name)
        return await self.view()

    @staticmethod
    def _possible(body: dict[str, Any], wish: dict[str, str]) -> None:
        if wish["what"] == "pin" and people.weak(_text(body, "pin", 1000)):
            raise ConfirmError("weak_pin")

    def _carry_out(self, body: dict[str, Any], wish: dict[str, str], text: str) -> str:
        what = wish["what"]
        if what == VAULT:
            # one set of means, not two: a PIN that is left behind would be one nobody looks after
            with self._lock:
                self._state.update({"pin": None, "passkeys": [], "devices": []})
                self._state[VAULT] = {"id": wish["id"], "key": wish["key"]}
            return VAULT
        if what == "pin":
            pin = people.new_pin(_text(body, "pin", 1000))
            with self._lock:
                self._state["pin"] = pin
            return "PIN"
        if what == "remove":
            if wish["kind"] in ("pin", VAULT):
                with self._lock:
                    self._state[wish["kind"]] = None
                return "PIN" if wish["kind"] == "pin" else VAULT
            one = self._one(wish)
            with self._lock:
                self._state[wish["kind"]] = [x for x in self._state[wish["kind"]] if x is not one]
            return str(one["name"])
        kind = "passkeys" if what == "passkey" else "devices"
        try:
            if what == "passkey":
                given = body.get("passkey")
                made = people.new_passkey(
                    given if isinstance(given, dict) else {}, hashlib.sha256(text.encode()).digest()
                )
            else:
                made = {"key": people.new_device(_text(body, "key", 1000))}
        except (NotThem, BoxError):
            raise ConfirmError("not_confirmed") from None
        if len(self._state[kind]) >= MAX_KEYS:
            raise ConfirmError("too_many")
        one = {"id": secrets.token_hex(8), "name": wish["name"], "added": int(self._now()), **made}
        with self._lock:
            self._state[kind] = [*self._state[kind], one]
        return wish["name"]


def request_reset(folder: Path) -> bool:
    """On the machine itself: end the setup at the next start. False when there is none."""
    if not (folder / FILE).exists():
        return False
    (folder / RESET).touch(mode=0o600)
    return True


__all__ = [
    "Confirm",
    "ConfirmError",
    "ConfirmNeeded",
    "Ticket",
    "args_mark",
    "request_reset",
]

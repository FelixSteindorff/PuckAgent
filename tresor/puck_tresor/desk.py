"""Who may open the vault: setting it up, one request at a time, a person's answer, the history.

Puck asks (`request`) and passes sealed messages on (`person`). It cannot read them, and nothing
it can send opens the vault: that takes a PIN, a passkey or a paired app's key, and adding one of
those takes a code that is shown on the server only (pair.py). The same code introduces a browser
or an app once; nobody else gets to see what is asked, or to try a PIN.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_der_private_key,
)

from puck_proof import people
from puck_proof.box import CONFIRM, BoxError, Envelope, Store, b64, reply, unb64
from puck_proof.keys import Keys, NotProven
from puck_proof.people import NotThem
from puck_tresor import pair
from puck_tresor.guard import Guard, Refused
from puck_tresor.provider import Account, Provider, ProviderError
from puck_tresor.sites import BadAddress, parse, registrable_domain

STATE = "state"
KEEP_HISTORY = 200
KEEP_DENIED = 500
CHANGE_MINUTES = 15
MAX_KEYS = 20
SEEN_EVERY = 600  # seconds: how often the last use of a browser is written down
#: what a connected browser takes off the list without a code. The PIN is not among them:
#: removing it would also remove the count of wrong tries
REMOVABLE = ("clients", "devices", "passkeys")


def _text(body: dict[str, Any], name: str, longest: int = 300) -> str:
    value = body.get(name, "")
    if not isinstance(value, str) or len(value) > longest:
        raise Refused("bad_request")
    return value.strip()


class Desk:
    def __init__(
        self,
        store: Store,
        provider: Provider,
        make_guard: Callable[..., Guard] = Guard,
        per_day: int = 10,
        wait_minutes: int = 10,
        now: Callable[[], float] = time.time,
    ):
        self.store, self.provider, self.now = store, provider, now
        self.per_day, self.wait_minutes = per_day, wait_minutes
        # short: the state and its file. Never held while the guard is called, which writes
        # its history from inside its own calls
        self._lock = threading.RLock()
        # long: one answer or change at a time
        self._deciding = threading.Lock()
        self._request: dict[str, Any] | None = None
        # who typed the code last, and until when they may change things
        self._session: dict[str, Any] = {"client": "", "until": 0.0}
        state = store.read(STATE)
        if state is None:
            key = ec.generate_private_key(ec.SECP256R1())
            der = key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())
            state = {"id": secrets.token_hex(8), "key": b64(der), "web": True}
        self.state: dict[str, Any] = {
            **{"account": None, "pin": None, "clients": [], "passkeys": [], "devices": []},
            **{"day": "", "count": 0, "denied": [], "history": []},
            **state,
        }
        private = load_der_private_key(unb64(self.state["key"]), None)
        assert isinstance(private, ec.EllipticCurvePrivateKey)
        self.envelope = Envelope(private)
        # for steps of Puck, which have nothing to do with the vault: neither opens at the other
        self._steps = Envelope(private, CONFIRM)
        self.keys = Keys(self.state, self._save, self._lock, self.note, now)
        self.guard = make_guard(provider, note=self.note)
        self.note("started")

    # ------------------------------------------------------------------ what is kept
    def note(self, what: str, **more: str) -> None:
        with self._lock:
            line = {"at": int(self.now()), "what": what, **{k: v[:200] for k, v in more.items()}}
            history = list(self.state["history"])
            # the same again and again is one line, or somebody could push the others out
            if history and all(
                history[-1].get(k) == line.get(k) for k in {*history[-1], *line} - {"at", "times"}
            ):
                line["times"] = int(history.pop().get("times", 1)) + 1
            self.state["history"] = [*history, line][-KEEP_HISTORY:]
            self._save()

    def _save(self) -> None:
        self.store.write(STATE, self.state)

    def _set(self, **values: Any) -> None:
        with self._lock:
            self.state.update(values)
            self._save()

    # ------------------------------------------------------------------ Puck asks
    def _missing(self) -> str:
        account = self.state["account"]
        if not account or not account.get("collection"):
            return "not_set_up"
        return "" if self._means() else "no_way_to_approve"

    def _means(self) -> bool:
        """Whether anybody could show that it is them."""
        in_web = self.state["web"] and (self.state["pin"] or self.state["passkeys"])
        return bool(self.state["devices"] or in_web)

    def ready(self) -> dict[str, Any]:
        """For Puck itself: nothing of what is asked or stored."""
        self.tick()
        return {
            "missing": self._missing(),
            "waiting": self._request is not None and self._request["state"] == "waiting",
            "open": bool(self.guard.status()["open"]),
            # the PIN, the passkeys and the apps here can confirm a step of Puck as well
            "confirm": self._means(),
        }

    def request(self, body: dict[str, Any]) -> dict[str, Any]:
        task = _text(body, "task", 200)
        try:
            page = parse(_text(body, "url", 4096))
        except BadAddress:
            raise Refused("bad_address") from None
        if not task:
            raise Refused("bad_request")
        site = registrable_domain(page.host) or page.host
        reason, words = _text(body, "reason", 500), _text(body, "words", 500)
        running = self.guard.running(task, page.host)
        if running is not None:
            return {"state": "approved", "grant": running}
        self.tick()
        if missing := self._missing():
            raise Refused(missing)
        with self._lock:
            old = self._request
            if old is not None and old["state"] == "waiting":
                if (old["task"], old["site"]) == (task, site):
                    return {"state": "waiting", "id": old["id"]}
                raise Refused("busy")
            if [task, site] in self.state["denied"]:
                raise Refused("denied_before")
            now = self.now()
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            count = self.state["count"] if self.state["day"] == today else 0
            if count >= self.per_day:
                self.note("refused", why="limit_day", site=site)
                raise Refused("limit_day")
            self.state.update(day=today, count=count + 1)
            shown = urlsplit(page.url)
            details = {
                "guard": self.state["id"],
                "id": secrets.token_hex(8),
                "nonce": secrets.token_hex(32),
                "site": site,
                # without what stands behind the "?": it may hold somebody's token
                "page": f"https://{page.host}{'' if page.port == 443 else f':{page.port}'}"
                + shown.path[:200],
                "reason": reason,
                "words": words,
                "named": body.get("named") is True,
                "asked": int(now),
                "until": int(now) + self.wait_minutes * 60,
                "minutes": self.guard.limits.max_minutes,
            }
            self._request = {
                **{"id": details["id"], "task": task, "site": site, "host": page.host},
                **{"until": details["until"], "state": "waiting"},
                "details": json.dumps(details, ensure_ascii=False),
            }
            self.note("asked", site=site)
            return {"state": "waiting", "id": details["id"]}

    def wait(self, body: dict[str, Any]) -> dict[str, Any]:
        """How the request stands; with a yes the grant, once."""
        self.tick()
        with self._lock:
            request = self._request
            if request is None or request["id"] != _text(body, "id"):
                return {"state": "gone"}
            out = {"state": request["state"]}
            if request["state"] == "approved":
                out["grant"] = request.pop("grant", "")
                self._request = None
            elif request["state"] not in ("waiting", "opening"):
                self._request = None
            return out

    def cancel(self, body: dict[str, Any]) -> dict[str, Any]:
        """Puck no longer waits. Without an id for whatever is open: Puck has just started and
        knows of none."""
        with self._lock:
            request = self._request
            if (
                request is not None
                and _text(body, "id") in ("", request["id"])
                and request["state"] == "waiting"
            ):
                self._request = None
                self.note("withdrawn", site=request["site"])
        return {}

    def tick(self) -> None:
        self.guard.tick()
        with self._lock:
            request = self._request
            if (
                request is not None
                and request["state"] == "waiting"
                and self.now() >= request["until"]
            ):
                self._refuse(request, "expired")

    def _refuse(self, request: dict[str, Any], how: str, **by: str) -> None:
        """No, or no answer: this task does not get to ask for this site again."""
        request["state"] = how
        denied = [*self.state["denied"], [request["task"], request["site"]]]
        self.state["denied"] = denied[-KEEP_DENIED:]
        self.note(how, site=request["site"], **by)

    # ------------------------------------------------------------------ a person answers
    def public(self) -> dict[str, Any]:
        return {"id": self.state["id"], "key": b64(self.envelope.public)}

    def person(self, message: dict[str, Any]) -> dict[str, Any]:
        """A sealed message from somebody's device, answered so that only it can read it."""
        code = self._code() if message.get("pair") is True else ""
        try:
            body, back = self.envelope.open(message, code)
        except BoxError:
            raise Refused("wrong_code" if code else "unreadable") from None
        try:
            answer = self._pair(body) if code else self._call(body)
        except Refused as exc:
            answer = {"error": exc.code}
            if exc.code == "wrong_pin":
                answer["left"] = self.keys.tries_left()
            if exc.code == "code_needed" and not code:
                # taken off the list, or only no longer allowed to change something
                answer["paired"] = self._client(self._digest(_text(body, "client"))) is not None
        return reply(back, answer)

    def _call(self, body: dict[str, Any]) -> dict[str, Any]:
        call = body.get("call")
        if call == "lock":
            # from anybody: locking harms nobody
            self.guard.lock()
            return {}
        digest = self._digest(_text(body, "client"))
        client = self._client(digest)
        if client is None:
            raise Refused("code_needed")
        self._used(client, SEEN_EVERY)
        if call == "state":
            return self.view(digest)
        if call == "history":
            return {"history": self.state["history"][::-1]}
        if call == "web_off":
            if self.state["web"]:
                self._set(web=False)
                self.note("changed", which="web_off")
            return self.view(digest)
        if call == "remove":
            with self._deciding:
                self._take_off(body, str(client["name"]))
            return self.view(digest)
        if call == "decide":
            with self._deciding:
                self._decide(body)
            return self.view(digest)
        if call == "change":
            with self._deciding:
                return self._change(body, digest)
        raise Refused("bad_request")

    def _client(self, digest: str) -> dict[str, Any] | None:
        """The connected browser or app that has this word."""
        found = [c for c in self.state["clients"] if hmac.compare_digest(c["hash"], digest)]
        return found[0] if found else None

    def _used(self, one: dict[str, Any], every: int = 0) -> None:
        with self._lock:
            now = int(self.now())
            if now - int(one.get("used", 0)) >= every:
                one["used"] = now
                self._save()

    @staticmethod
    def _digest(client: str) -> str:
        return hashlib.sha256(client.encode()).hexdigest()

    def _may_change(self, digest: str) -> bool:
        return bool(self._session["client"] == digest and self.now() < self._session["until"])

    def view(self, digest: str) -> dict[str, Any]:
        self.tick()
        with self._lock:
            state, request = self.state, self._request
            waiting = request is not None and request["state"] == "waiting"
            today = time.strftime("%Y-%m-%d", time.localtime(self.now()))
            account = state["account"]
            pin = state["pin"]
            # the entry of a paired app that lets it see requests goes by the app's own
            apps = {d.get("client"): d["id"] for d in state["devices"]}
            return {
                "paired": True,
                "missing": self._missing(),
                "may_change": self._may_change(digest),
                "account": account and {k: account[k] for k in ("server", "email")},
                "collection": account and account.get("collection_name"),
                "pin": pin and {"locked": pin["failed"] >= people.PIN_TRIES},
                "passkeys": [
                    {
                        **{
                            k: p[k] for k in ("id", "name", "host", "origin", "added", "credential")
                        },
                        "used": p.get("used"),
                    }
                    for p in state["passkeys"]
                ],
                "devices": [
                    {**{k: d[k] for k in ("id", "name", "added")}, "used": d.get("used")}
                    for d in state["devices"]
                ],
                "clients": [
                    {
                        **{k: c[k] for k in ("id", "name", "added")},
                        "used": c.get("used"),
                        "device": apps.get(c["hash"]),
                        "you": c["hash"] == digest,
                    }
                    for c in state["clients"]
                ],
                "web": state["web"],
                "vault": {k: v for k, v in self.guard.status().items() if k != "task"},
                "today": state["count"] if state["day"] == today else 0,
                "per_day": self.per_day,
                "idle_minutes": self.guard.limits.idle_minutes,
                "request": request["details"] if waiting and request else None,
            }

    def _decide(self, body: dict[str, Any]) -> None:
        self.tick()
        with self._lock:
            request = self._request
            if (
                request is None
                or request["id"] != _text(body, "id")
                or request["state"] != "waiting"
            ):
                raise Refused("too_late")
            if body.get("approve") is not True:
                self._refuse(request, "denied")
                return
        minutes = body.get("minutes")
        if type(minutes) is not int or not 1 <= minutes <= self.guard.limits.max_minutes:
            raise Refused("bad_request")
        by = self._prove(body.get("proof"), people.message(request["details"], minutes))
        with self._lock:
            if self._request is not request or request["state"] != "waiting":
                raise Refused("too_late")
            request["state"] = "opening"
            account = self.state["account"]
        try:
            if self._missing():
                raise Refused("unavailable")
            grant = self.guard.open(
                request["task"],
                request["host"],
                minutes,
                account["password"],
                account["collection"],
            )
        except Refused as exc:
            with self._lock:
                request["state"] = "failed"
                self.note("failed", why=exc.code, site=request["site"], by=by)
            raise
        with self._lock:
            request.update(state="approved", grant=grant)
            self.note("approved", site=request["site"], by=by, minutes=str(minutes))

    def _prove(self, proof: Any, data: bytes) -> str:
        """Who it was, by name; an error when it was nobody we know."""
        if not isinstance(proof, dict):
            raise Refused("not_confirmed")
        if proof.get("kind") != "device" and not self.state["web"]:
            raise Refused("web_off")
        try:
            return self.keys.prove(proof, data)
        except NotProven as exc:
            raise Refused(exc.code) from None

    def means(self) -> dict[str, Any]:
        """What can confirm a step of Puck, for a device to know which of them it has. Names and
        public numbers, and nothing of the vault, of the PIN or of who is connected."""
        web = self.state["web"]
        shown = ("id", "name", "added")
        return {
            **self.public(),
            "pin": bool(web and self.state["pin"]),
            "pin_locked": bool(web and self.state["pin"]) and not self.keys.tries_left(),
            "passkeys": [
                {k: p[k] for k in (*shown, "host", "credential")}
                for p in (self.state["passkeys"] if web else [])
            ],
            "devices": [{k: d[k] for k in shown} for d in self.state["devices"]],
        }

    def confirm(self, body: dict[str, Any]) -> dict[str, Any]:
        """Whether a person confirmed exactly this text, a purchase or a deletion of Puck's
        (docs/sentinel.md). Puck asks, and hears a name or why not; the vault stays as it is.
        What the person sealed names the text by its fingerprint: a PIN sealed for one step is
        none for another."""
        details = _text(body, "details", 40_000)
        try:
            sealed, _ = self._steps.open({k: body.get(k) for k in ("key", "nonce", "data")})
        except BoxError:
            raise Refused("unreadable") from None
        data = people.step_message(details)
        if sealed.get("about") != b64(hashlib.sha256(data).digest()):
            raise Refused("not_confirmed")
        proof = sealed.get("proof")
        # a signature cannot be guessed, a PIN can: only who once had the code gets to try
        if isinstance(proof, dict) and proof.get("kind") == "pin":
            client = self._client(self._digest(_text(sealed, "client")))
            if client is None:
                raise Refused("code_needed")
        with self._deciding:
            try:
                by = self._prove(proof, data)
            except Refused as exc:
                return {"error": exc.code, "left": self.keys.tries_left()}
        self.note("confirmed", by=by)
        return {"by": by}

    # ------------------------------------------------------------------ setting it up
    def _code(self) -> str:
        try:
            saved = self.store.read(pair.FILE)
        except BoxError:
            saved = None
        if not saved or self.now() >= saved["until"]:
            raise Refused("no_code")
        return str(saved["code"])

    def _pair(self, body: dict[str, Any]) -> dict[str, Any]:
        """The message opened with the code: whoever sent it has seen the server's terminal."""
        client = secrets.token_urlsafe(32)
        digest = self._digest(client)
        # the same browser with a new code is still one browser
        old = self._digest(_text(body, "client"))
        for device in self.state["devices"]:
            if device.get("client") == old:
                device["client"] = digest
        self._set(clients=[c for c in self.state["clients"] if c["hash"] != old])
        self._add("clients", body, {"hash": digest})
        self.store.delete(pair.FILE)
        self._session = {"client": digest, "until": self.now() + CHANGE_MINUTES * 60}
        self.note("paired", name=_text(body, "name"))
        return {"client": client, **self.view(digest)}

    def _change(self, body: dict[str, Any], digest: str) -> dict[str, Any]:
        if not self._may_change(digest):
            raise Refused("code_needed")
        session = self._session
        what = body.get("what")
        changes: dict[Any, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None]] = {
            "account": self._account,
            "collection": self._collection,
            "forget": self._forget,
            "pin": self._pin,
            "passkey_new": self._passkey_new,
            "passkey": self._passkey,
            "device": self._device,
            "remove": self._remove,
            "web": self._web,
        }
        if what not in changes:
            raise Refused("bad_request")
        try:
            answer = changes[what](body, session)
        except (NotThem, BoxError):
            raise Refused("not_confirmed") from None
        # a removal is noted with its name; that of the PIN has none
        if what != "passkey_new" and (what != "remove" or body.get("kind") == "pin"):
            self.note("changed", which=str(what))
        return {**self.view(digest), **(answer or {})}

    def _account(self, body: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
        account = Account(
            server=_text(body, "server").rstrip("/"),
            email=_text(body, "email"),
            password=str(body.get("password") or ""),
            client_id=_text(body, "client_id"),
            client_secret=_text(body, "client_secret"),
            code=_text(body, "code", 20),
        )
        try:
            server = urlsplit(account.server)
            fine = server.scheme == "https" and server.hostname and "@" not in server.netloc
        except ValueError:
            fine = False
        if not fine or server.query or server.fragment:
            raise Refused("bad_server")
        if (
            "@" not in account.email
            or account.email.startswith("-")
            or not account.password
            or "\n" in account.password
            or len(account.password) > 1000
            or bool(account.client_id) != bool(account.client_secret)
            or (account.code and not account.code.isdigit())
        ):
            raise Refused("bad_request")
        self.guard.lock("changed")
        self._set(account=None)
        try:
            self.provider.sign_in(account)
        except ProviderError:
            raise Refused("sign_in_failed") from None
        try:
            self.provider.unlock(account.password)
            self.provider.sync()
            found = self.provider.collections()
        except ProviderError:
            raise Refused("wrong_password") from None
        finally:
            self.provider.lock()
        self._set(
            account={
                "server": account.server,
                "email": account.email,
                "password": account.password,
            }
        )
        session["collections"] = found
        return {"collections": [{"id": one, "name": name} for one, name in found]}

    def _collection(self, body: dict[str, Any], session: dict[str, Any]) -> None:
        names = dict(session.get("collections") or [])
        wanted = _text(body, "id")
        if wanted not in names or not self.state["account"]:
            raise Refused("bad_request")
        self.guard.lock("changed")
        self._set(
            account={
                **self.state["account"],
                "collection": wanted,
                "collection_name": names[wanted],
            }
        )

    def _forget(self, body: dict[str, Any], session: dict[str, Any]) -> None:
        self.guard.lock("changed")
        self._set(account=None)
        self.provider.sign_out()

    def _pin(self, body: dict[str, Any], session: dict[str, Any]) -> None:
        pin = _text(body, "pin", 1000)
        if people.weak(pin):
            raise Refused("weak_pin")
        self._set(pin=people.new_pin(pin))

    def _passkey_new(self, body: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
        session["challenge"] = b64(os.urandom(32))
        return {"challenge": session["challenge"], "user": self.state["id"]}

    def _add(self, kind: str, body: dict[str, Any], values: dict[str, Any]) -> None:
        name = _text(body, "name", 60)
        if not name or len(self.state[kind]) >= MAX_KEYS:
            raise Refused("bad_request")
        one = {"id": secrets.token_hex(8), "name": name, "added": int(self.now()), **values}
        self._set(**{kind: [*self.state[kind], one]})

    def _passkey(self, body: dict[str, Any], session: dict[str, Any]) -> None:
        challenge = unb64(session.pop("challenge", None))
        self._add("passkeys", body, people.new_passkey(body, challenge))

    def _device(self, body: dict[str, Any], session: dict[str, Any]) -> None:
        """One key for each app: a new one takes the place of its last."""
        key, client = people.new_device(_text(body, "key", 1000)), session["client"]
        before = [d["id"] for d in self.state["devices"] if d.get("client") == client]
        self._add("devices", body, {"key": key, "client": client})
        self._set(devices=[d for d in self.state["devices"] if d["id"] not in before])

    def _remove(self, body: dict[str, Any], session: dict[str, Any]) -> None:
        if body.get("kind") == "pin":
            self._set(pin=None)
        else:
            self._take_off(body, "")

    def _take_off(self, body: dict[str, Any], by: str) -> None:
        """Take a browser, an app or a passkey off the list. A connected browser does it without
        a code: when a phone was stolen nobody has one at hand. It only takes away; whoever
        misuses it is a nuisance and gains nothing."""
        kind, wanted = body.get("kind"), body.get("id")
        if kind not in REMOVABLE:
            raise Refused("bad_request")
        try:
            one = self.keys.known(str(kind), "id", wanted)
        except NotThem:
            raise Refused("bad_request") from None
        gone = {kind: [x for x in self.state[kind] if x is not one]}
        # a paired app has two entries, and neither is of use without the other
        if kind == "devices" and one.get("client"):
            gone["clients"] = [c for c in self.state["clients"] if c["hash"] != one["client"]]
        elif kind == "clients":
            gone["devices"] = [d for d in self.state["devices"] if d.get("client") != one["hash"]]
        self._set(**gone)
        self.note("removed", name=str(one["name"]), **({"by": by} if by else {}))

    def _web(self, body: dict[str, Any], session: dict[str, Any]) -> None:
        self._set(web=body.get("on") is True)

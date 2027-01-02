"""Notifications on the account's iPhones.

The agent's runtime asks the relay to notify (`POST /v1/me/push/send`); the relay sends to Apple
with the operator's own key (APNS_KEY_FILE, APNS_KEY_ID, APNS_TEAM_ID, APNS_TOPIC). A relay for an
app somebody else built has no such key: with PUSH_GATEWAY it asks that person's relay to wake the
phone instead. A wake carries the kind of the notification and nothing of what it says.

A question can be answered on the notification (docs/notifications-approvals.md). The runtime says
which form it may have, the phone which forms it can show: `ask` has No and Yes, `open` only No. A
Yes stands under the whole question or not at all: one that had to be cut, or a phone that shows no
words, gets `open`.

`look` (0.44) is the second silent push beside `settled`: the runtime has a question for the phone
itself, which fetches it sealed (docs/hub.md, "Events of the iPhone"). It says nothing but that.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from .config import Settings
from .db import Database
from .service import CloudError

log = logging.getLogger("nanomuse_cloud.push")

HOSTS = {"production": "https://api.push.apple.com", "sandbox": "https://api.sandbox.push.apple.com"}
TOKEN = re.compile(r"[0-9a-f]{64,200}")
KINDS = ("approval", "question", "background", "test")
FORMS = ("ask", "open")
#: a phone that knows what to do with the silent push of that name registers it among its forms
LOOK = "look"
MAX_PHONES = 10
#: What Apple takes for one notification, in bytes.
MAX_PAYLOAD = 4096
MAX_IDS = 50
JWT_TTL = 50 * 60
WAKES_PER_HOUR = 30
#: What a phone shows without the words themselves; the app holds the translations.
PLAIN = {
    "approval": "Puck needs your approval",
    "question": "Puck has a question",
    "background": "Puck has something for you",
    "test": "Notifications work",
}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _shown(text: str) -> bool:
    """iOS shows 256 units (UTF-16) of a text and no more, also when the notification is opened."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2 <= 256


def _wire(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode()


class PhonePush:
    def __init__(self, settings: Settings, db: Database, transport: httpx.AsyncBaseTransport | None = None):
        self.s = settings
        self.db = db
        self.key: ec.EllipticCurvePrivateKey | None = None
        self._jwt = ("", 0.0)
        self._wakes: OrderedDict[str, list[float]] = OrderedDict()
        self._transport = transport
        self._http: httpx.AsyncClient | None = None
        if settings.apns_key_file:
            if not (settings.apns_key_id and settings.apns_team_id and settings.apns_topic):
                raise ValueError("APNS_KEY_FILE also needs APNS_KEY_ID, APNS_TEAM_ID and APNS_TOPIC")
            key = serialization.load_pem_private_key(Path(settings.apns_key_file).read_bytes(), password=None)
            if not isinstance(key, ec.EllipticCurvePrivateKey):
                raise ValueError("APNS_KEY_FILE is not an APNs key (.p8)")
            self.key = key

    @property
    def available(self) -> bool:
        return self.key is not None or bool(self.s.push_gateway)

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            # Apple speaks HTTP/2 only
            self._http = httpx.AsyncClient(http2=self._transport is None, transport=self._transport, timeout=10)
        return self._http

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    # -- the phones --------------------------------------------------------------------------------

    def register(self, account_id: str, body: dict[str, Any]) -> dict[str, Any]:
        token, environment = self._address(body)
        given = body.get("forms")
        forms = ",".join(f for f in (*FORMS, LOOK) if f in given) if isinstance(given, list) else ""
        device = str(body.get("device") or "")[:80]
        self.db.put_phone(account_id, token, environment, bool(body.get("preview", True)), device, forms)
        self.db.trim_phones(account_id, MAX_PHONES)
        return self.view(account_id)

    def view(self, account_id: str) -> dict[str, Any]:
        return {
            "available": self.available,
            "settled": True,  # `send` takes a notification back; a runtime asks before it tries
            LOOK: True,  # and it can have a phone look for a question
            "phones": [
                {"device": p["device"], "preview": bool(p["preview"]), "updated_at": p["updated_at"], "end": p["token"][-6:]}
                for p in self.db.phones(account_id)
            ],
        }

    @staticmethod
    def _address(body: dict[str, Any]) -> tuple[str, str]:
        token = str(body.get("token") or "").lower()
        environment = str(body.get("environment") or "production")
        if not TOKEN.fullmatch(token) or environment not in HOSTS:
            raise CloudError(400, "bad_request", "A device token and production or sandbox are needed")
        return token, environment

    # -- sending -----------------------------------------------------------------------------------

    async def send(self, account_id: str, body: dict[str, Any]) -> dict[str, Any]:
        phones = self.db.phones(account_id)
        if not phones:
            return {"sent": 0, "phones": 0}
        if not self.available:
            return {"sent": 0, "phones": len(phones), "error": "this relay has no key for notifications"}
        if body.get("kind") == "settled":
            return await self._take_back(phones, body)
        if body.get("kind") == LOOK:
            return await self._have_look(phones)
        kind = str(body.get("kind") or "background")
        kind = kind if kind in KINDS else "background"
        sent, error = 0, ""
        for phone in phones:
            if self.key is None:
                ok, why = await self._ask_gateway(phone, kind)
            else:
                ok, why = await self._apple(
                    phone["token"], phone["environment"], self._payload(body, kind, bool(phone["preview"]), phone["forms"])
                )
            if ok:
                sent += 1
            elif why == "gone":
                self.db.drop_phone(phone["token"])
            else:
                error = why
        return {"sent": sent, "phones": len(phones)} | ({"error": error} if error else {})

    async def _take_back(self, phones: list[Any], body: dict[str, Any]) -> dict[str, Any]:
        """Questions that were answered or ran out: a silent push, for the app to remove their
        notifications. Apple delivers few of these and promises none, so nothing depends on it."""
        given = body.get("ids")
        ids = [str(i)[:80] for i in given[:MAX_IDS]] if isinstance(given, list) else []
        out: dict[str, Any] = {"kind": "settled", "ids": ids}
        if isinstance(body.get("badge"), int):
            out["badge"] = max(0, min(999, body["badge"]))
        sent = 0
        for phone in phones if ids and self.key is not None else []:
            if not phone["forms"]:
                continue  # an app from before this does not know what to do with it
            payload = {"aps": {"content-available": 1}, "puck": out}
            ok, why = await self._apple(phone["token"], phone["environment"], payload, silent=True)
            sent += ok
            if why == "gone":
                self.db.drop_phone(phone["token"])
        return {"sent": sent, "phones": len(phones)}

    async def _have_look(self, phones: list[Any]) -> dict[str, Any]:
        sent = 0
        for phone in phones:
            if LOOK not in phone["forms"].split(","):
                continue
            ok, why = await (self._ask_gateway(phone, LOOK) if self.key is None else self._look(phone["token"], phone["environment"]))
            sent += ok
            if why == "gone":
                self.db.drop_phone(phone["token"])
        return {"sent": sent, "phones": len(phones)}

    async def _look(self, token: str, environment: str) -> tuple[bool, str]:
        """Nobody waits for the answer longer than a minute, so Apple need not keep it longer."""
        payload = {"aps": {"content-available": 1}, "puck": {"kind": LOOK}, "until": 0}
        return await self._apple(token, environment, payload, silent=True)

    async def wake(self, body: dict[str, Any], *, look: bool = False) -> dict[str, Any]:
        """For another person's relay: the phone's own token is the permission to wake it.
        ``look`` has an address of its own: an older relay would show a notification for it."""
        if not self.s.push_gateway_open or self.key is None:
            raise CloudError(404, "not_found", "This relay wakes no phones for others")
        token, environment = self._address(body)
        t = time.monotonic()
        recent = [x for x in self._wakes.pop(token, []) if t - x < 3600]
        if len(recent) >= WAKES_PER_HOUR:
            self._wakes[token] = recent
            raise CloudError(429, "rate_limited", "Too many notifications for this phone")
        self._wakes[token] = [*recent, t]
        while len(self._wakes) > 10_000:
            self._wakes.popitem(last=False)
        kind = str(body.get("kind") or "")
        ok, why = await (
            self._look(token, environment)
            if look
            else self._apple(token, environment, self._payload({}, kind if kind in KINDS else "background", False))
        )
        if why == "gone":
            raise CloudError(410, "gone", "This phone no longer takes notifications")
        if not ok:
            raise CloudError(502, "upstream", "Apple did not take the notification")
        return {"sent": 1}

    @staticmethod
    def _payload(body: dict[str, Any], kind: str, preview: bool, forms: str = "") -> dict[str, Any]:
        said = (str(body.get("title") or ""), str(body.get("body") or ""))
        title, text = said[0][:120], said[1][:600]
        alert: dict[str, Any] = {"title": title, "body": text} if preview and (title or text) else {"loc-key": PLAIN[kind]}
        aps: dict[str, Any] = {"alert": alert, "sound": "default", "thread-id": kind}
        if isinstance(body.get("badge"), int):
            aps["badge"] = max(0, min(999, body["badge"]))
        if kind in ("approval", "question"):
            aps["interruption-level"] = "time-sensitive"
        puck: dict[str, Any] = {"kind": kind, "url": str(body.get("url") or "/")[:300]}
        out: dict[str, Any] = {"aps": aps, "puck": puck}
        card, takes = str(body.get("id") or "")[:80], forms.split(",")
        if card and forms:
            puck["id"] = card
            if body.get("form") in FORMS and "open" in takes:
                aps["category"] = "puck.open"
                if body["form"] == "ask" and "ask" in takes and preview and (title, text) == said and _shown(text):
                    aps["category"] = "puck.ask"
                    # stands for the whole step, also what the words leave out; the answer names it
                    if re.fullmatch("[0-9a-f]{64}", str(body.get("mark") or "")):
                        puck["mark"] = body["mark"]
                    if len(_wire(out)) > MAX_PAYLOAD:
                        aps["category"] = "puck.open"
        while len(_wire(out)) > MAX_PAYLOAD and alert.get("body"):
            alert["body"] = alert["body"][:-50]
        if type(body.get("until")) is int and body["until"] > 0:
            out["until"] = body["until"]
        tag = str(body.get("tag") or "")[:60]
        return out | ({"tag": tag} if tag else {})

    async def _ask_gateway(self, phone: Any, kind: str) -> tuple[bool, str]:
        try:
            r = await self._client().post(
                self.s.push_gateway.rstrip("/") + ("/v1/push/look" if kind == LOOK else "/v1/push/wake"),
                json={"token": phone["token"], "environment": phone["environment"], "kind": kind},
            )
        except httpx.HTTPError as e:
            return False, type(e).__name__
        return r.status_code == 200, "gone" if r.status_code == 410 else f"the gateway answered {r.status_code}"

    async def _apple(self, token: str, environment: str, payload: dict[str, Any], *, silent: bool = False) -> tuple[bool, str]:
        t = int(time.time())
        headers = {
            "authorization": f"bearer {self._bearer()}",
            "apns-topic": self.s.apns_topic,
            "apns-push-type": "background" if silent else "alert",
            "apns-priority": "5" if silent else "10",
            # a question is worth delivering for as long as it waits
            "apns-expiration": str(max(t + 60, min(t + 2 * 86_400, payload.pop("until", t + 6 * 3600)))),
        }
        tag = payload.pop("tag", "")
        if tag:
            headers["apns-collapse-id"] = tag
        try:
            r = await self._client().post(f"{HOSTS[environment]}/3/device/{token}", headers=headers, content=_wire(payload))
        except httpx.HTTPError as e:
            log.warning("push: %s", type(e).__name__)
            return False, type(e).__name__
        if r.status_code == 200:
            return True, ""
        try:
            reason = str(r.json().get("reason") or "")
        except ValueError:
            reason = ""
        if r.status_code == 410 or reason in ("BadDeviceToken", "DeviceTokenNotForTopic", "Unregistered"):
            log.info("push: a phone is gone (%s)", reason)
            return False, "gone"
        log.warning("push: Apple answered %s %s", r.status_code, reason)
        return False, f"Apple answered {r.status_code} {reason}".strip()

    def _bearer(self) -> str:
        t = time.time()
        if self._jwt[1] > t:
            return self._jwt[0]
        assert self.key is not None
        head = _b64(json.dumps({"alg": "ES256", "kid": self.s.apns_key_id, "typ": "JWT"}).encode())
        claims = _b64(json.dumps({"iss": self.s.apns_team_id, "iat": int(t)}).encode())
        r, s = decode_dss_signature(self.key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        self._jwt = (f"{head}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}", t + JWT_TTL)
        return self._jwt[0]


__all__ = ["PhonePush"]

"""Notifications on the account's iPhones.

The agent's runtime asks the relay to notify (`POST /v1/me/push/send`); the relay sends to Apple
with the operator's own key (APNS_KEY_FILE, APNS_KEY_ID, APNS_TEAM_ID, APNS_TOPIC). A relay for an
app somebody else built has no such key: with PUSH_GATEWAY it asks that person's relay to wake the
phone instead. A wake carries the kind of the notification and nothing of what it says.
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
MAX_PHONES = 10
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
        self.db.put_phone(account_id, token, environment, bool(body.get("preview", True)), str(body.get("device") or "")[:80])
        self.db.trim_phones(account_id, MAX_PHONES)
        return self.view(account_id)

    def view(self, account_id: str) -> dict[str, Any]:
        return {
            "available": self.available,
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
        kind = str(body.get("kind") or "background")
        kind = kind if kind in KINDS else "background"
        sent, error = 0, ""
        for phone in phones:
            if self.key is None:
                ok, why = await self._ask_gateway(phone, kind)
            else:
                ok, why = await self._apple(phone["token"], phone["environment"], self._payload(body, kind, bool(phone["preview"])))
            if ok:
                sent += 1
            elif why == "gone":
                self.db.drop_phone(phone["token"])
            else:
                error = why
        return {"sent": sent, "phones": len(phones)} | ({"error": error} if error else {})

    async def wake(self, body: dict[str, Any]) -> dict[str, Any]:
        """For another person's relay: the phone's own token is the permission to wake it."""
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
        ok, why = await self._apple(token, environment, self._payload({}, kind if kind in KINDS else "background", False))
        if why == "gone":
            raise CloudError(410, "gone", "This phone no longer takes notifications")
        if not ok:
            raise CloudError(502, "upstream", "Apple did not take the notification")
        return {"sent": 1}

    @staticmethod
    def _payload(body: dict[str, Any], kind: str, preview: bool) -> dict[str, Any]:
        title, text = str(body.get("title") or "")[:120], str(body.get("body") or "")[:600]
        alert: dict[str, Any] = {"title": title, "body": text} if preview and (title or text) else {"loc-key": PLAIN[kind]}
        aps: dict[str, Any] = {"alert": alert, "sound": "default", "thread-id": kind}
        if isinstance(body.get("badge"), int):
            aps["badge"] = max(0, min(999, body["badge"]))
        if kind in ("approval", "question"):
            aps["interruption-level"] = "time-sensitive"
        out = {"aps": aps, "puck": {"kind": kind, "url": str(body.get("url") or "/")[:300]}}
        tag = str(body.get("tag") or "")[:60]
        return out | ({"tag": tag} if tag else {})

    async def _ask_gateway(self, phone: Any, kind: str) -> tuple[bool, str]:
        try:
            r = await self._client().post(
                self.s.push_gateway.rstrip("/") + "/v1/push/wake",
                json={"token": phone["token"], "environment": phone["environment"], "kind": kind},
            )
        except httpx.HTTPError as e:
            return False, type(e).__name__
        return r.status_code == 200, "gone" if r.status_code == 410 else f"the gateway answered {r.status_code}"

    async def _apple(self, token: str, environment: str, payload: dict[str, Any]) -> tuple[bool, str]:
        headers = {
            "authorization": f"bearer {self._bearer()}",
            "apns-topic": self.s.apns_topic,
            "apns-push-type": "alert",
            "apns-priority": "10",
            "apns-expiration": str(int(time.time()) + 6 * 3600),
        }
        tag = payload.pop("tag", "")
        if tag:
            headers["apns-collapse-id"] = tag
        try:
            r = await self._client().post(
                f"{HOSTS[environment]}/3/device/{token}", headers=headers, content=json.dumps(payload, ensure_ascii=False).encode()
            )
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

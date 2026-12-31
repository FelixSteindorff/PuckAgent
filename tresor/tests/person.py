"""Somebody's device: seals for the guard and signs, the way the web app and an iPhone do."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from puck_proof.box import CONFIRM, TRESOR, b64, derive, public_bytes, unb64
from puck_proof.people import step_message
from puck_tresor.pair import tidy

ORIGIN = "https://puck.example.org"


def seal(
    guard: bytes, body: dict[str, Any], code: str = "", label: bytes = TRESOR
) -> tuple[dict[str, Any], Any]:
    mine = ec.generate_private_key(ec.SECP256R1())
    sender = public_bytes(mine.public_key())
    shared = mine.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), guard)
    )
    there, back = derive(shared, tidy(code), sender, guard, label)
    nonce = os.urandom(12)
    data = there.encrypt(nonce, json.dumps(body).encode(), None)
    return {
        "key": b64(sender),
        "nonce": b64(nonce),
        "data": b64(data),
        **({"pair": True} if code else {}),
    }, back


class Signer:
    """A key in a device: a passkey for ``origin`` or a paired app's."""

    def __init__(self, origin: str = ORIGIN):
        self.origin = origin
        self.host = origin.split("//")[1].split(":")[0]
        self.credential = b64(os.urandom(16))
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.flags = 0b101

    @property
    def key(self) -> str:
        return b64(
            self.private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
        )

    def sign(self, data: bytes) -> str:
        return b64(self.private.sign(data, ec.ECDSA(hashes.SHA256())))

    def _data(self, kind: str, challenge: bytes) -> tuple[bytes, bytes]:
        client = {"type": kind, "challenge": b64(challenge), "origin": self.origin}
        auth = hashlib.sha256(self.host.encode()).digest() + bytes([self.flags, 0, 0, 0, 0])
        return json.dumps(client).encode(), auth

    def made(self, challenge: str) -> dict[str, str]:
        client, auth = self._data("webauthn.create", unb64(challenge))
        return {
            "client_data": b64(client),
            "auth_data": b64(auth),
            "key": self.key,
            "credential": self.credential,
        }

    def passkey(self, message: bytes) -> dict[str, str]:
        client, auth = self._data("webauthn.get", hashlib.sha256(message).digest())
        return {
            "kind": "passkey",
            "credential": self.credential,
            "client_data": b64(client),
            "auth_data": b64(auth),
            "signature": self.sign(auth + hashlib.sha256(client).digest()),
        }


class Person:
    """``send`` passes a sealed message on, as Puck does."""

    def __init__(self, guard: str, send: Callable[[dict[str, Any]], dict[str, Any]]):
        self.guard, self.send, self.client = unb64(guard), send, ""

    def call(self, call: str, code: str = "", **body: Any) -> dict[str, Any]:
        message, back = seal(self.guard, {"call": call, "client": self.client, **body}, code)
        answer = self.send(message)
        out = json.loads(back.decrypt(unb64(answer["nonce"]), unb64(answer["data"]), None))
        assert isinstance(out, dict)
        return out

    def pair(self, code: str, name: str = "Firefox") -> dict[str, Any]:
        out = self.call("pair", code, name=name)
        self.client = out.get("client", "")
        return out

    def change(self, what: str, **body: Any) -> dict[str, Any]:
        return self.call("change", what=what, **body)

    def answer(self, approve: bool = True, minutes: int = 30, **proof: Any) -> dict[str, Any]:
        request = self.call("state")["request"]
        wanted = json.loads(request)["id"] if request else ""
        return self.call("decide", id=wanted, approve=approve, minutes=minutes, proof=proof)

    def step(self, details: str, label: bytes = CONFIRM, **proof: Any) -> dict[str, Any]:
        """What Puck passes on when a step of its own is confirmed with this device."""
        about = b64(hashlib.sha256(step_message(details)).digest())
        body = {"client": self.client, "about": about, "proof": proof}
        return {**seal(self.guard, body, label=label)[0], "details": details}

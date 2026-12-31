"""What keeps things shut: the stored state, and the messages between a person's device and the
one who checks it. Whoever passes those on cannot read them."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from collections import OrderedDict
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


class BoxError(Exception):
    pass


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: object) -> bytes:
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        raise BoxError
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        raise BoxError from None


class Store:
    """JSON files encrypted with a key that is not kept beside them."""

    def __init__(self, folder: Path, key: bytes):
        if len(key) < 32:
            raise ValueError("the key file is missing or too short")
        self.folder = folder
        self._cipher = AESGCM(hashlib.sha256(b"puck-tresor-store\0" + key).digest())

    def read(self, name: str) -> dict[str, Any] | None:
        """None when there is no such file; an error when it is not ours or the key is another."""
        try:
            data = (self.folder / name).read_bytes()
        except FileNotFoundError:
            return None
        try:
            out = json.loads(self._cipher.decrypt(data[:12], data[12:], name.encode()))
        except (InvalidTag, ValueError):
            raise BoxError from None
        return out if isinstance(out, dict) else {}

    def write(self, name: str, value: dict[str, Any]) -> None:
        nonce = os.urandom(12)
        data = nonce + self._cipher.encrypt(nonce, json.dumps(value).encode(), name.encode())
        new = self.folder / (name + ".new")
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        new.replace(self.folder / name)

    def delete(self, name: str) -> None:
        (self.folder / name).unlink(missing_ok=True)


def public_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


#: what a key is derived for, so that a message to one of the two never opens at the other
TRESOR, CONFIRM = b"puck-tresor-1", b"puck-confirm-1"


def derive_raw(
    shared: bytes, code: str, sender: bytes, guard: bytes, label: bytes = TRESOR
) -> bytes:
    info = label + sender + guard
    return HKDF(hashes.SHA256(), 64, code.encode() or None, info).derive(shared)


def derive(
    shared: bytes, code: str, sender: bytes, guard: bytes, label: bytes = TRESOR
) -> tuple[AESGCM, AESGCM]:
    """One key for the message, one for its answer. ``code`` is the pairing code while a device
    is introduced: without it neither side can be played by somebody in between."""
    raw = derive_raw(shared, code, sender, guard, label)
    return AESGCM(raw[:32]), AESGCM(raw[32:])


class Envelope:
    """Opens what a device sealed for this guard, once."""

    def __init__(self, private: ec.EllipticCurvePrivateKey, label: bytes = TRESOR):
        self._private, self._label = private, label
        self.public = public_bytes(private.public_key())
        self._seen: OrderedDict[bytes, None] = OrderedDict()

    def open(self, message: dict[str, Any], code: str = "") -> tuple[dict[str, Any], AESGCM]:
        sender, nonce, data = (unb64(message.get(name)) for name in ("key", "nonce", "data"))
        if sender in self._seen or len(nonce) != 12:
            raise BoxError
        try:
            peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender)
            shared = self._private.exchange(ec.ECDH(), peer)
            there, back = derive(shared, code, sender, self.public, self._label)
            body = json.loads(there.decrypt(nonce, data, None))
        except (InvalidTag, ValueError):
            raise BoxError from None
        if not isinstance(body, dict):
            raise BoxError
        self._seen[sender] = None
        while len(self._seen) > 4096:
            self._seen.popitem(last=False)
        return body, back


def reply(back: AESGCM, answer: dict[str, Any]) -> dict[str, str]:
    nonce = os.urandom(12)
    return {
        "nonce": b64(nonce),
        "data": b64(back.encrypt(nonce, json.dumps(answer).encode(), None)),
    }

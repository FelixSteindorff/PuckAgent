"""How a person shows that it is them: a passkey, a PIN or a paired app's key. All of it is
checked here, never by Puck."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from typing import Any
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.serialization import load_der_public_key

from puck_proof.box import BoxError, b64, unb64

PIN_TRIES = 5
PIN_MIN, PIN_MAX = 6, 128


class NotThem(Exception):
    pass


# ---------------------------------------------------------------------------- PIN
def weak(pin: str) -> bool:
    """Shorter than six, one character over and over, or counting up or down."""
    if not PIN_MIN <= len(pin) <= PIN_MAX or len(set(pin)) < 3:
        return True
    steps = {ord(b) - ord(a) for a, b in zip(pin, pin[1:], strict=False)}
    return steps in ({1}, {-1})


def _scrypt(pin: str, salt: bytes) -> bytes:
    return hashlib.scrypt(pin.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)


def new_pin(pin: str) -> dict[str, Any]:
    salt = os.urandom(16)
    return {"salt": b64(salt), "hash": b64(_scrypt(pin, salt)), "failed": 0}


def pin_fits(saved: dict[str, Any], pin: str) -> bool:
    return hmac.compare_digest(_scrypt(pin[:PIN_MAX], unb64(saved["salt"])), unb64(saved["hash"]))


# ---------------------------------------------------------------------------- signatures
def message(details: str, minutes: int) -> bytes:
    """What is signed: the request word for word as it was shown, and for how long."""
    return f"puck-tresor-approve\n{minutes}\n{details}".encode()


def step_message(details: str) -> bytes:
    """The same for one step of Puck, or one change of these means, with a prefix of its own: a
    signature for one is none for the other."""
    return f"puck-confirm-step\n{details}".encode()


def _verify(spki: bytes, signature: bytes, data: bytes) -> None:
    try:
        key = load_der_public_key(spki)
        if isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
        elif isinstance(key, rsa.RSAPublicKey):
            key.verify(signature, data, padding.PKCS1v15(), hashes.SHA256())
        elif isinstance(key, ed25519.Ed25519PublicKey):
            key.verify(signature, data)
        else:
            raise NotThem
    except (InvalidSignature, ValueError):
        raise NotThem from None


def check_device(device: dict[str, Any], signature: str, data: bytes) -> None:
    try:
        _verify(unb64(device["key"]), unb64(signature), data)
    except BoxError:
        raise NotThem from None


def new_device(key: str) -> str:
    """A paired app's key: P-256, as the Secure Enclave of an iPhone makes them."""
    try:
        loaded = load_der_public_key(unb64(key))
    except (BoxError, ValueError):
        raise NotThem from None
    if not isinstance(loaded, ec.EllipticCurvePublicKey) or loaded.curve.name != "secp256r1":
        raise NotThem
    return key


# ---------------------------------------------------------------------------- passkeys
def origin_host(origin: str) -> str:
    """The host a passkey may belong to. Browsers offer them on https and on localhost only."""
    try:
        parts = urlsplit(origin)
        host = parts.hostname or ""
    except ValueError:
        raise NotThem from None
    local = host == "localhost" or host.endswith(".localhost")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise NotThem
    if not host or parts.path or parts.query or parts.fragment or "@" in parts.netloc:
        raise NotThem
    return host


def _client_data(raw: bytes, kind: str, challenge: bytes) -> str:
    try:
        client = json.loads(raw)
        given = unb64(client["challenge"])
    except (BoxError, ValueError, KeyError, TypeError):
        raise NotThem from None
    if client.get("type") != kind or not hmac.compare_digest(given, challenge):
        raise NotThem
    if client.get("crossOrigin"):
        raise NotThem
    return str(client.get("origin") or "")


def _auth_data(raw: bytes, host: str) -> None:
    """For this site, with the person there and recognised (fingerprint, face, device PIN)."""
    if len(raw) < 37 or not hmac.compare_digest(raw[:32], hashlib.sha256(host.encode()).digest()):
        raise NotThem
    if raw[32] & 0b101 != 0b101:
        raise NotThem


def new_passkey(given: dict[str, Any], challenge: bytes) -> dict[str, str]:
    try:
        origin = _client_data(unb64(given.get("client_data")), "webauthn.create", challenge)
        host = origin_host(origin)
        _auth_data(unb64(given.get("auth_data")), host)
        key = unb64(given.get("key"))
        load_der_public_key(key)
        credential = unb64(given.get("credential"))
    except (BoxError, ValueError):
        raise NotThem from None
    if not 1 <= len(credential) <= 1023:
        raise NotThem
    return {"credential": b64(credential), "key": b64(key), "origin": origin, "host": host}


def check_passkey(saved: dict[str, Any], given: dict[str, Any], challenge: bytes) -> None:
    try:
        client, auth = unb64(given.get("client_data")), unb64(given.get("auth_data"))
        signature = unb64(given.get("signature"))
    except BoxError:
        raise NotThem from None
    if _client_data(client, "webauthn.get", challenge) != saved["origin"]:
        raise NotThem
    _auth_data(auth, saved["host"])
    _verify(unb64(saved["key"]), signature, auth + hashlib.sha256(client).digest())

"""A throwaway Bitwarden server's accounts, made from outside: what the web vault does in the
browser (keys, an organisation, collections, entries), for the tests against a real server.

Every key and password in here is made up on the spot and gone with the server.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

ROUNDS = 600_000


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def seal(plain: str | bytes, key: bytes) -> str:
    """Bitwarden's type 2 string: AES-256-CBC with HMAC-SHA256, ``key`` is both, 64 bytes."""
    raw = plain.encode() if isinstance(plain, str) else plain
    pad = padding.PKCS7(128).padder()
    iv = os.urandom(16)
    enc = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).encryptor()
    ct = enc.update(pad.update(raw) + pad.finalize()) + enc.finalize()
    mac = hmac.new(key[32:], iv + ct, hashlib.sha256).digest()
    return f"2.{b64(iv)}|{b64(ct)}|{b64(mac)}"


def seal_for(public: rsa.RSAPublicKey, data: bytes) -> str:
    """Type 4: RSA-OAEP with SHA-1, how an organisation's key reaches a member."""
    oaep = rsa_padding.OAEP(rsa_padding.MGF1(hashes.SHA1()), hashes.SHA1(), None)
    return "4." + b64(public.encrypt(data, oaep))


@dataclass
class Account:
    email: str
    password: str
    token: str = ""
    user_id: str = ""
    private: rsa.RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )

    def keys(self) -> tuple[str, str, str, str]:
        """Password hash, sealed user key, public key, sealed private key."""
        master = hashlib.pbkdf2_hmac("sha256", self.password.encode(), self.email.encode(), ROUNDS)
        hashed = b64(hashlib.pbkdf2_hmac("sha256", master, self.password.encode(), 1))
        stretched = b"".join(
            HKDFExpand(hashes.SHA256(), 32, info).derive(master) for info in (b"enc", b"mac")
        )
        user_key = os.urandom(64)
        private = self.private.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        public = self.private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        return hashed, seal(user_key, stretched), b64(public), seal(private, user_key)


class Server:
    def __init__(self, url: str, ca: str):
        self.url = url.rstrip("/")
        self.tls = ssl.create_default_context(cafile=ca)

    def call(
        self, method: str, path: str, body: Any = None, token: str = "", form: bool = False
    ) -> Any:
        headers = {
            "Accept": "application/json",
            "Bitwarden-Client-Version": "2026.11.0",
            "Device-Type": "8",
        }
        data = None
        if body is not None:
            data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
            headers["Content-Type"] = (
                "application/x-www-form-urlencoded" if form else "application/json"
            )
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(self.url + path, data, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30, context=self.tls) as answer:
                raw = answer.read()
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{method} {path}: {exc.code} {exc.read()[:400]!r}") from exc
        return json.loads(raw) if raw else None

    def register(self, email: str) -> Account:
        account = Account(email, b64(os.urandom(18)))
        hashed, key, public, private = account.keys()
        # without mail set up the server hands the token out instead of sending it
        token = self.call(
            "POST",
            "/identity/accounts/register/send-verification-email",
            {"email": email, "name": "Test", "receiveMarketingEmails": False},
        )
        self.call(
            "POST",
            "/identity/accounts/register/finish",
            {
                "email": email,
                "emailVerificationToken": token,
                "masterPasswordHash": hashed,
                "key": key,
                "kdf": 0,
                "kdfIterations": ROUNDS,
                "keys": {"publicKey": public, "encryptedPrivateKey": private},
            },
        )
        answer = self.call(
            "POST",
            "/identity/connect/token",
            {
                "grant_type": "password",
                "username": email,
                "password": hashed,
                "scope": "api offline_access",
                "client_id": "web",
                "deviceType": 9,
                "deviceIdentifier": str(uuid.uuid4()),
                "deviceName": "test",
            },
            form=True,
        )
        account.token = answer["access_token"]
        account.user_id = self.call("GET", "/api/accounts/profile", token=account.token)["id"]
        return account

    def share(
        self, owner: Account, member: Account, names: list[str]
    ) -> tuple[str, bytes, dict[str, str]]:
        """An organisation of ``owner`` with these collections, ``member`` in the first only,
        read-only. Gives its id, its key and the collections' ids."""
        key = os.urandom(64)
        org = self.call(
            "POST",
            "/api/organizations",
            {
                "billingEmail": owner.email,
                "name": "Test",
                "planType": 0,
                "collectionName": seal(names[0], key),
                "key": seal_for(owner.private.public_key(), key),
                "keys": None,
            },
            owner.token,
        )["id"]
        ids = {}
        first = self.call("GET", f"/api/organizations/{org}/collections", token=owner.token)["data"]
        ids[names[0]] = first[0]["id"]
        for name in names[1:]:
            made = self.call(
                "POST",
                f"/api/organizations/{org}/collections",
                {"name": seal(name, key), "groups": [], "users": []},
                owner.token,
            )
            ids[name] = made["id"]
        access = {"id": ids[names[0]], "readOnly": True, "hidePasswords": False, "manage": False}
        self.call(
            "POST",
            f"/api/organizations/{org}/users/invite",
            {
                "emails": [member.email],
                "type": 2,
                "collections": [access],
                "groups": [],
                "permissions": {},
                "accessAll": False,
            },
            owner.token,
        )
        users = self.call("GET", f"/api/organizations/{org}/users", token=owner.token)["data"]
        invited = next(u for u in users if u["email"] == member.email)
        self.call(
            "POST",
            f"/api/organizations/{org}/users/{invited['id']}/confirm",
            {"key": seal_for(member.private.public_key(), key)},
            owner.token,
        )
        return org, key, ids

    def add_login(
        self,
        owner: Account,
        org: str,
        key: bytes,
        collection: str,
        name: str,
        username: str,
        password: str,
        uris: list[tuple[str, int | None]],
        totp: str | None = None,
    ) -> str:
        login = {
            "username": seal(username, key),
            "password": seal(password, key),
            "totp": seal(totp, key) if totp else None,
            "uris": [
                {
                    "uri": seal(uri, key),
                    "match": match,
                    "uriChecksum": seal(b64(hashlib.sha256(uri.encode()).digest()), key),
                }
                for uri, match in uris
            ],
        }
        cipher = {"type": 1, "organizationId": org, "name": seal(name, key), "login": login}
        made = self.call(
            "POST",
            "/api/ciphers/create",
            {"cipher": cipher, "collectionIds": [collection]},
            owner.token,
        )
        return str(made["id"])

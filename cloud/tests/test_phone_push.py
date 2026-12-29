"""Notifications on iPhones: the relay sends to Apple, or asks another relay to wake the phone."""

from __future__ import annotations

import json

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from test_accounts import auth, make
from test_cloud import sign_up

from nanomuse_cloud.phone_push import WAKES_PER_HOUR, PhonePush

TOKEN = "ab" * 32


def with_key(app, settings, tmp_path, answers, **more):
    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "key.p8"
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    fields = {"apns_key_file": str(path), "apns_key_id": "K1", "apns_team_id": "T1", "apns_topic": "org.example.puck"} | more
    for name, value in fields.items():
        object.__setattr__(settings, name, value)
    seen: list[httpx.Request] = []

    def apple(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answers.pop(0) if answers else httpx.Response(200)

    app.state.phone_push = PhonePush(settings, app.state.cloud.db, httpx.MockTransport(apple))
    return seen


async def test_a_phone_registers_and_hears_from_the_runtime(tmp_path):
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "phone"))["api_key"]
    other = (await sign_up(client, sender, "13800138099", "phone"))["api_key"]
    assert (await client.get("/v1/me/push", headers=auth(key))).json() == {"available": False, "phones": []}
    answers: list[httpx.Response] = []
    seen = with_key(app, settings, tmp_path, answers)
    path = "/v1/me/push/phone"
    assert (await client.put(path, json={"token": TOKEN})).status_code == 401
    assert (await client.put(path, headers=auth(key), json={"token": "../x"})).status_code == 400
    view = (await client.put(path, headers=auth(key), json={"token": TOKEN, "device": "iPhone"})).json()
    assert view["available"] and view["phones"][0]["device"] == "iPhone" and TOKEN not in json.dumps(view)

    note = {"title": "Approval", "body": "Send the mail?", "kind": "approval", "tag": "a-1", "url": "/?thread=x", "badge": 2}
    assert (await client.post("/v1/me/push/send", headers=auth(other), json=note)).json() == {"sent": 0, "phones": 0}
    assert (await client.post("/v1/me/push/send", headers=auth(key), json=note)).json() == {"sent": 1, "phones": 1}
    sent = seen[-1]
    assert str(sent.url) == f"https://api.push.apple.com/3/device/{TOKEN}"
    assert sent.headers["apns-topic"] == "org.example.puck" and sent.headers["apns-collapse-id"] == "a-1"
    body = json.loads(sent.content)
    assert body["aps"]["alert"] == {"title": "Approval", "body": "Send the mail?"} and body["aps"]["badge"] == 2
    assert body["puck"] == {"kind": "approval", "url": "/?thread=x"} and "tag" not in body

    # without a preview nothing of the words leaves for Apple
    await client.put(path, headers=auth(key), json={"token": TOKEN, "preview": False})
    await client.post("/v1/me/push/send", headers=auth(key), json=note)
    assert b"Send the mail" not in seen[-1].content and b"loc-key" in seen[-1].content

    # a server error keeps the phone; a phone that is gone is forgotten
    answers.append(httpx.Response(500, json={"reason": "InternalServerError"}))
    out = (await client.post("/v1/me/push/send", headers=auth(key), json=note)).json()
    assert out["sent"] == 0 and "500" in out["error"]
    answers.append(httpx.Response(410, json={"reason": "Unregistered"}))
    await client.post("/v1/me/push/send", headers=auth(key), json=note)
    assert (await client.get("/v1/me/push", headers=auth(key))).json()["phones"] == []


async def test_only_the_owner_removes_a_phone_and_an_account_takes_it_along(tmp_path):
    app, client, sender, _up, cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "phone"))["api_key"]
    other = (await sign_up(client, sender, "13800138099", "phone"))["api_key"]
    with_key(app, settings, tmp_path, [])
    await client.put("/v1/me/push/phone", headers=auth(key), json={"token": TOKEN})
    await client.post("/v1/me/push/phone/remove", headers=auth(other), json={"token": TOKEN})
    assert len((await client.get("/v1/me/push", headers=auth(key))).json()["phones"]) == 1
    assert (await client.post("/v1/me/push/phone/remove", headers=auth(key), json={"token": TOKEN})).json()["phones"] == []
    account = (await client.put("/v1/me/push/phone", headers=auth(key), json={"token": TOKEN})) and cloud.db
    assert (await client.post("/v1/auth/delete", headers=auth(key))).status_code == 204
    assert account._conn.execute("SELECT COUNT(*) FROM phones").fetchone()[0] == 0


async def test_another_relay_wakes_a_phone_without_any_words(tmp_path):
    app, client, _sender, _up, _cloud, settings = make()
    seen = with_key(app, settings, tmp_path, [])
    ask = {"token": TOKEN, "environment": "production", "kind": "question", "title": "secret"}
    assert (await client.post("/v1/push/wake", json=ask)).status_code == 404
    object.__setattr__(settings, "push_gateway_open", True)
    assert (await client.post("/v1/push/wake", json=ask)).json() == {"sent": 1}
    assert b"secret" not in seen[-1].content and b"Puck has a question" in seen[-1].content
    for _ in range(WAKES_PER_HOUR - 1):
        await client.post("/v1/push/wake", json=ask)
    assert (await client.post("/v1/push/wake", json=ask)).status_code == 429


async def test_a_relay_without_a_key_asks_the_gateway():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "phone"))["api_key"]
    object.__setattr__(settings, "push_gateway", "https://push.example.org")
    seen: list[httpx.Request] = []

    def gateway(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"sent": 1})

    app.state.phone_push = PhonePush(settings, app.state.cloud.db, httpx.MockTransport(gateway))
    await client.put("/v1/me/push/phone", headers=auth(key), json={"token": TOKEN})
    out = await client.post("/v1/me/push/send", headers=auth(key), json={"title": "private", "body": "words", "kind": "approval"})
    assert out.json() == {"sent": 1, "phones": 1}
    assert str(seen[-1].url) == "https://push.example.org/v1/push/wake"
    assert json.loads(seen[-1].content) == {"token": TOKEN, "environment": "production", "kind": "approval"}


def test_half_a_key_is_refused_at_startup(tmp_path):
    _app, _client, _sender, _up, cloud, settings = make()
    object.__setattr__(settings, "apns_key_file", str(tmp_path / "key.p8"))
    with pytest.raises(ValueError):
        PhonePush(settings, cloud.db)

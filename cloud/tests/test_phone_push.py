"""Notifications on iPhones: the relay sends to Apple, or asks another relay to wake the phone."""

from __future__ import annotations

import json
import sqlite3
import time

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from test_accounts import auth, make
from test_cloud import sign_up

from nanomuse_cloud.db import Database
from nanomuse_cloud.phone_push import WAKES_PER_HOUR, PhonePush

TOKEN = "ab" * 32


def with_key(app, settings, tmp_path, answers, **more):
    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "key.p8"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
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
    assert (await client.get("/v1/me/push", headers=auth(key))).json() == {"available": False, "settled": True, "look": True, "phones": []}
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
    await client.put("/v1/me/push/phone", headers=auth(key), json={"token": TOKEN, "forms": ["look"]})
    await client.post("/v1/me/push/send", headers=auth(key), json={"kind": "look"})
    assert str(seen[-1].url) == "https://push.example.org/v1/push/look"


def test_half_a_key_is_refused_at_startup(tmp_path):
    _app, _client, _sender, _up, cloud, settings = make()
    object.__setattr__(settings, "apns_key_file", str(tmp_path / "key.p8"))
    with pytest.raises(ValueError):
        PhonePush(settings, cloud.db)


async def ready(tmp_path, **phone):
    app, client, sender, _up, cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "phone"))["api_key"]
    seen = with_key(app, settings, tmp_path, [])
    await client.put("/v1/me/push/phone", headers=auth(key), json={"token": TOKEN, **phone})

    async def send(**note):
        await client.post("/v1/me/push/send", headers=auth(key), json={"kind": "approval", **note})
        return seen[-1], json.loads(seen[-1].content)

    return send, seen, cloud


ASK = {"title": "Send mail to Anna?", "body": "To anna@example.com.", "id": "ap_1", "form": "ask", "until": 0}


@pytest.mark.parametrize(
    ("phone", "note", "category"),
    [
        ({"forms": ["ask", "open"]}, {}, "puck.ask"),
        ({"forms": ["ask", "open"]}, {"form": "open"}, "puck.open"),
        ({"forms": ["open"]}, {}, "puck.open"),
        ({"forms": ["ask", "open"], "preview": False}, {}, "puck.open"),
        ({"forms": ["ask", "open"]}, {"body": "x" * 256}, "puck.ask"),
        ({"forms": ["ask", "open"]}, {"body": "x" * 257}, "puck.open"),
        ({"forms": ["ask", "open"]}, {"body": "\U0001f389" * 129}, "puck.open"),
        ({"forms": ["ask", "open"]}, {"title": "x" * 121}, "puck.open"),
        ({"forms": ["ask", "open"]}, {"form": "else"}, None),
        ({"forms": ["nonsense"]}, {}, None),
        ({}, {}, None),
    ],
)
async def test_a_yes_stands_only_under_the_whole_question(tmp_path, phone, note, category):
    send, _seen, _cloud = await ready(tmp_path, **phone)
    _, body = await send(**ASK | note)
    assert body["aps"].get("category") == category
    # an app from before the buttons gets what it always got
    assert body["puck"].get("id") == ("ap_1" if phone.get("forms", ["x"])[0] in ("ask", "open") else None)


async def test_the_mark_of_the_whole_step_goes_along_with_a_yes_only(tmp_path):
    send, _seen, _cloud = await ready(tmp_path, forms=["ask", "open"])
    mark = "ab" * 32
    assert (await send(**ASK | {"mark": mark}))[1]["puck"]["mark"] == mark
    for more in ({"form": "open", "mark": mark}, {"mark": "x" * 64}, {"mark": 7}, {}):
        assert "mark" not in (await send(**ASK | more))[1]["puck"]


async def test_a_question_lives_as_long_as_it_waits_and_fits_apples_limit(tmp_path):
    send, _seen, _cloud = await ready(tmp_path, forms=["ask", "open"])
    until = int(time.time()) + 24 * 3600
    request, body = await send(**ASK | {"until": until, "body": "\U0001f389" * 600})
    assert request.headers["apns-expiration"] == str(until) and "until" not in body
    assert len(request.content) <= 4096
    request, body = await send(
        **ASK | {"title": "\U0001f389" * 120, "body": "\U0001f389" * 600, "url": "/" + "\U0001f389" * 299, "id": "\U0001f389" * 80}
    )
    assert len(request.content) <= 4096 and body["aps"]["category"] == "puck.open"


async def test_an_answered_question_is_taken_back_silently(tmp_path):
    send, seen, _cloud = await ready(tmp_path, forms=["ask", "open"])
    request, body = await send(kind="settled", ids=["ap_1", "ap_2"], badge=1)
    assert (request.headers["apns-push-type"], request.headers["apns-priority"]) == ("background", "5")
    assert body == {"aps": {"content-available": 1}, "puck": {"kind": "settled", "ids": ["ap_1", "ap_2"], "badge": 1}}


async def test_a_phone_looks_for_a_question_and_only_one_that_knows_how(tmp_path):
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "phone"))["api_key"]
    seen = with_key(app, settings, tmp_path, [], push_gateway_open=True)
    for token, forms in ((TOKEN, ["ask", "open", "look"]), ("cd" * 32, ["ask", "open"])):
        await client.put("/v1/me/push/phone", headers=auth(key), json={"token": token, "forms": forms})
    # whatever the runtime sends along stays here
    body = {"kind": "look", "title": "where are you", "url": "/x", "badge": 3}
    assert (await client.post("/v1/me/push/send", headers=auth(key), json=body)).json() == {"sent": 1, "phones": 2}
    (sent,) = seen
    assert sent.url.path.endswith(TOKEN) and sent.headers["apns-push-type"] == "background" and sent.headers["apns-priority"] == "5"
    assert json.loads(sent.content) == {"aps": {"content-available": 1}, "puck": {"kind": "look"}}
    assert int(sent.headers["apns-expiration"]) <= time.time() + 61
    # for another person's relay the same, at an address an older one does not have
    assert (await client.post("/v1/push/look", json={"token": TOKEN})).json() == {"sent": 1}
    assert json.loads(seen[-1].content) == json.loads(sent.content)


async def test_an_older_app_is_not_sent_what_it_does_not_know(tmp_path):
    send, seen, _cloud = await ready(tmp_path)
    await send(**ASK)
    before = len(seen)
    await send(kind="settled", ids=["ap_1"])
    assert len(seen) == before


async def test_phones_of_an_older_database_get_the_new_column(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE phones (token TEXT PRIMARY KEY, account_id TEXT NOT NULL, environment TEXT NOT NULL DEFAULT 'production',"
        " preview INTEGER NOT NULL DEFAULT 1, device TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL)"
    )
    old.execute("INSERT INTO phones VALUES ('t', 'a', 'production', 1, 'iPhone', 1)")
    old.commit()
    old.close()
    assert [p["forms"] for p in Database(str(path)).phones("a")] == [""]


async def test_why_an_answer_came_too_late_reaches_the_phone():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "phone"))["api_key"]
    object.__setattr__(settings, "model_roles", True)
    error = {"message": "answered", "type": "upstream", "reason": "answered", "approved": False, "on": "web", "path": "/private"}
    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(410, json={"error": error})))
    r = await client.post("/v1/me/plan", headers=auth(key), json={"op": "approval_decide", "id": "ap_1", "approved": True})
    said = r.json()["error"]
    assert r.status_code == 410 and said["code"] == "gone" and "path" not in said
    assert (said["reason"], said["approved"], said["on"]) == ("answered", False, "web")

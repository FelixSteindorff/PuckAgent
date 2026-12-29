"""MCP servers the person shares with every device of the account."""

from __future__ import annotations

import json
from dataclasses import replace

from fastapi.testclient import TestClient
from test_accounts import auth, make
from test_cloud import sign_up
from test_hub import connect, hello
from test_hub import sign_up as ws_sign_up

from nanomuse_cloud.api import create_app
from nanomuse_cloud.config import Settings
from nanomuse_cloud.db import Database
from nanomuse_cloud.senders import LogSender
from nanomuse_cloud.service import Cloud

MAIL = {"url": "https://box.example/mcp?token=q-secret", "headers": {"Authorization": "Bearer h-secret"}, "note": "Mail and calendar"}


async def test_shared_with_every_device_and_encrypted():
    app, client, sender, up, cloud, settings = make()
    key = (await sign_up(client, sender, "13800138000", "a"))["api_key"]
    other = (await sign_up(client, sender, "13900139000", "b"))["api_key"]
    path = "/v1/me/connectors/mail"
    put = await client.put(path, json=MAIL, headers={**auth(key), "X-NanoMuse-Device": "phone-a"})
    assert put.status_code == 200, put.text
    got = (await client.get("/v1/me/connectors?kind=computer", headers=auth(key))).json()
    assert got == {"connectors": [{"name": "mail", **MAIL, "shared": True, "device": "phone-a"}], "can_share": True, "share_new": True}
    assert (await client.get("/v1/me/connectors", headers=auth(other))).json()["connectors"] == []
    with cloud.db.tx() as c:
        saved = str(tuple(c.execute("SELECT * FROM account_connectors").fetchone()))
    assert "secret" not in saved and "box.example" not in saved

    assert (await client.delete(path, headers=auth(other))).json() == {"deleted": False}
    assert (await client.delete(path, headers=auth(key))).json() == {"deleted": True}
    assert (await client.get("/v1/me/connectors", headers=auth(key))).json()["connectors"] == []
    assert (await client.put(path, json=MAIL)).status_code == 401


async def test_the_operators_entry_for_a_kind_wins(tmp_path):
    app, client, sender, up, cloud, settings = make()
    key = (await sign_up(client, sender, "13800138000", "a"))["api_key"]
    account = cloud.authenticate(key).account_id
    file = tmp_path / "connectors.json"
    row = {"name": "sources", "url": "https://box.example/mcp", "headers": {"Authorization": "Bearer phone"}}
    file.write_text(json.dumps({account: {"phone": [row]}}))
    cloud.s = replace(cloud.s, connectors_file=str(file))
    await client.put("/v1/me/connectors/mail", json=MAIL, headers=auth(key))
    # the same server under another name: the phone keeps the key made for phones
    assert (await client.get("/v1/me/connectors?kind=phone", headers=auth(key))).json()["connectors"] == [row]
    computer = (await client.get("/v1/me/connectors?kind=computer", headers=auth(key))).json()["connectors"]
    assert [r["name"] for r in computer] == ["mail"]


async def test_what_is_refused():
    app, client, sender, up, cloud, settings = make()
    key = (await sign_up(client, sender, "13800138000", "a"))["api_key"]

    async def put(name="mail", **body):
        return (await client.put(f"/v1/me/connectors/{name}", json={**MAIL, **body}, headers=auth(key))).status_code

    assert await put(name="a%20b") == 400
    for url in ("", "ftp://x/y", "http://127.0.0.1:8000/mcp", "http://localhost/mcp", "https://a:b@x.example/", "https://[x/"):
        assert await put(url=url) == 400, url
    for headers in ([1], {"a b": "x"}, {"X": "a\r\nY: b"}, {"X": 1}, {f"X{i}": "" for i in range(17)}):
        assert await put(headers=headers) == 400, headers
    for i in range(32):
        assert await put(name=f"n{i}") == 200
    assert await put(name="n32") == 409
    assert await put(name="n0") == 200


def test_the_other_devices_hear_of_it():
    settings = Settings(database=":memory:", secret="test-secret", public_base="http://cloud.test")
    sender = LogSender()
    cloud = Cloud(settings, Database(":memory:"), sender)
    with TestClient(create_app(settings, cloud)) as tc:
        tc.sender = sender
        key = ws_sign_up(tc, "13800138000")
        with connect(tc, key) as ws:
            ws.send_json(hello("phone", "phone-1", "Phone"))
            assert ws.receive_json()["type"] == "welcome"
            assert ws.receive_json()["type"] == "devices"
            headers = {**auth(key), "X-NanoMuse-Device": "pc-1"}
            assert tc.put("/v1/me/connectors/mail", json=MAIL, headers=headers).status_code == 200
            assert ws.receive_json() == {"type": "connectors", "device": "pc-1"}

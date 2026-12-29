"""The Feed on every device of an account (/v1/sync/feed)."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from test_accounts import auth, make
from test_cloud import sign_up
from test_hub import connect, hello
from test_hub import sign_up as ws_sign_up

from nanomuse_cloud import sync as sync_mod
from nanomuse_cloud.api import create_app
from nanomuse_cloud.config import Settings
from nanomuse_cloud.db import Database
from nanomuse_cloud.senders import LogSender
from nanomuse_cloud.service import Cloud

URL = "/v1/sync/feed"


def entry(fid: str, text: str = "Found something", created_at: int = 1738000000, **more) -> dict:
    return {"id": fid, "kind": "run", "title": "Discoveries", "text": text, "created_at": created_at, **more}


async def push(client, key, *entries, device="pc-1"):
    return await client.post(URL, headers=auth(key), json={"device": device, "entries": list(entries)})


async def pull(client, key, since=0, **params) -> dict:
    r = await client.get(URL, headers=auth(key), params={"since": since, **params})
    assert r.status_code == 200
    return r.json()


async def signed_in(client, sender, identifier="13800138000") -> str:
    return (await sign_up(client, sender, identifier, "pixel"))["api_key"]


async def test_round_trip_is_idempotent_and_takes_a_new_version():
    app, client, sender, up, cloud, settings = make()
    key = await signed_in(client, sender)
    out = (await push(client, key, entry("pc-1:e_1", quiet=True))).json()
    assert out == {"cursor": 1, "accepted": 1, "rejected": []}
    assert (await push(client, key, entry("pc-1:e_1", quiet=True))).json()["accepted"] == 0
    page = await pull(client, key)
    assert page["cursor"] == 1 and page["more"] is False
    [row] = page["entries"]
    assert row["text"] == "Found something" and row["quiet"] is True and row["device"] == "pc-1"
    assert (await push(client, key, entry("pc-1:e_1", "Better"))).json()["accepted"] == 1
    assert [e["text"] for e in (await pull(client, key, since=1))["entries"]] == ["Better"]
    # a client that knows only conversations never sees a Feed entry
    changes = (await client.get("/v1/sync/changes", headers=auth(key))).json()
    assert changes["messages"] == [] and changes["conversations"] == []


async def test_only_the_writer_changes_an_entry_but_any_device_deletes_it():
    app, client, sender, up, cloud, settings = make()
    key = await signed_in(client, sender)
    await push(client, key, entry("pc-1:e_1"))
    out = (await push(client, key, entry("pc-1:e_1", "Forged"), device="phone")).json()
    assert out["accepted"] == 0 and out["rejected"] == [{"id": "pc-1:e_1", "reason": "not_owner"}]
    assert (await push(client, key, {"id": "pc-1:e_1", "deleted": True}, device="phone")).json()["accepted"] == 1
    [row] = (await pull(client, key))["entries"]
    assert row["deleted"] is True and row["text"] == "" and row["title"] == ""
    # deleted stays deleted, and deleting what nobody pushed leaves nothing behind
    assert (await push(client, key, entry("pc-1:e_1"))).json()["accepted"] == 0
    assert (await push(client, key, {"id": "pc-1:none", "deleted": True})).json()["accepted"] == 0
    assert len((await pull(client, key))["entries"]) == 1


async def test_any_device_likes_an_entry_without_changing_it():
    app, client, sender, up, cloud, settings = make()
    key = await signed_in(client, sender)
    await push(client, key, entry("pc-1:e_1"))
    like = {"id": "pc-1:e_1", "liked": True}
    assert (await push(client, key, like, device="phone")).json()["accepted"] == 1
    assert (await push(client, key, like, device="phone")).json()["accepted"] == 0
    # the writer's next version keeps the like; an unknown id leaves nothing behind
    assert (await push(client, key, entry("pc-1:e_1", "Better"))).json()["accepted"] == 1
    assert (await push(client, key, {"id": "pc-1:none", "liked": True})).json()["accepted"] == 0
    [row] = (await pull(client, key))["entries"]
    assert row["liked"] is True and row["text"] == "Better"
    await push(client, key, {**like, "liked": False}, device="tablet")
    assert (await pull(client, key))["entries"][0]["liked"] is False


async def test_refusals_paging_and_retention(monkeypatch: pytest.MonkeyPatch):
    app, client, sender, up, cloud, settings = make()
    key = await signed_in(client, sender)
    monkeypatch.setattr(sync_mod, "FEED_KEEP", 3)
    out = (await push(client, key, entry("x"), entry("pc-1:e_9", kind="approval"))).json()
    assert [r["reason"] for r in out["rejected"]] == ["bad_id", "bad_kind"]
    assert (await push(client, key, entry("pc-1:e_1"), device="")).status_code == 400
    assert (await push(client, key, *[entry(f"pc-1:e_{i}") for i in range(101)])).status_code == 413
    await push(client, key, *[entry(f"pc-1:e_{i}", created_at=1738000000 + i) for i in range(5)])
    page = await pull(client, key, limit=2)
    assert [e["id"] for e in page["entries"]] == ["pc-1:e_2", "pc-1:e_3"] and page["more"] is True
    rest = await pull(client, key, since=page["cursor"], limit=2)
    assert [e["id"] for e in rest["entries"]] == ["pc-1:e_4"] and rest["more"] is False
    # a text over the limit is cut and says so
    await push(client, key, entry("pc-1:long", "é" * 10000, created_at=1738001000))
    long = (await pull(client, key))["entries"][-1]
    assert long["truncated"] is True and len(long["text"].encode()) <= sync_mod.TEXT_BYTES_LIMIT


async def test_it_goes_with_the_switch_the_chat_and_the_account():
    app, client, sender, up, cloud, settings = make()
    key = await signed_in(client, sender)
    other = await signed_in(client, sender, "13800138001")
    cid = str(uuid.uuid4())
    await client.post(
        "/v1/sync/changes",
        headers=auth(key),
        json={"device": "pc-1", "conversations": [{"cid": cid, "kind": "side", "title": "A"}], "messages": []},
    )
    await push(client, key, entry("pc-1:e_1", cid=cid), entry("pc-1:e_2"))
    assert (await pull(client, other))["entries"] == []
    await client.delete(f"/v1/sync/conversations/{cid}", headers=auth(key))
    rows = {e["id"]: e for e in (await pull(client, key))["entries"]}
    assert rows["pc-1:e_1"]["deleted"] and rows["pc-1:e_1"]["text"] == "" and not rows["pc-1:e_2"]["deleted"]

    await client.put("/v1/sync/state", headers=auth(key), json={"enabled": False})
    assert (await client.get(URL, headers=auth(key))).json()["error"]["code"] == "sync_off"
    assert (await push(client, key, entry("pc-1:e_3"))).json()["error"]["code"] == "sync_off"
    await client.put("/v1/sync/state", headers=auth(key), json={"enabled": True})
    assert (await pull(client, key))["entries"] == []

    await push(client, key, entry("pc-1:e_4"))
    count = "SELECT COUNT(*) FROM sync_feed"
    assert cloud.db._conn.execute(count).fetchone()[0] == 1
    assert (await client.post("/v1/auth/delete", headers=auth(key))).status_code == 204
    assert cloud.db._conn.execute(count).fetchone()[0] == 0
    assert (await client.get(URL)).status_code == 401


def test_the_other_devices_hear_a_feed_frame():
    settings = Settings(
        database=":memory:",
        secret="test-secret",
        public_base="http://cloud.test",
        hub_frame_limit=4096,
        code_per_identifier_10m=100,
        code_per_ip_hour=1000,
    )
    sender = LogSender()
    app = create_app(settings, Cloud(settings, Database(":memory:"), sender))
    with TestClient(app) as tc:
        tc.sender = sender
        key = ws_sign_up(tc, "13900139098")
        with connect(tc, key) as ws:
            ws.send_json(hello("phone", "phone-1", "Phone"))
            assert ws.receive_json()["type"] == "welcome"
            assert ws.receive_json()["type"] == "devices"
            for device in ("phone-1", "pc-1"):  # its own push is not announced to a device
                body = {"device": device, "entries": [entry(f"{device}:e_1")]}
                assert tc.post(URL, headers=auth(key), json=body).status_code == 200
            assert ws.receive_json() == {"type": "feed", "cursor": 2, "from": "pc-1"}

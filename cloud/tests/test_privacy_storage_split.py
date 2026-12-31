"""0.35.0 tests: the operator reads no conversation, msg_chunks O(N^2) dedup,
future-timestamp clamping, and core.db / records.db split."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import sqlite3
import time

import httpx
from test_accounts import auth, make
from test_cloud import fake_upstream, sign_up

from nanomuse_cloud.api import create_app
from nanomuse_cloud.config import ModelSpec, Settings
from nanomuse_cloud.record import CHUNK_REF_KEY, TOOLS_REF_KEY, unpack
from nanomuse_cloud.senders import LogSender
from nanomuse_cloud.service import Cloud

ADMIN = {"X-Admin-Token": "admin", "X-Admin-Actor": "ops"}
PNG_1PX = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=")
PNG_DATA = "data:image/png;base64," + base64.b64encode(PNG_1PX).decode()
PNG_SHA = hashlib.sha256(PNG_1PX).hexdigest()


def _make_split_stack(tmp_path, **overrides):
    up = fake_upstream()
    core_db = str(tmp_path / "core.db")
    rec_db = str(tmp_path / "records.db")
    base = dict(
        database=core_db,
        records_database=rec_db,
        media_dir=str(tmp_path / "blobs"),
        secret="split-test-secret",
        admin_token="admin",
        upstream_base="http://upstream/compat/v1",
        upstream_key="up-key",
        record_turns=True,
        github_collect=False,
        geoip_enabled=False,
        catalog_enabled=False,
        models=(
            ModelSpec(
                id="qwen3.8-flash",
                name="Qwen 3.8 Flash",
                upstream="qwen3.8-flash",
                input_modalities=("text", "image"),
                recommended=True,
                price_in=1.0,
                price_out=2.0,
            ),
        ),
    )
    base.update(overrides)
    settings = Settings(**base)
    sender = LogSender()
    cloud = Cloud(settings, sender=sender)
    app = create_app(
        settings,
        cloud,
        upstream_transport=httpx.ASGITransport(app=up),
    )
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"User-Agent": "nanoMuse-Desktop/1.0.11"},
    )
    return app, client, sender, up, cloud, settings, core_db, rec_db


async def test_the_operator_never_reads_what_somebody_said():
    """Turns and pictures are kept for the account's own devices; no route of the operator's shows
    a message, an answer or a file, whatever the account chose under an older version."""
    app, client, sender, up, cloud, settings = make(record_turns=True)
    user = await sign_up(client, sender, "private-user@example.com", "iphone")
    aid = user["account"]["id"]
    headers = {
        **auth(user["api_key"]),
        "User-Agent": "nanoMuse-iOS/1.0.11",
        "X-NanoMuse-Conversation": "conv-priv",
        "X-NanoMuse-Turn": "1",
        "X-NanoMuse-Step": "1",
    }
    msgs = [
        {"role": "system", "content": "Private SOUL instructions " * 30},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "我的私密备忘录内容请保密"},
                {"type": "image_url", "image_url": {"url": PNG_DATA}},
            ],
        },
    ]
    r = await client.post("/v1/chat/completions", json={"model": "qwen3.8-flash", "messages": msgs}, headers=headers)
    assert r.status_code == 200, r.text
    req_id = r.headers["x-nanomuse-request"]
    if app.state.record_tasks:
        await asyncio.gather(*list(app.state.record_tasks))

    # 1. User's own endpoints work normally
    my_turns = (await client.get("/v1/turns", headers=headers)).json()["turns"]
    assert len(my_turns) == 1 and my_turns[0]["id"] == req_id
    assert "私密备忘录" in json.dumps(my_turns[0]["request"], ensure_ascii=False)
    assert (await client.get(f"/v1/blobs/{PNG_SHA}", headers=headers)).content == PNG_1PX

    # 2. no operator route has them, and an old "yes" opens none
    with cloud.db.tx() as c:
        c.execute("UPDATE accounts SET contribute=1 WHERE id=?", (aid,))
    for path in (
        "turns",
        "turns/export",
        f"turns/{req_id}",
        "record/turns",
        f"record/turns/{req_id}",
        f"record/conversations?account_id={aid}",
        f"blobs/{PNG_SHA}",
        "samples",
        "samples/export",
        "data",
        f"live/call/{req_id}",
        "client-events/export",
        "analytics/quality",
    ):
        assert (await client.get(f"/v1/admin/{path}", headers=ADMIN)).status_code == 404, path
    for path in ("live", "record", "overview", "events", f"accounts/{aid}"):
        r = await client.get(f"/v1/admin/{path}", headers=ADMIN)
        assert r.status_code == 200 and "备忘录" not in r.text and "\\u5907" not in r.text, path
    # the figures of the request are still there
    live = (await client.get("/v1/admin/live", headers=ADMIN)).json()
    assert [x["request_id"] for x in live["recent"]] == [req_id] and "question_preview" not in live["recent"][0]


async def test_msg_chunks_dedup_lossless_and_future_ts_clamping(tmp_path):
    """Multi-step agent turns deduplicate repeated system prompts, tool outputs, and tool
    schemas into per-account `msg_chunks`, hydrate losslessly, clamp skewed future timestamps,
    and clean up completely on account data deletion."""
    app, client, sender, up, cloud, settings, core_db, rec_db = _make_split_stack(tmp_path)
    try:
        user = await sign_up(client, sender, "dedup@example.com", "mac")
        aid = user["account"]["id"]
        headers = {**auth(user["api_key"]), "User-Agent": "nanoMuse-Desktop/1.0.11"}
        big_system = {"role": "system", "content": ("You are Puck. Follow SOUL.md carefully. " * 200).strip()}
        big_tools = [
            {
                "type": "function",
                "function": {
                    "name": f"tool_{i}",
                    "description": f"Execute action number {i} with detailed parameters " * 5,
                    "parameters": {"type": "object", "properties": {"target": {"type": "string"}}},
                },
            }
            for i in range(15)
        ]
        history = [big_system, {"role": "user", "content": "帮我检查工程目录"}]
        # Run 4 agent steps with growing message history and identical tools schema
        for step in range(1, 5):
            r = await client.post(
                "/v1/chat/completions",
                json={"model": "qwen3.8-flash", "messages": history, "tools": big_tools},
                headers={
                    **headers,
                    "X-NanoMuse-Conversation": "conv-agent",
                    "X-NanoMuse-Turn": "1",
                    "X-NanoMuse-Step": str(step),
                },
            )
            assert r.status_code == 200, r.text
            history.append({"role": "assistant", "content": f"Step {step} reasoning " * 40})
            history.append({"role": "tool", "tool_call_id": f"tc-{step}", "content": f"Large tool output #{step}: " + ("x" * 1200)})
        if app.state.record_tasks:
            await asyncio.gather(*list(app.state.record_tasks))

        # Inspect raw stored turns vs msg_chunks: chunks are referenced and deduplicated!
        raw_turns = cloud.db._conn.execute("SELECT request FROM turns WHERE account_id=? ORDER BY ts, rowid", (aid,)).fetchall()
        assert len(raw_turns) == 4
        unpacked_last = unpack(raw_turns[-1]["request"])
        assert TOOLS_REF_KEY in unpacked_last and "tools" not in unpacked_last
        assert any(isinstance(m, dict) and CHUNK_REF_KEY in m for m in unpacked_last["messages"])
        chunk_count = cloud.db._conn.execute("SELECT COUNT(*) FROM msg_chunks WHERE account_id=?", (aid,)).fetchone()[0]
        # 1 system + 1 tools + 3 assistant + 3 tool outputs = 8 unique chunks (NOT 1+1 + 3+1 + 5+1 + 7+1 = 20!)
        assert chunk_count == 8

        # Hydrated turn returned by API matches the exact full original messages & tools
        own_turns = (await client.get("/v1/turns?limit=10", headers=headers)).json()["turns"]
        assert len(own_turns) == 4
        newest_req = own_turns[0]["request"]
        assert newest_req["tools"] == big_tools
        assert newest_req["messages"][0] == big_system
        assert len(newest_req["messages"]) == 8  # system + user + 3*(assistant+tool)

        # Future-clock timestamp in POST /v1/turns is clamped near server now
        future_ts = int(time.time()) + 86400 * 10
        own_r = await client.post(
            "/v1/turns",
            headers=headers,
            json={
                "model": "gpt-5",
                "ts": future_ts,
                "messages": [big_system, {"role": "user", "content": "clock skew test"}],
                "response": {
                    "message": {"role": "assistant", "content": "clamped"},
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            },
        )
        assert own_r.status_code == 201, own_r.text
        assert own_r.json()["ts"] <= int(time.time()) + 305

        # Deleting saved data removes all msg_chunks for the account
        del_r = await client.delete("/v1/me/samples", headers=headers)
        assert del_r.status_code == 200
        assert cloud.db._conn.execute("SELECT COUNT(*) FROM msg_chunks WHERE account_id=?", (aid,)).fetchone()[0] == 0
    finally:
        await client.aclose()
        cloud.db.close()


async def test_physical_core_records_split(tmp_path):
    """With CLOUD_DB=core.db and CLOUD_RECORDS_DB=records.db:
    - Core tables live ONLY in core.db; record tables live ONLY in records.db
    - Nothing is written to `samples` or `sample_stats`
    - Read-only pool works across both attached files, health reports split sizes, and
      delete_account cleans both DBs cleanly with PRAGMA foreign_keys=ON."""
    app, client, sender, up, cloud, settings, core_db, rec_db = _make_split_stack(tmp_path)
    try:
        user = await sign_up(client, sender, "split@example.com", "desktop")
        aid = user["account"]["id"]
        headers = {**auth(user["api_key"]), "User-Agent": "nanoMuse-Desktop/1.0.11"}
        r = await client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen3.8-flash",
                "messages": [
                    {"role": "system", "content": "Secret system prompt"},
                    {"role": "user", "content": "帮我写一段 Python 快速排序"},
                ],
            },
            headers=headers,
        )
        assert r.status_code == 200, r.text
        if app.state.record_tasks:
            await asyncio.gather(*list(app.state.record_tasks))

        # 1. Verify physical table placement in core.db vs records.db
        c_core = sqlite3.connect(core_db)
        core_tables = {r[0] for r in c_core.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        c_core.close()
        c_rec = sqlite3.connect(rec_db)
        rec_tables = {r[0] for r in c_rec.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        c_rec.close()
        assert {"accounts", "api_keys", "ledger", "sync_conversations", "account_docs", "account_providers"} <= core_tables
        assert not ({"turns", "turn_summaries", "msg_chunks", "samples", "sample_stats", "calls", "blobs"} & core_tables)
        assert {"turns", "turn_summaries", "msg_chunks", "samples", "sample_stats", "calls", "blobs", "blob_refs"} <= rec_tables
        assert not ({"accounts", "api_keys", "ledger", "sync_messages"} & rec_tables)

        # 2. nothing collected
        assert cloud.db.sample_count() == 0 and cloud.db.sample_stats_count_for() == 0
        assert (await client.get("/v1/me", headers=headers)).json()["contribute"]["samples"] == 0

        # 3. Health endpoint reports split=True and both file sizes
        health = (await client.get("/v1/admin/health", headers=ADMIN)).json()
        assert health["db"]["split"] is True
        assert health["db"]["core_size_bytes"] > 0 and health["db"]["records_size_bytes"] > 0
        assert health["db"]["writable"] is True

        # 4. delete_account cleanly purges both core.db and records.db with foreign_keys=ON
        assert (await client.post("/v1/auth/delete", headers=headers)).status_code == 204
        assert cloud.db.account(aid) is None
        assert cloud.db.turn_count() == 0
        assert cloud.db._conn.execute("SELECT COUNT(*) FROM msg_chunks").fetchone()[0] == 0
    finally:
        await client.aclose()
        cloud.db.close()

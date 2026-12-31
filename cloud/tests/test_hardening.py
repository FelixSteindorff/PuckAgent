"""Regression tests for Cloud backend hardening fixes."""

from __future__ import annotations

import hashlib
import time

from test_record import PNG_1PX, relay

from nanomuse_cloud.record import MediaStore

ADMIN = {"X-Admin-Token": "admin"}


def test_trim_blobs_preserves_synced_chat_media(tmp_path) -> None:
    _app, _client, _sender, _up, cloud = relay(tmp_path)
    db = cloud.db
    t = int(time.time())
    sync_sha = hashlib.sha256(b"sync-image").hexdigest()
    turn_sha = hashlib.sha256(b"turn-image").hexdigest()
    with db.tx() as c:
        c.execute(
            "INSERT INTO blobs(sha256, mime, bytes, created_at, last_used_at) VALUES (?,?,?,?,?)",
            (sync_sha, "image/png", 5000, t - 200, t - 200),
        )
        c.execute(
            "INSERT INTO blob_refs(account_id, sha256, owner) VALUES (?,?,?)",
            ("acc1", sync_sha, "sync:conv1"),
        )
        c.execute(
            "INSERT INTO blobs(sha256, mime, bytes, created_at, last_used_at) VALUES (?,?,?,?,?)",
            (turn_sha, "image/png", 5000, t - 100, t - 100),
        )
        c.execute(
            "INSERT INTO blob_refs(account_id, sha256, owner) VALUES (?,?,?)",
            ("acc1", turn_sha, "turn"),
        )
    gone = db.trim_blobs(max_bytes=5000)
    assert gone == [turn_sha]
    assert db.blob_exists(sync_sha) is True
    assert db.blob_exists(turn_sha) is False


def test_media_store_retry_deletes_skips_reuploaded_live_blob(tmp_path) -> None:
    store = MediaStore(tmp_path / "blobs")
    sha, created = store.put(PNG_1PX)
    assert created is True
    # Simulate an earlier failed unlink recorded in .unlink-retry
    store._remember(sha)
    # Re-uploading the same hash must drop it from .unlink-retry
    sha2, _ = store.put(PNG_1PX)
    assert sha2 == sha
    assert store.retry_deletes() == 0
    assert store.has(sha) is True

    # Even if queued directly, still_referenced protects the file on disk
    store._remember(sha)
    assert store.retry_deletes(still_referenced=lambda h: h == sha) == 0
    assert store.has(sha) is True


async def test_admin_record_cache_shared_across_cloud_reads(tmp_path) -> None:
    from nanomuse_cloud.config import Settings
    from nanomuse_cloud.senders import LogSender
    from nanomuse_cloud.service import Cloud

    db_path = tmp_path / "cloud.db"
    s = Settings(
        database=str(db_path),
        secret="test-secret",
        admin_token="admin",
        upstream_base="http://upstream/compat/v1",
        upstream_key="sk-upstream",
        media_dir=str(tmp_path / "blobs"),
    )
    cloud = Cloud(s, sender=LogSender())
    try:
        r1 = cloud.reads.admin_record(30)
        assert 30 in cloud._admin_record_cache
        r2 = cloud.reads.admin_record(30)
        assert r2 is r1
        cloud._invalidate_admin_record_cache()
        assert 30 not in cloud._admin_record_cache
    finally:
        cloud.db.close()


async def test_session_admin_cannot_spoof_control_actor(tmp_path) -> None:
    _app, client, _sender, _up, _cloud = relay(tmp_path)
    boot = await client.post(
        "/v1/admin/auth/bootstrap",
        headers=ADMIN,
        json={"username": "alice", "password": "StrongPassword!123"},
    )
    assert boot.status_code == 200
    tok = boot.json()["token"]
    r = await client.post(
        "/v1/admin/controls/sync",
        headers={"Authorization": f"Bearer {tok}"},
        json={"enabled": False, "actor": "spoofed_user", "note": "maint"},
    )
    assert r.status_code == 200
    audit = (await client.get("/v1/admin/controls/audit", headers={"Authorization": f"Bearer {tok}"})).json()["audit"]
    assert audit and audit[0]["actor"] == "admin:alice"

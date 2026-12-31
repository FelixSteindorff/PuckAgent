"""Puck collects no conversations for training. The apps of before still ask about their "Help
improve" switch and get a valid answer: off, nothing collected. What an older version kept stays
until the person deletes it, and is theirs to see and delete."""

from __future__ import annotations

import time

from test_cloud import sign_up
from test_record import ADMIN, relay, settled

CHAT = {"model": "qwen3.8-27b", "messages": [{"role": "user", "content": "hi"}]}


def _given_before(cloud, account_id: str, n: int = 2) -> None:
    """The rows an older version left behind for an account that had the switch on."""
    t = int(time.time()) - 86400
    with cloud.db.tx() as c:
        c.execute("UPDATE accounts SET contribute=1 WHERE id=?", (account_id,))
        for i in range(n):
            c.execute(
                "INSERT INTO samples(id, account_id, ts, model, request, response) VALUES (?,?,?,?,?,?)",
                (f"{account_id}-{i}", account_id, t + i, "qwen", '[{"role": "user", "content": "given long ago"}]', "kept"),
            )
            c.execute(
                "INSERT INTO sample_stats(sample_id, account_id, ts, model, platform) VALUES (?,?,?,?,?)",
                (f"{account_id}-{i}", account_id, t + i, "qwen", "ios"),
            )


async def test_an_old_app_hears_off_and_nothing_is_kept_beside_the_record(tmp_path):
    app, client, sender, up, cloud = relay(tmp_path)
    data = await sign_up(client, sender, identifier="old-app@example.com")
    headers = {"Authorization": f"Bearer {data['api_key']}", "User-Agent": "nanoMuse-iOS/1.1.0"}
    assert data["contribute"]["on"] is False
    r = await client.post("/v1/me/contribute", headers=headers, json={"on": True})
    got = r.json()
    assert r.status_code == 200 and got["on"] is False and got["samples"] == 0 and got["default_on"] is False
    assert got["keeps"] == {"kept": [], "not_kept": []} and got["bonus_granted"] is False and got["privacy_url"]
    assert (await client.get("/v1/config")).json()["improve_default"] is False
    # a turn of the relay's model and one of a key of the person's own
    assert (await client.post("/v1/chat/completions", headers=headers, json=CHAT)).status_code == 200
    own = {**CHAT, "id": "o-1", "response": {"message": {"role": "assistant", "content": "hello"}}}
    assert (await client.post("/v1/turns", headers=headers, json=own)).status_code == 201
    await settled(app)
    assert cloud.db.sample_count() == 0 and cloud.db.sample_stats_count_for() == 0
    me = (await client.get("/v1/me", headers=headers)).json()["contribute"]
    assert me["on"] is False and me["samples"] == 0
    # the record (RECORD_TURNS) is another matter: the account's own copy, as before
    assert me["record"]["on"] is True and me["record"]["turns"] == 2 and me["record"]["own"] == 1
    assert len((await client.get("/v1/turns", headers=headers)).json()["turns"]) == 2


async def test_what_was_given_before_stays_until_its_owner_deletes_it(tmp_path):
    app, client, sender, up, cloud = relay(tmp_path)
    data = await sign_up(client, sender, identifier="gave@example.com")
    other = await sign_up(client, sender, identifier="other@example.com", device="mac")
    headers = {"Authorization": f"Bearer {data['api_key']}"}
    _given_before(cloud, data["account"]["id"], 2)
    _given_before(cloud, other["account"]["id"], 1)
    # an app old or new, the switch asked for on or off: nothing is lost, nothing is added
    for on in (True, False):
        r = await client.post("/v1/me/contribute", headers=headers, json={"on": on})
        assert r.json()["on"] is False and r.json()["samples"] == 2
    assert (await client.post("/v1/chat/completions", headers=headers, json=CHAT)).status_code == 200
    await settled(app)
    assert cloud.db.sample_count() == 3
    # one tap, and only its owner's rows go; the deletions ledger still names the pseudonym, so a
    # set exported in the old days can drop them
    r = await client.delete("/v1/me/samples", headers=headers)
    assert r.status_code == 200 and r.json()["deleted"] == 2 and r.json()["turns"] == 1
    assert (await client.get("/v1/me", headers=headers)).json()["contribute"]["samples"] == 0
    assert cloud.db.sample_count(other["account"]["id"]) == 1
    ledger = (await client.get("/v1/admin/deletions", headers=ADMIN)).json()["deletions"]
    assert [(d["subject"], d["scope"]) for d in ledger] == [(cloud.subject_of(data["account"]["id"]), "samples")]
    # and an account deleted whole takes them too
    r = await client.post("/v1/auth/delete", headers={"Authorization": f"Bearer {other['api_key']}"})
    assert r.status_code == 204 and cloud.db.sample_count() == 0 and cloud.db.sample_stats_count_for() == 0

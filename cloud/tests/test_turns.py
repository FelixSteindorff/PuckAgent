"""0.31: one question, many model calls — the record and the training view count turns
beside calls (provenance.turn_start, turn_key), and the rows kept before the relay told the
two apart get their keys from the backfill."""

from __future__ import annotations

import json

from test_cloud import sign_up
from test_record import ADMIN, PNG_1PX, PNG_SHA, PNG_URL, relay, settled

from nanomuse_cloud import provenance
from nanomuse_cloud.db import KEY_ROWS_PER_TX, Database
from nanomuse_cloud.record import BLOB_PREFIX, pack

# -- the vocabulary, without a relay ---------------------------------------------------------


def test_the_last_message_says_whether_a_call_opened_a_turn():
    person = [{"role": "system", "content": "SOUL"}, {"role": "user", "content": "open settings"}]
    after_tool = person + [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "tap", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "tapped"},
    ]
    prefill = person + [{"role": "assistant", "content": "Sure,"}]
    assert provenance.turn_start(person) is True
    assert provenance.turn_start(after_tool) is False
    assert provenance.turn_start(prefill) is False
    # the app's step settles it when said: 1 opens, anything after continues
    assert provenance.turn_start(after_tool, step=1) is True
    assert provenance.turn_start(person, step=3) is False
    # a system prompt alone, or no messages at all, is a turn of its own
    assert provenance.turn_start([{"role": "system", "content": "x"}]) is True
    assert provenance.turn_start(None) is True
    assert [provenance.call_bucket(n) for n in (1, 2, 3, 4, 7, 8, 15, 16, 40)] == [
        "1",
        "2-3",
        "2-3",
        "4-7",
        "4-7",
        "8-15",
        "8-15",
        "16+",
        "16+",
    ]


# -- through the relay -----------------------------------------------------------------------


def _own(i: str, conversation: str, turn: int, step: int, messages: list, reply: dict, **more) -> dict:
    return {
        "id": i,
        "ts": 1792800000 + turn * 100 + step,
        "model": "gpt-5.6",
        "provider": "openai",
        "conversation": conversation,
        "run": "person",
        "turn": turn,
        "step": step,
        "messages": messages,
        "response": {"message": reply, "usage": {"prompt_tokens": 10 * step, "completion_tokens": 5}},
        **more,
    }


async def test_the_record_is_read_one_question_at_a_time(tmp_path):
    app, client, sender, up, cloud = relay(tmp_path)
    data = await sign_up(client, sender, identifier="turns-a@example.com")
    headers = {"Authorization": f"Bearer {data['api_key']}", "User-Agent": "nanoMuse-Desktop/1.0.7", "X-NanoMuse-Device": "mac-1"}
    r = await client.put(f"/v1/blobs/{PNG_SHA}", headers={**headers, "Content-Type": "image/png"}, content=PNG_1PX)
    assert r.status_code == 200
    # one question, three calls: look (a screenshot comes back), tap, answer
    ask = [{"role": "system", "content": "SOUL"}, {"role": "user", "content": "open the inbox"}]
    look = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "computer_look", "arguments": "{}"}}],
    }
    seen = ask + [
        look,
        {"role": "tool", "tool_call_id": "t1", "content": "screen"},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": BLOB_PREFIX + PNG_SHA}}]},
    ]
    tap = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": "t2", "type": "function", "function": {"name": "computer_tap", "arguments": '{"x":3,"y":4}'}}],
    }
    tapped = seen + [tap, {"role": "tool", "tool_call_id": "t2", "content": "ok"}]
    done = {"role": "assistant", "content": "The inbox is open."}
    for body in (
        _own("q1-1", "conv-1", 1, 1, ask, look, trajectory="traj-1", trajectory_step=1),
        _own("q1-2", "conv-1", 1, 2, seen, tap, trajectory="traj-1", trajectory_step=2),
        _own("q1-3", "conv-1", 1, 3, tapped, done, trajectory="traj-1", trajectory_step=3),
    ):
        assert (await client.post("/v1/turns", headers=headers, json=body)).status_code == 201
    # a second question in the same chat, answered in one call, and one in another chat that
    # said nothing of turns and steps (its last message settles it)
    second = tapped + [done, {"role": "user", "content": "thanks, now archive it"}]
    assert (
        await client.post(
            "/v1/turns", headers=headers, json=_own("q2-1", "conv-1", 2, 1, second, {"role": "assistant", "content": "Archived."})
        )
    ).status_code == 201
    quiet = {**_own("q3-1", "conv-2", 3, 1, [{"role": "user", "content": "hello"}], {"role": "assistant", "content": "hi"})}
    quiet.pop("turn"), quiet.pop("step")
    assert (await client.post("/v1/turns", headers=headers, json=quiet)).status_code == 201
    await settled(app)

    # the rows: the opener keys itself, the calls after it take its key
    rows = cloud.db._conn.execute("SELECT id, turn_start, turn_key FROM turns ORDER BY ts").fetchall()
    assert [(r["id"][-4:], r["turn_start"], r["turn_key"][-4:]) for r in rows] == [
        ("q1-1", 1, "q1-1"),
        ("q1-2", 0, "q1-1"),
        ("q1-3", 0, "q1-1"),
        ("q2-1", 1, "q2-1"),
        ("q3-1", 1, "q3-1"),
    ]
    # the figures count both ways
    view = (await client.get("/v1/admin/record?days=3650", headers=ADMIN)).json()
    assert view["totals"]["n"] == 5 and view["totals"]["questions"] == 3 and view["period"]["questions"] == 3
    q = view["questions"]
    # with_media counts the questions whose calls carried a picture, the history included: the
    # second question's call repeated the first's screenshot
    assert q["n"] == 3 and q["pending"] == 0 and q["with_media"] == 2 and q["with_hands"] == 1
    assert q["calls_per_question"] == {"1": 2, "2-3": 1, "4-7": 0, "8-15": 0, "16+": 0} and abs(q["calls_mean"] - 5 / 3) < 1e-9


async def test_the_rows_kept_before_get_their_keys_from_the_backfill(tmp_path):
    app, client, sender, up, cloud = relay(tmp_path)
    data = await sign_up(client, sender, identifier="turns-b@example.com")
    headers = {"Authorization": f"Bearer {data['api_key']}", "User-Agent": "nanoMuse-Android/1.0.8", "X-NanoMuse-Conversation": "c-1"}
    ask = [{"role": "user", "content": "find the file"}]
    read = {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"id": "r1", "type": "function", "function": {"name": "read", "arguments": "{}"}}],
    }
    after = ask + [read, {"role": "tool", "tool_call_id": "r1", "content": "found"}]
    for messages in (ask, after, [{"role": "user", "content": "and the next one"}]):
        assert (
            await client.post("/v1/chat/completions", headers=headers, json={"model": "qwen3.8-27b", "messages": messages})
        ).status_code == 200
    # one pictured turn, so the keyed figures see it
    pictured = [{"role": "user", "content": [{"type": "text", "text": "this"}, {"type": "image_url", "image_url": {"url": PNG_URL}}]}]
    assert (
        await client.post(
            "/v1/chat/completions",
            headers={**headers, "X-NanoMuse-Conversation": "c-2"},
            json={"model": "qwen3.8-27b", "messages": pictured},
        )
    ).status_code == 200
    await settled(app)
    # the relay before 0.31 left these columns unset: undo what the writes just did
    with cloud.db.tx() as c:
        c.execute("UPDATE turns SET turn_start=-1, turn_key=''")
        # and the shape rows an older version kept beside them for training, while it did
        kept = c.execute("SELECT id, account_id, ts, model, conversation FROM turns ORDER BY ts, rowid").fetchall()
        for row, messages in zip(kept, (ask, after, [{"role": "user", "content": "and the next one"}], [{"role": "user"}]), strict=True):
            c.execute(
                "INSERT INTO samples(id, account_id, ts, model, request, response, meta) VALUES (?,?,?,?,?,?,?)",
                (*row[:4], json.dumps(messages), "", json.dumps({"conversation": row["conversation"]})),
            )
        c.execute(
            "INSERT INTO sample_stats(sample_id, account_id, ts, model, platform, turn_id, source, turn_start) "
            "SELECT id, account_id, ts, model, platform, id, source, -1 FROM turns ORDER BY ts, rowid"
        )
    view = (await client.get("/v1/admin/record?days=3", headers=ADMIN)).json()
    assert view["questions"] == {
        "n": 0,
        "pending": 4,
        "with_media": 0,
        "with_hands": 0,
        "calls_per_question": {"1": 0, "2-3": 0, "4-7": 0, "8-15": 0, "16+": 0},
        "calls_mean": 0.0,
    }
    analytics = app.state.analytics
    analytics.keys_done = False
    read_rows = 0
    for _ in range(10):
        n = analytics.turn_keys_step(batch=2)
        read_rows += n
        if analytics.keys_done:
            break
    assert analytics.keys_done and read_rows == 8  # four rows of each table, two a page
    assert cloud.db.settings_get("turns.keys_cursor")[0] == [-1, -1] and cloud.db.settings_get("sample_stats.keys_cursor")[0] == [-1, -1]
    rows = cloud.db._conn.execute("SELECT turn_start, turn_key, conversation FROM turns ORDER BY ts, rowid").fetchall()
    keys = [r["turn_key"] for r in rows]
    assert [r["turn_start"] for r in rows] == [1, 0, 1, 1] and keys[1] == keys[0] and len({keys[0], keys[2], keys[3]}) == 3
    shapes = cloud.db._conn.execute("SELECT turn_start, turn_key, conversation FROM sample_stats ORDER BY ts, rowid").fetchall()
    assert [(r["turn_start"], r["conversation"]) for r in shapes] == [(1, "c-1"), (0, "c-1"), (1, "c-1"), (1, "c-2")]
    assert [r["turn_key"] for r in shapes] == keys  # the training view's keys are the record's ids
    view = (await client.get("/v1/admin/record?days=3", headers=ADMIN)).json()
    assert view["questions"]["n"] == 3 and view["questions"]["pending"] == 0 and view["questions"]["with_media"] == 1
    assert view["questions"]["calls_per_question"]["1"] == 2 and view["questions"]["calls_per_question"]["2-3"] == 1
    # once through, the step is a no-op
    assert analytics.turn_keys_step() == 0


# -- the figures never read the bodies; the backfill holds the lock for a moment --------------


def _turn(db: Database, i: int, start: bool, keyed: bool = True) -> None:
    """One kept call of a conversation: the person's message opens a turn, a tool's result
    continues one. ``keyed`` as 0.31 writes it; else as a relay before left it (no key)."""
    last = {"role": "user", "content": f"question {i}"} if start else {"role": "tool", "tool_call_id": f"r{i}", "content": "found"}
    row = {
        "id": f"t-{i:04d}",
        "account_id": "acc-1",
        "ts": 1_700_000_000 + i,
        "conversation": "c-1",
        "request": pack({"messages": [{"role": "system", "content": "SOUL"}, last]}),
        "response": pack({"message": {"role": "assistant", "content": "ok"}}),
        "prompt_tokens": 10,
        "completion_tokens": 5,
    }
    if keyed:
        row["turn_start"] = start
    db.add_turn(row, [])


def test_the_record_figures_read_their_index_and_never_the_rows(tmp_path):
    """A turn's row carries its request, and the columns the figures sum come after it in
    the row: a sum that reads them walks every body. The figures and the question-by-
    question view read `turns_figures` instead — whatever the planner's statistics say,
    since the query names the index."""
    db = Database(str(tmp_path / "relay.db"))
    for i in range(6):
        _turn(db, i, start=i % 3 == 0)
    seen: list[str] = []
    db._conn.set_trace_callback(seen.append)
    since = 1_700_000_000
    db.turns_by_day(since, 0)
    db.record_totals(0)
    db.record_totals(since, "acc-1")
    db.turn_figures(since)
    db.turn_figures(since, "acc-1")
    db.calls_per_turn(since)
    db.calls_per_turn(since, "acc-1")
    db._conn.set_trace_callback(None)
    plans = {sql: " | ".join(r[3] for r in db._conn.execute("EXPLAIN QUERY PLAN " + sql).fetchall()) for sql in seen if "FROM turns" in sql}
    assert len(plans) == 7
    for sql, plan in plans.items():
        assert "USING COVERING INDEX turns_figures" in plan and "SEARCH turns USING INDEX" not in plan, (sql, plan)
    # and the figures are right
    assert db.turn_figures(since)["turns"] == 2 and db.calls_per_turn(since) == [(3, 2)]


def test_a_page_of_keys_is_written_a_few_rows_at_a_time(tmp_path):
    """The backfill's page goes in transactions of KEY_ROWS_PER_TX (an update rewrites the
    row, body and all), and a row that continues a turn finds its opener's key across
    the transactions before it."""
    db = Database(str(tmp_path / "relay.db"))
    n = 2 * KEY_ROWS_PER_TX + 7
    for i in range(n):
        _turn(db, i, start=i == 0, keyed=False)
    commits: list[str] = []
    db._conn.set_trace_callback(lambda sql: commits.append(sql) if sql.upper().startswith("COMMIT") else None)
    rows = db.turns_unkeyed_page(0, 0, 1000)
    assert len(rows) == n
    written = db.set_turn_keys(
        "turns",
        [
            {
                "rowid": r["rowid"],
                "id": r["id"],
                "account_id": r["account_id"],
                "ts": r["ts"],
                "conversation": r["conversation"],
                "turn_no": 0,
                "start": i == 0,
            }
            for i, r in enumerate(rows)
        ],
    )
    db._conn.set_trace_callback(None)
    assert written == n and len(commits) == 3  # 25 + 25 + 7
    keyed = db._conn.execute("SELECT turn_start, turn_key FROM turns ORDER BY ts").fetchall()
    assert [r["turn_start"] for r in keyed] == [1] + [0] * (n - 1) and {r["turn_key"] for r in keyed} == {"t-0000"}

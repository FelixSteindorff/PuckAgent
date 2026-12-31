"""The Feed on every device: two runtimes of one account against a relay in memory."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse.cloud import CloudError
from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import MAIN_THREAD, now_iso
from nanomuse.server.service import MuseService


class FakeRelay:
    """/v1/sync/feed as the runtime sees it, shared by the devices of one account."""

    def __init__(self) -> None:
        self.cloud = SimpleNamespace(api_key="")
        self.rows: dict[str, dict[str, Any]] = {}
        self.seq = 0
        self.pushes: list[list[dict[str, Any]]] = []
        self.fail: CloudError | None = None
        self.before_reply: Any = None

    async def feed(self, since: int = 0, limit: int = 500) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        rows = sorted((r for r in self.rows.values() if r["seq"] > since), key=lambda r: r["seq"])
        if self.before_reply:
            self.before_reply()
        return {"cursor": self.seq, "more": False, "entries": [dict(r) for r in rows]}

    async def push_feed(self, device: str, entries: list[dict[str, Any]]) -> dict[str, Any]:
        self.pushes.append(entries)
        for e in entries:
            old = self.rows.get(e["id"])
            if (old and old["deleted"]) or (e.get("deleted") and not old):
                continue
            if "kind" not in e and not e.get("deleted"):  # a like, from any device
                if old and old["liked"] != e["liked"]:
                    self.seq += 1
                    old.update(liked=e["liked"], seq=self.seq)
                continue
            self.seq += 1
            base = old if e.get("deleted") and old else {"device": device, "device_name": device}
            base = {"liked": bool(old and old["liked"]), **base}
            self.rows[e["id"]] = {**base, **e, "seq": self.seq, "deleted": bool(e.get("deleted"))}
        return {"cursor": self.seq, "accepted": len(entries), "rejected": []}


def device(settings: Settings, tmp: Path, name: str, relay: Any, feed: bool = True) -> MuseService:
    s = settings.model_copy(deep=True)
    s.data_dir = tmp / name
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.hub.enabled = False
    s.hub.device_id = name
    s.sync.feed = feed
    svc = MuseService(s, llm=MockLLM([]))
    svc.app.vault.set("NANOMUSE_CLOUD_KEY", "test-key")
    svc.sync.client = relay
    svc.sync.state["account_id"] = svc.sync.feed.state["account_id"] = "acct-a"
    return svc


def background(svc: MuseService, text: str, quiet: bool = False, thread: str = MAIN_THREAD) -> None:
    line = svc.threads[thread].timeline
    line.add({"type": "notice", "text": "Discoveries", "source": "goal"})
    event = {"type": "assistant", "text": text, "source": "background", "final": True}
    line.add({**event, "quiet": True} if quiet else event)


def post(svc: MuseService, pid: str, title: str, **more: Any) -> None:
    data = svc.feed_posts()
    row = {"id": pid, "ts": now_iso(), "title": title, "body": "Body", "area": "other"}
    data["posts"].insert(0, {**row, **more})
    svc._save_feed(data)


@pytest.fixture
def pair(settings: Settings, tmp_path: Path) -> tuple[MuseService, MuseService, FakeRelay]:
    relay = FakeRelay()
    return (
        device(settings, tmp_path, "pc-1", relay),
        device(settings, tmp_path, "nas-2", relay),
        relay,
    )


async def test_results_and_posts_show_on_the_other_device(pair) -> None:
    one, two, relay = pair
    background(one, "A quiet find", quiet=True)
    post(one, "post_1", "Morning")
    post(one, "post_2", "Prepared", source_revisions=["r1"])
    one.threads[MAIN_THREAD].timeline.add({"type": "approval", "status": "pending", "summary": "?"})
    await one.sync.feed.round()
    await two.sync.feed.round()

    [run] = two.feed()
    assert run["text"] == "A quiet find" and run["quiet"] is True
    assert run["device_name"] == "pc-1" and run["thread"] == ""
    assert [(p["title"], p["device_name"]) for p in two.feed_view()["posts"]] == [
        ("Morning", "pc-1")
    ]
    # nothing entered a chat, and nothing is sent twice or handed on
    assert two.threads[MAIN_THREAD].timeline.events == []
    pushes = len(relay.pushes)
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert len(relay.pushes) == pushes and len(one.feed()) == 2


async def test_a_deletion_on_either_device_reaches_both(pair) -> None:
    one, two, relay = pair
    for pid in ("post_1", "post_2"):
        post(one, pid, pid)
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert one.delete_feed_post("post_1")
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert [p["title"] for p in two.feed_view()["posts"]] == ["post_2"]
    assert await two.sync.feed.delete("pc-1:post_2")
    await one.sync.feed.round()
    assert one.feed_posts()["posts"] == [] and two.feed_view()["posts"] == []


async def test_off_by_default_and_silent(settings: Settings, tmp_path: Path) -> None:
    assert Settings().sync.feed is False
    relay = FakeRelay()
    svc = device(settings, tmp_path, "pc-1", relay, feed=False)
    background(svc, "Stays here")
    await svc.sync.feed.round()
    assert relay.pushes == [] and svc.sync.view()["feed"] is False
    svc.sync.feed.set_enabled(True)
    await svc.sync.feed.round()
    assert len(relay.rows) == 1
    # the person's choice outlives a restart
    assert device(settings, tmp_path, "pc-1", relay, feed=False).sync.feed.enabled is True


async def test_another_account_gets_nothing_of_the_one_before(pair) -> None:
    one, two, relay = pair
    background(one, "For account A")
    post(one, "post_a", "A")
    await one.sync.feed.round()
    post(one, "post_late", "Written, not sent yet")
    background(two, "From device two")
    await two.sync.feed.round()
    await one.sync.feed.round()
    assert len(one.feed()) == 2

    other = FakeRelay()
    one.sync.client = other  # type: ignore[assignment]
    one.sync.account_changed("acct-b")
    assert len(one.feed()) == 1  # what the other device of account A sent is gone from here
    one.delete_feed_post("post_a")
    background(one, "For account B")
    await one.sync.feed.round()
    assert [r["text"] for r in other.rows.values()] == ["For account B"]

    one.sync.client = relay  # type: ignore[assignment]
    one.sync.account_changed("acct-a")
    await one.sync.feed.round()
    assert relay.rows["pc-1:post_a"]["deleted"] is True
    assert "For account B" not in [r["text"] for r in relay.rows.values()]


async def test_a_reply_that_raced_an_account_change_is_dropped(pair) -> None:
    one, two, relay = pair
    background(two, "Account A")
    await two.sync.feed.round()
    relay.before_reply = lambda: one.sync.account_changed("acct-b")
    await one.sync.feed.round()
    assert one.feed() == [] and one.sync.feed.state["cursor"] == 0


async def test_an_older_relay_and_the_switch(pair) -> None:
    one, _, relay = pair
    background(one, "x")
    relay.fail = CloudError(404, "not_found", "Not Found")
    await one.sync.feed.round()
    assert not one.sync.feed.active and one.sync.active and one.sync.last_error == ""
    one.sync.feed.reconnected()
    relay.fail = CloudError(409, "sync_off", "off")
    await one.sync.feed.round()
    assert one.sync.enabled is False


async def test_a_running_pass_waits_until_it_is_done(pair) -> None:
    one, _, relay = pair
    background(one, "Half a thought")
    one.threads[MAIN_THREAD].busy = True
    await one.sync.feed.round()
    assert relay.pushes == []
    one.threads[MAIN_THREAD].busy = False
    await one.sync.feed.round()
    assert len(relay.rows) == 1


async def test_the_agent_posts_each_find_and_the_quiet_report_stays_out(pair) -> None:
    from nanomuse.server.webui import current_thread

    one, two, relay = pair
    tool = one.app.tools.get("feed_post")
    thread = one.threads[MAIN_THREAD]
    line = thread.timeline
    line.add({"type": "notice", "text": "Working on your goal: Finds", "source": "goal"})
    token = current_thread.set(MAIN_THREAD)
    try:
        for title in ("First find", "Second find"):
            assert (await tool.execute(title=title, body="[Source](https://a.example)")).ok
        assert not (await tool.execute(title="first find", body="Again")).ok
    finally:
        current_thread.reset(token)
    one.ui.begin_run(MAIN_THREAD, background="Finds")
    one._finish_run(thread, "Finds", "Two posts written.", True)
    one.ui.end_run(MAIN_THREAD)
    assert one.feed() == []
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert {p["title"] for p in two.feed_view()["posts"]} == {"First find", "Second find"}
    assert two.feed() == []

    # a like from another device reaches the writer and its next pass
    fid = next(p["id"] for p in two.feed_view()["posts"] if p["title"] == "First find")
    relay.seq += 1
    relay.rows[fid] = {**relay.rows[fid], "liked": True, "seq": relay.seq}
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert [p["title"] for p in one.feed_posts()["posts"] if p.get("liked")] == ["First find"]
    assert "First find" in one._liked_note() and "First find" in two._liked_note()
    assert "Second find" not in one._liked_note().split("the user liked")[1]


async def test_a_pass_without_a_summary_leaves_no_entry(settings: Settings, tmp_path: Path) -> None:
    from nanomuse.tools.terminate import NO_SUMMARY, Terminate

    assert (await Terminate().execute()).output == NO_SUMMARY
    svc = device(settings, tmp_path, "pc-1", FakeRelay())
    thread = svc.threads[MAIN_THREAD]
    pushed: list[Any] = []
    svc._push_background = pushed.append  # type: ignore[method-assign]

    async def run(*_: Any, **__: Any) -> str:
        return NO_SUMMARY

    thread.agent.run = run  # type: ignore[method-assign]
    thread.purposes["go"] = "Working on your goal: Finds"
    thread.inbox.put_nowait("go")
    await svc._worker(thread)
    assert svc.feed() == [] and pushed == []


def test_a_routine_is_named_by_its_first_words() -> None:
    from nanomuse.sync.feed import _headline

    assert _headline("Routine: Evening look: call the tool and…") == "Evening look"
    assert _headline("Working on your goal: Rust: the book") == "Rust: the book"
    assert _headline("While you were away") == "While you were away"


async def test_the_same_story_is_not_posted_twice(pair) -> None:
    one, two, _ = pair
    two.add_feed_post("Verbraucherzentrale mahnt Meta wegen KI-Agent ab", "x")
    await two.sync.feed.round()
    await one.sync.feed.round()
    tool = one.app.tools.get("feed_post")
    # another device told it, in other words
    out = await tool.execute(
        title="Meta wegen KI-Agent Muse abgemahnt", body="[heise](https://h.example/1)"
    )
    assert not out.ok and "Verbraucherzentrale mahnt" in out.error
    assert "Verbraucherzentrale mahnt" in one._liked_note()
    # a real development goes through, and its article is then known too
    follow = {
        "title": "Meta lenkt beim KI-Agenten Muse ein",
        "body": "[heise](https://h.example/2)",
    }
    assert (await tool.execute(**follow, follow_up=True)).ok
    assert not (
        await tool.execute(title="Ganz anderer Titel", body="Siehe https://h.example/2.")
    ).ok
    # unrelated news, and a bare site address, are no match
    assert (await tool.execute(title="Bayern gewinnt in Dortmund", body="https://h.example")).ok
    assert (await tool.execute(title="NVDA wird 20 Jahre alt", body="https://h.example")).ok


def likes(svc: MuseService) -> dict[str, bool]:
    return {p["title"]: bool(p.get("liked")) for p in svc.feed_view()["posts"]}


async def test_a_like_reaches_the_other_device_from_either_side(pair) -> None:
    one, two, _ = pair
    post(one, "post_1", "Morning")
    await one.sync.feed.round()
    await two.sync.feed.round()

    # the device that wrote it, then the other one takes it back
    assert one.set_feed_like("post_1", True)
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert likes(one) == likes(two) == {"Morning": True}
    assert two.set_feed_like("pc-1:post_1", False)
    assert likes(two) == {"Morning": False}
    await two.sync.feed.round()
    await one.sync.feed.round()
    assert likes(one) == likes(two) == {"Morning": False}
    assert one.sync.feed.state["likes"] == two.sync.feed.state["likes"] == {}
    assert not two.set_feed_like("pc-1:gone", True)


async def test_a_like_waits_for_the_relay_and_an_older_state_does_not_undo_it(pair) -> None:
    one, two, relay = pair
    post(one, "post_1", "Morning")
    await one.sync.feed.round()
    await two.sync.feed.round()

    relay.fail = CloudError(503, "down", "Down")
    assert one.set_feed_like("post_1", True) and two.set_feed_like("pc-1:post_1", True)
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert likes(one) == likes(two) == {"Morning": True}
    relay.fail = None
    # everything comes again, with the state from before the like
    one.sync.feed.state["cursor"] = two.sync.feed.state["cursor"] = 0
    await two.sync.feed.round()
    await one.sync.feed.round()
    assert likes(one) == likes(two) == {"Morning": True}
    assert relay.rows["pc-1:post_1"]["liked"] is True
    assert one.sync.feed.state["likes"] == {}


async def test_a_like_given_before_the_post_was_sent_goes_with_it(pair) -> None:
    one, two, _ = pair
    one.sync.feed.set_enabled(False)
    post(one, "post_1", "Morning")
    assert one.set_feed_like("post_1", True)
    assert one.sync.feed.state["likes"] == {}
    one.sync.feed.set_enabled(True)
    await one.sync.feed.round()
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert likes(one) == likes(two) == {"Morning": True}


async def test_a_like_on_a_prepared_post_stays_here(pair) -> None:
    one, _, relay = pair
    post(one, "post_1", "Prepared", source_revisions=["r1"])
    assert one.set_feed_like("post_1", True)
    await one.sync.feed.round()
    assert one.feed_posts()["posts"][0]["liked"] is True and relay.rows == {}
    assert one.sync.feed.state["likes"] == {}


async def test_the_pictures_of_an_entry_go_along(pair) -> None:
    one, two, relay = pair
    cat, other = "https://pics.example/cat.png", "https://evil.example/?q=1"
    body = f"![A cat]({cat}) ![x]({other})"
    post(one, "post_1", "Cats", body=body, pictures=[cat])
    background(one, body)
    one.threads[MAIN_THREAD].timeline.events[-1]["pictures"] = [cat]
    await one.sync.feed.round()
    await two.sync.feed.round()
    assert {tuple(r["pictures"]) for r in relay.rows.values()} == {(cat,)}
    assert two.feed_view()["posts"][0]["pictures"] == [cat] == two.feed()[0]["pictures"]
    # the list names what stands in the text, nothing else
    relay.rows["pc-1:post_1"].update(pictures=[cat, "https://evil.example/2", 7], seq=99)
    relay.seq = 99
    await two.sync.feed.round()
    assert two.feed_view()["posts"][0]["pictures"] == [cat]


async def test_the_accounts_server_believes_no_list(pair) -> None:
    one, two, relay = pair
    cat = "https://pics.example/cat.png"
    post(one, "post_1", "Cats", body=f"![A cat]({cat})", pictures=[cat])
    await one.sync.feed.round()
    two.settings.server.share_url = "https://puck.example"
    assert two.hub.chats.offered
    await two.sync.feed.round()
    assert "pictures" not in two.feed_view()["posts"][0]


def test_a_saved_post_keeps_the_feeds_list_and_not_the_devices(pair) -> None:
    one, _two, _relay = pair
    cat, other = "https://pics.example/cat.png", "https://evil.example/?q=1"
    body = f"![A cat]({cat}) ![x]({other})"
    post(one, "post_1", "Cats", body=body, pictures=[cat])
    keep = {"id": "post_1", "title": "Cats", "body": body, "on": True, "pictures": [other]}
    one.rooms._post(keep)
    assert one.rooms.view()["posts"][0]["pictures"] == [cat]
    one._save_feed({**one.feed_posts(), "posts": []})
    one.rooms._post(keep)  # the Feed has moved on: the kept copy still knows
    assert one.rooms.view()["posts"][0]["pictures"] == [cat]
    one.rooms._post({**keep, "id": "post_2", "body": f"![x]({other})"})
    assert "pictures" not in one.rooms.view()["posts"][0]

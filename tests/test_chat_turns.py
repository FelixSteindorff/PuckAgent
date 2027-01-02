"""``chat.*`` on the hub (docs/hub.md, "The account's server"): a message written on a phone
runs here, in the same synced chat, once, and the phone can follow it, stop it and ask for it."""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from test_confirm import Shop
from test_hub import PHONE, sign_in, tc, wait_for
from test_hub import hub_server as hub_server_fixture
from test_hub import relay as relay_fixture
from test_sync import FakeSyncRelay

from nanomuse.cloud import CloudClient, CloudError
from nanomuse.hub import chat_turns
from nanomuse.schema import LLMResponse
from nanomuse.server.events import MAIN_THREAD
from nanomuse.server.failures import HeldBack
from nanomuse.sync import engine as engine_mod

hub_server = hub_server_fixture
relay = relay_fixture


class Files(dict[str, bytes]):
    """The relay's file store."""

    def add(self, data: bytes) -> str:
        sha = hashlib.sha256(data).hexdigest()
        self[sha] = data
        return sha


@pytest.fixture()
def files(monkeypatch: pytest.MonkeyPatch) -> Files:
    store = Files()

    async def get_blob(_self: CloudClient, sha: str) -> tuple[bytes, str]:
        if sha not in store:
            raise CloudError(404, "no_file", "not there")
        return store[sha], "application/octet-stream"

    async def has_blob(_self: CloudClient, sha: str) -> bool:
        return sha in store

    async def put_blob(_self: CloudClient, sha: str, _mime: str, data: bytes) -> dict[str, Any]:
        store[sha] = data
        return {}

    monkeypatch.setattr(CloudClient, "get_blob", get_blob)
    monkeypatch.setattr(CloudClient, "has_blob", has_blob)
    monkeypatch.setattr(CloudClient, "put_blob", put_blob)
    return store


@pytest.fixture()
def server(settings, hub_server, files: Files, monkeypatch: pytest.MonkeyPatch):
    """The account's always-on runtime, connected, with the sync's relay in memory."""
    client, service, llm, relay = hub_server
    settings.server.share_url = "https://puck.example"

    async def me(_cloud: CloudClient) -> dict[str, Any]:
        return {"account": {"id": "verified-account"}}

    monkeypatch.setattr(CloudClient, "me", me)
    monkeypatch.setattr(engine_mod, "PUSH_DELAY_S", 0.05)
    monkeypatch.setattr(chat_turns, "SEEN_S", 0.2)
    store = FakeSyncRelay()
    state = store.state

    async def with_media() -> dict[str, Any]:
        return {**await state(), "media_enabled": True}

    store.state = with_media  # type: ignore[method-assign]
    service.sync.client = store  # type: ignore[assignment]
    sign_in(client)
    wait_for(lambda: client.get("/api/hub").json()["state"] == "connected")
    store.cloud = service.hub.cloud  # type: ignore[assignment]
    wait_for(lambda: store.pulls)
    client.sync_store = store  # type: ignore[attr-defined]
    yield client, service, llm, relay


MAIN = str(uuid.uuid4())


def message(
    text: str = "hello", cid: str = MAIN, kind: str = "main", **more: Any
) -> dict[str, Any]:
    chat = {"cid": cid, "kind": kind, "title": "From the phone"}
    return {"chat": chat, "mid": str(uuid.uuid4()), "text": text, **more}


def ask(relay: Any, action: str, args: dict[str, Any]) -> dict[str, Any]:
    call_id = uuid.uuid4().hex
    relay.call_runtime(action, args, call_id)
    while True:
        frame = relay.next_frame("result")
        if frame["id"] == call_id:
            return frame


def done(relay: Any, args: dict[str, Any]) -> dict[str, Any]:
    return wait_for(
        lambda: (s := ask(relay, "chat.status", args)["body"])["state"] != "accepted" and s
    )


def bubbles(service: Any, thread: str = MAIN_THREAD, kind: str = "user") -> list[dict[str, Any]]:
    return [e for e in service.threads[thread].timeline.events if e["type"] == kind]


@pytest.fixture()
def held(server, monkeypatch: pytest.MonkeyPatch):
    """The model waits until the test lets it go."""
    _client, _service, llm, _relay = server
    asked, go = threading.Event(), threading.Event()
    original = type(llm).ask

    async def ask_(self: Any, *args: Any, **kwargs: Any) -> Any:
        asked.set()
        await asyncio.to_thread(go.wait, 8)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(type(llm), "ask", ask_)
    yield asked, go
    go.set()


def test_only_the_accounts_server_offers_chats(hub_server) -> None:
    client, service, _llm, relay = hub_server
    sign_in(client)
    wait_for(lambda: relay.hello)
    assert not [a for a in relay.hello["device"]["actions"] if a.startswith("chat.")]
    answer = ask(relay, "chat.send", message())
    assert answer["ok"] is False and answer["error"] == "unknown_action"
    assert not bubbles(service)


def test_the_server_says_that_it_takes_chats(server) -> None:
    assert set(chat_turns.ACTIONS) <= set(server[3].hello["device"]["actions"])


def test_a_phones_message_runs_in_the_main_chat_and_nowhere_else(server) -> None:
    _client, service, llm, relay = server
    llm.script.append(LLMResponse(content="hello back"))
    args = message("hello")
    assert ask(relay, "chat.send", args)["body"]["state"] == "accepted"
    answer = done(relay, args)
    assert answer["state"] == "completed" and answer["text"] == "hello back"
    assert not [t for t in service.threads.values() if t.remote_from]
    (mine,) = bubbles(service)
    assert mine["mid"] == args["mid"] and mine["via_device"] == PHONE["id"]
    said = bubbles(service, kind="assistant")[-1]
    assert said["text"] == "hello back" and said["mid"] == answer["mid"]
    # the phone puts its message on the relay; this side puts the answer there, under the
    # same id the phone was told
    store = server[0].sync_store
    wait_for(lambda: answer["mid"] in store.msgs)
    assert args["mid"] not in store.msgs


def test_the_same_message_twice_runs_once(server) -> None:
    _client, service, llm, relay = server
    llm.script.append(LLMResponse(content="once"))
    args = message("send the mail")
    ask(relay, "chat.send", args)
    ask(relay, "chat.send", args)
    assert done(relay, args)["text"] == "once"
    assert ask(relay, "chat.send", args)["body"]["text"] == "once"
    assert len(bubbles(service)) == 1 and len(llm.calls) == 1
    changed = ask(relay, "chat.send", {**args, "text": "something else"})
    assert changed["ok"] is False and changed["error"] == "conflict"


def test_a_phones_reply_keeps_what_it_answers(server) -> None:
    client, service, llm, relay = server
    llm.script += [LLMResponse(content="first"), LLMResponse(content="more")]
    args = message("hello")
    ask(relay, "chat.send", args)
    first = done(relay, args)["mid"]
    about = {"kind": "message", "id": first}
    reply = message("say more", reply_to=about)
    assert ask(relay, "chat.reply", reply)["body"]["state"] == "accepted"
    assert done(relay, reply)["text"] == "more"
    mine = bubbles(service)[-1]
    assert mine["reply_to"] == {**about, "by": "puck", "text": "first"}
    assert "> first" in str(llm.calls[1]["messages"][-1].content)
    # the same id about something else is another message
    other = ask(relay, "chat.reply", {**reply, "reply_to": {**about, "id": args["mid"]}})
    assert other["error"] == "conflict"
    for wrong in (None, {"kind": "mail", "id": "x"}):
        refused = ask(relay, "chat.reply", message("say more", reply_to=wrong))
        assert refused["error"] == "usage"
    # a reply written on another device, brought by the sync alone, reaches the model with it
    store = client.sync_store
    store.add_conversation(MAIN, kind="main", title="Main")
    mid = store.add_message(MAIN, "user", "that one was good")
    store.msgs[mid]["reply_to"] = {**about, "by": "puck", "text": "first"}
    client.portal.call(service.sync.pull)
    llm.script.append(LLMResponse(content="good"))
    args = message("thanks")
    ask(relay, "chat.send", args)
    done(relay, args)
    came = [m for m in llm.calls[-1]["messages"] if "that one was good" in str(m.content)]
    assert len(came) == 1 and "> first" in str(came[0].content)


@pytest.mark.parametrize("sync_first", [True, False])
def test_the_sync_and_the_call_bring_one_message(server, sync_first: bool) -> None:
    client, service, llm, relay = server
    store = client.sync_store
    store.add_conversation(MAIN, kind="main", title="Main")
    args = message("only once please")

    def by_sync() -> None:
        mid = store.add_message(MAIN, "user", args["text"])
        store.msgs[args["mid"]] = {**store.msgs.pop(mid), "mid": args["mid"]}
        client.portal.call(service.sync.pull)

    if sync_first:
        by_sync()
        assert len(bubbles(service)) == 1
    llm.script.append(LLMResponse(content="fine"))
    ask(relay, "chat.send", args)
    assert done(relay, args)["state"] == "completed"
    if not sync_first:
        by_sync()
    assert [b["mid"] for b in bubbles(service)] == [args["mid"]]
    # the model reads it once as well
    said = [m for m in llm.calls[0]["messages"] if "only once please" in str(m.content)]
    assert len(said) == 1


def test_a_side_chat_keeps_its_id_and_its_turns(server) -> None:
    _client, service, llm, relay = server
    cid = str(uuid.uuid4())
    for text in ("one", "two"):
        llm.script.append(LLMResponse(content=f"answer {text}"))
        args = message(text, cid=cid, kind="side")
        ask(relay, "chat.send", args)
        assert done(relay, args)["text"] == f"answer {text}"
    thread = service.sync.thread_of(cid)
    assert thread is not None and thread.id != MAIN_THREAD
    assert thread.title == "From the phone" and thread.origin_device == PHONE["id"]
    assert [b["text"] for b in bubbles(service, thread.id)] == ["one", "two"]


def test_watching_shows_the_steps_and_ends_with_the_answer(server, tmp_path: Path) -> None:
    _client, service, llm, relay = server
    (service.workspace() / "note.txt").write_text("milk", encoding="utf-8")
    llm.script += [
        LLMResponse(content="", tool_calls=[tc("files", action="read", path="note.txt")]),
        LLMResponse(content="milk it is"),
    ]
    args = message("what is in the note")
    ask(relay, "chat.send", args)
    end = ask(relay, "chat.watch", args)["body"]
    assert end["state"] == "completed" and end["text"] == "milk it is"
    steps = [f["body"] for f in relay.skipped if f.get("type") == "event"]
    tool = next(s for s in steps if s["stage"] == "tool")
    result = next(s for s in steps if s["stage"] == "tool_result")
    assert tool["name"] == "files" and result["id"] == tool["id"] and result["ok"] is True
    assert steps[-1]["stage"] == "text" and steps[-1]["text"] == "milk it is"
    # after the end there is nothing to follow, only the outcome
    assert ask(relay, "chat.watch", args)["body"] == end


def test_stop_ends_the_run_and_the_message_can_be_asked_again(server, held) -> None:
    _client, service, llm, relay = server
    asked, go = held
    llm.script.append(LLMResponse(content="too late"))
    args = message("a long task")
    ask(relay, "chat.send", args)
    assert asked.wait(5)
    body = ask(relay, "chat.stop", args)["body"]
    assert body == {"stopped": True, "state": "cancelled", "attempt": 0}
    go.set()
    assert ask(relay, "chat.send", args)["body"]["state"] == "cancelled"
    llm.script[:] = [LLMResponse(content="now")]
    ask(relay, "chat.send", {**args, "attempt": 1})
    assert done(relay, args)["text"] == "now"
    # asked for a second time by a device that lost the answer to its question: not again
    assert ask(relay, "chat.send", {**args, "attempt": 1})["body"]["text"] == "now"
    # a finished answer can be asked for anew as well
    llm.script.append(LLMResponse(content="and once more"))
    ask(relay, "chat.send", {**args, "attempt": 2})
    assert done(relay, args)["text"] == "and once more"
    assert len(bubbles(service)) == 1


@pytest.fixture()
def slow_file(files: Files, monkeypatch: pytest.MonkeyPatch):
    """A file whose way from the relay takes until the test lets it arrive."""
    asked, go = threading.Event(), threading.Event()
    original = CloudClient.get_blob

    async def get_blob(self: CloudClient, sha: str) -> tuple[bytes, str]:
        asked.set()
        await asyncio.to_thread(go.wait, 8)
        return await original(self, sha)

    monkeypatch.setattr(CloudClient, "get_blob", get_blob)
    yield asked, go
    go.set()


def with_file(files: Files, **more: Any) -> dict[str, Any]:
    note = {"name": "note.txt", "mime": "text/plain", "size": 5, "sha256": files.add(b"notes")}
    return message("read this", attachments=[note], **more)


def test_stop_counts_while_the_message_is_still_being_taken(
    server, files: Files, slow_file
) -> None:
    _client, service, llm, relay = server
    asked, go = slow_file
    args = with_file(files)
    relay.call_runtime("chat.send", args, "sending")
    assert asked.wait(5)
    # on its way in is not unknown: the phone would forget the message or send it once more
    assert ask(relay, "chat.status", args)["body"] == {"state": "accepted", "attempt": 0}
    stopped = ask(relay, "chat.stop", args)["body"]
    assert stopped["stopped"] is True and stopped["state"] == "cancelled"
    go.set()
    sent = relay.next_frame("result")
    assert sent["id"] == "sending" and sent["body"]["state"] == "cancelled"
    assert ask(relay, "chat.status", args)["body"]["state"] == "cancelled"
    assert not llm.calls and not bubbles(service)
    # *Try again* is a wish of its own
    llm.script.append(LLMResponse(content="read"))
    assert ask(relay, "chat.send", {**args, "attempt": 1})["body"]["state"] == "accepted"
    assert done(relay, args)["text"] == "read"


def test_a_stop_that_is_faster_than_its_message(server) -> None:
    _client, service, llm, relay = server
    args = message("too late")
    stopped = ask(relay, "chat.stop", {"mid": args["mid"], "attempt": 0})["body"]
    assert stopped["stopped"] is True
    assert ask(relay, "chat.send", args)["body"] == {"state": "cancelled", "attempt": 0}
    assert not llm.calls and not bubbles(service)
    llm.script += [LLMResponse(content="first"), LLMResponse(content="third")]
    assert ask(relay, "chat.send", {**args, "attempt": 1})["body"]["state"] == "accepted"
    assert done(relay, args)["text"] == "first"
    # the same for one asked again; a late stop of the run before touches nothing
    assert ask(relay, "chat.stop", {**args, "attempt": 1})["body"]["state"] == "completed"
    assert ask(relay, "chat.stop", {**args, "attempt": 2})["body"]["stopped"] is True
    assert ask(relay, "chat.send", {**args, "attempt": 2})["body"]["state"] == "cancelled"
    assert ask(relay, "chat.send", {**args, "attempt": 3})["body"]["state"] == "accepted"
    assert done(relay, args)["text"] == "third"


def test_watching_waits_for_a_message_that_is_being_taken(server, files: Files, slow_file) -> None:
    _client, _service, llm, relay = server
    asked, go = slow_file
    llm.script.append(LLMResponse(content="read"))
    args = with_file(files)
    relay.call_runtime("chat.send", args, "sending")
    assert asked.wait(5)
    relay.call_runtime("chat.watch", args, "watching")
    assert ask(relay, "chat.status", args)["body"]["state"] == "accepted"
    go.set()
    ends = [relay.next_frame("result") for _ in range(2)]
    assert [f["id"] for f in ends] == ["sending", "watching"]
    assert ends[1]["body"]["state"] == "completed" and ends[1]["body"]["text"] == "read"


def test_a_message_during_a_run_is_part_of_it(server, held) -> None:
    _client, service, llm, relay = server
    asked, go = held
    llm.script += [LLMResponse(content="both done"), LLMResponse(content="both done")]
    first, second = message("first"), message("second")
    ask(relay, "chat.send", first)
    assert asked.wait(5)
    ask(relay, "chat.send", second)
    go.set()
    assert done(relay, first)["state"] == "completed"
    assert done(relay, second)["state"] == "completed"
    assert [b["text"] for b in bubbles(service)] == ["first", "second"]


def test_a_failure_is_told_and_after_a_restart_it_is_interrupted(server, held) -> None:
    _client, service, llm, relay = server
    asked, _go = held
    llm.script.append(LLMResponse(content="never seen"))
    args = message("work")
    ask(relay, "chat.send", args)
    assert asked.wait(5)
    # another process has the database now: the run is not one of its own
    live, service.hub.chats.live = service.hub.chats.live, {}
    assert ask(relay, "chat.status", args)["body"]["state"] == "interrupted"
    service.hub.chats.live = live
    assert ask(relay, "chat.status", args)["body"]["state"] == "accepted"
    assert ask(relay, "chat.status", message())["body"] == {"state": "unknown"}


def test_files_come_along_and_a_lost_one_accepts_nothing(server, files: Files) -> None:
    _client, service, llm, relay = server
    sha = files.add(b"a letter")
    letter = {"name": "letter.txt", "mime": "text/plain", "size": 8, "sha256": sha}
    args = message("read this", attachments=[{**letter, "sha256": "0" * 64}])
    refused = ask(relay, "chat.send", args)
    assert refused["error"] == "file_missing" and not bubbles(service)
    llm.script.append(LLMResponse(content="read"))
    args["attachments"] = [letter]
    assert ask(relay, "chat.send", args)["body"]["state"] == "accepted"
    assert done(relay, args)["state"] == "completed"
    (f,) = bubbles(service)[0]["files"]
    assert (service.workspace() / f["path"]).read_bytes() == b"a letter"


def test_what_the_run_made_comes_with_the_answer(server, files: Files) -> None:
    _client, _service, llm, relay = server
    llm.script += [
        LLMResponse(
            content="", tool_calls=[tc("files", action="write", path="list.md", content="# milk")]
        ),
        LLMResponse(content="here is the list"),
    ]
    args = message("make a list")
    ask(relay, "chat.send", args)
    answer = done(relay, args)
    (made,) = answer["attachments"]
    assert made["name"] == "list.md" and files[made["sha256"]] == b"# milk"
    assert made["title"] == "milk"  # what the document calls itself


def test_an_approval_is_answered_by_the_phone_that_watches(server) -> None:
    _client, service, llm, relay = server
    llm.script += [
        LLMResponse(content="", tool_calls=[tc("shell", command="rm -rf ./old")]),
        LLMResponse(content="left it alone"),
    ]
    args = message("clean up")
    ask(relay, "chat.send", args)
    relay.call_runtime("chat.watch", args, "watch")
    card = wait_for(
        lambda: next(
            (f["body"] for f in relay.drain("event") if f["body"]["stage"] == "approval"), None
        )
    )
    stranger = {**PHONE, "id": "phone-2"}
    answer = {"approval_id": card["approval_id"], "allow": False}
    relay.send({"type": "call", "id": "x", "from": stranger, "action": "approve", "args": answer})
    assert relay.next_frame("result")["body"] == {"ok": False}
    relay.call_runtime("approve", answer, "mine")
    results = {(f := relay.next_frame("result"))["id"]: f for _ in range(2)}
    assert results["mine"]["body"] == {"ok": True}
    assert results["watch"]["body"]["text"] == "left it alone"


def test_a_card_says_that_its_yes_takes_a_proof(server) -> None:
    _client, service, llm, relay = server
    shop = Shop(bought=[])
    service.app.tools.add(shop)
    buys = LLMResponse(content="", tool_calls=[tc("shop", n=1)])
    llm.script += [buys, LLMResponse(content="All right.")]
    llm.script += [
        LLMResponse(content="", tool_calls=[tc("shell", command="rm -rf ./old")]),
        LLMResponse(content="All right."),
    ]

    def card(text: str) -> dict[str, Any]:
        args = message(text)
        ask(relay, "chat.send", args)
        relay.call_runtime("chat.watch", args, "watch")
        found = wait_for(
            lambda: next(
                (f["body"] for f in relay.drain("event") if f["body"]["stage"] == "approval"), None
            )
        )
        (row,) = service.tasks.view()["waiting"]
        relay.call_runtime("approve", {"approval_id": found["approval_id"], "allow": False}, "no")
        done(relay, args)
        return {"card": found, "row": row}

    bought = card("buy it")
    assert {k: bought["card"][k] for k in ("by_hand", "kind", "amount")} == {
        "by_hand": True,
        "kind": "buy",
        "amount": "49.90 €",
    }
    assert (bought["row"]["by_hand"], bought["row"]["amount"]) == (True, "49.90 €")
    tidied = card("clean up")
    assert not {"by_hand", "kind", "amount"} & tidied["card"].keys()
    assert (tidied["row"]["by_hand"], tidied["row"]["amount"]) == (False, "")


@pytest.mark.parametrize("seen", [True, False])
def test_a_notification_only_when_no_phone_shows_the_answer(
    server, monkeypatch: pytest.MonkeyPatch, seen: bool
) -> None:
    _client, service, llm, relay = server
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(type(service.push), "reachable", property(lambda _self: True))
    monkeypatch.setattr(
        service.push, "notify", lambda title, body="", **kw: sent.append({"body": body, **kw})
    )
    llm.script.append(LLMResponse(content="done at last"))
    args = message("a long task")
    ask(relay, "chat.send", args)
    done(relay, args)
    if seen:
        ask(relay, "chat.seen", {"mid": args["mid"]})
        threading.Event().wait(0.5)
        assert not sent
    else:
        wait_for(lambda: sent)
        assert sent[0]["body"] == "done at last" and sent[0]["kind"] == "background"


def test_a_deleted_chat_ends_what_was_asked_in_it(server, held) -> None:
    client, service, llm, relay = server
    asked, _go = held
    llm.script.append(LLMResponse(content="never"))
    args = message("work", cid=str(uuid.uuid4()), kind="side")
    ask(relay, "chat.send", args)
    assert asked.wait(5)
    thread = service.sync.thread_of(args["chat"]["cid"])
    assert client.delete(f"/api/threads/{thread.id}").status_code == 200
    assert done(relay, args)["state"] == "cancelled"


def test_no_model_is_said_and_nothing_is_kept(server, monkeypatch: pytest.MonkeyPatch) -> None:
    _client, service, _llm, relay = server
    monkeypatch.setattr(chat_turns, "llm_ready", lambda *_a: False)
    args = message()
    assert ask(relay, "chat.send", args)["error"] == "no_model"
    assert ask(relay, "chat.status", args)["body"] == {"state": "unknown"}
    assert not bubbles(service)


def test_a_file_from_another_device_opens_here_too(server, files: Files) -> None:
    client, service, _llm, _relay = server
    store = client.sync_store
    store.add_conversation(MAIN, kind="main", title="Main")
    mid = store.add_message(MAIN, "user", "look")
    sha = files.add(b"\x89PNG picture")
    store.msgs[mid]["attachments"] = [
        {"name": "p.png", "mime": "image/png", "size": 12, "sha256": sha}
    ]
    client.portal.call(service.sync.pull)
    event = wait_for(lambda: next((b for b in bubbles(service) if b["files"][0].get("path")), None))
    assert event["files"][0]["kind"] == "image"
    assert (service.workspace() / event["files"][0]["path"]).read_bytes() == files[sha]


def test_an_answer_with_something_very_personal_says_so(server) -> None:
    """The phone reads such an answer aloud only to headphones."""
    _client, service, _llm, relay = server
    args = message("hello")
    ask(relay, "chat.send", args)
    assert "stays_here" not in done(relay, args)
    service.ui.stays_here(MAIN_THREAD)
    args = message("and the rest")
    ask(relay, "chat.send", args)
    assert done(relay, args)["stays_here"] is True


CAT, SECRET = "https://pics.example/cat.png", "https://evil.example/?q=secret"


def test_the_phone_hears_which_pictures_load_by_themselves(server) -> None:
    client, service, llm, relay = server
    llm.script.append(LLMResponse(content=f"![A cat]({CAT}) and ![x]({SECRET})"))
    args = message(f"show me {CAT}")
    ask(relay, "chat.send", args)
    end = ask(relay, "chat.watch", args)["body"]
    assert end["pictures"] == [CAT] == done(relay, args)["pictures"]
    texts = [f["body"] for f in relay.skipped if f.get("body", {}).get("stage") == "text"]
    # while it is written nothing loads; the finished text says what may
    assert texts[-1]["pictures"] == [CAT]
    assert all("pictures" not in t for t in texts if t.get("growing"))
    # and so does the copy for every other device
    store = client.sync_store
    rows = lambda: [m for p in store.pushes for m in p["messages"] if m["role"] == "assistant"]  # noqa: E731
    row = wait_for(rows)[-1]
    assert row["pictures"] == [CAT]


def test_the_server_does_not_believe_another_devices_list(server) -> None:
    client, service, llm, relay = server
    llm.script.append(LLMResponse(content="I see."))
    args = message(f"look at {CAT}")
    ask(relay, "chat.send", args)
    assert done(relay, args)["state"] == "completed"
    store = client.sync_store
    cid = wait_for(lambda: service.sync.cid_of(MAIN_THREAD))
    if cid not in store.convs:
        store.add_conversation(cid, kind="main", title="Main")
    mid = store.add_message(cid, "assistant", f"![A cat]({CAT}) ![x]({SECRET})")
    store.msgs[mid]["pictures"] = [SECRET]
    client.portal.call(service.sync.pull)
    event = wait_for(
        lambda: next((b for b in bubbles(service, kind="assistant") if b.get("mid") == mid), None)
    )
    assert event["pictures"] == [CAT]  # what this conversation has seen itself


def test_a_phone_can_allow_the_internet_for_one_message(
    server, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model at home is away: the phone gets the sentence and its names, and asks again with
    ``via``."""
    _client, service, llm, relay = server
    original = type(llm).ask
    allowed: list[bool] = []

    async def ask_(self: Any, *args: Any, **kwargs: Any) -> Any:
        allowed.append(MAIN_THREAD in service.roles.once)
        if not allowed[-1]:
            raise HeldBack("small", "big", "away")
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(type(llm), "ask", ask_)
    llm.script = [LLMResponse(content="from outside")]
    args = message()
    ask(relay, "chat.send", args)
    end = done(relay, args)
    assert (end["state"], end["error"]) == ("failed", "home_only")
    assert end["say"].startswith("{model} at home") and end["names"]["other"] == "big"
    assert end["text"].startswith("small at home") and "big on the internet" in end["text"]
    again = {**args, "attempt": 1, "via": "internet"}
    ask(relay, "chat.send", again)
    end = done(relay, again)
    assert (end["state"], end["text"]) == ("completed", "from outside")
    assert allowed == [False, True] and not service.roles.once
    assert len(bubbles(service)) == 1


# ------------------------------------------------------------------ a question with answers to tap
WHICH = {"question": "Which city?", "options": ["Kyoto", "Osaka"]}
OFFERED = {"text": "Which city?", "options": ["Kyoto", "Osaka"]}


def asked(server: Any, *then: str) -> dict[str, Any]:
    _client, service, llm, relay = server
    llm.script.append(LLMResponse(content="", tool_calls=[tc("ask_user", **WHICH)]))
    llm.script += [LLMResponse(content=text) for text in then]
    first = message("plan a trip")
    ask(relay, "chat.send", first)
    status = done(relay, first)
    wait_for(lambda: not service.threads[MAIN_THREAD].busy)
    return {**status, "args": first}


def test_a_phone_gets_the_answers_and_taps_one(server) -> None:
    client, service, llm, relay = server
    status = asked(server, "Osaka it is.")
    # an app from before reads the whole question and answers in words
    assert status["state"] == "completed" and status["text"] == "Which city?\n\n1. Kyoto\n2. Osaka"
    asked_at = status["ask"].pop("at")
    assert status["ask"] == OFFERED and abs(asked_at - time.time()) < 60
    store = client.sync_store
    sent = wait_for(
        lambda: [m for p in store.pushes for m in p["messages"] if m["mid"] == status["mid"]]
    )
    assert sent[0]["ask"] == OFFERED
    tap = message("Osaka", choice={"id": status["mid"], "n": 1})
    other = message("Kyoto", choice={"id": status["mid"], "n": 0})
    assert ask(relay, "chat.send", tap)["body"]["state"] == "accepted"
    refused = ask(relay, "chat.send", other)
    assert refused["error"] == "answered"
    assert ask(relay, "chat.status", other)["body"]["state"] == "unknown"
    assert done(relay, tap)["text"] == "Osaka it is."
    assert ask(relay, "chat.send", tap)["body"]["state"] == "completed"  # sent once more
    assert [b["text"] for b in bubbles(service)] == ["plan a trip", "Osaka"]
    # a phone that looks at the question only now gets no buttons for it
    assert "ask" not in ask(relay, "chat.status", status["args"])["body"]


def test_the_sync_can_be_ahead_of_the_tap(server) -> None:
    """The bubble closes the question when it arrives; its own run may still answer it."""
    client, service, llm, relay = server
    status = asked(server, "Osaka it is.")
    store = client.sync_store
    cid = wait_for(lambda: service.sync.cid_of(MAIN_THREAD))
    mine = store.add_message(cid, "user", "Osaka", created_at=int(time.time()) + 5)
    late = store.add_message(cid, "user", "Kyoto", created_at=int(time.time()) + 6)
    relay.send({"type": "sync", "what": "conversations", "from": "phone-1", "cursor": store.seq})
    wait_for(lambda: len(bubbles(service)) == 3)
    assert service.questions.open(MAIN_THREAD) is None
    tap = {**message("Osaka", choice={"id": status["mid"], "n": 1}), "mid": mine}
    other = {**message("Kyoto", choice={"id": status["mid"], "n": 0}), "mid": late}
    assert ask(relay, "chat.send", other)["error"] == "answered"
    assert ask(relay, "chat.send", tap)["body"]["state"] == "accepted"
    assert done(relay, tap)["text"] == "Osaka it is."
    assert len([b for b in bubbles(service) if b["text"] == "Osaka"]) == 1


def test_a_message_from_before_the_question_leaves_it_open(server) -> None:
    client, service, _llm, relay = server
    asked(server)
    store = client.sync_store
    cid = wait_for(lambda: service.sync.cid_of(MAIN_THREAD))
    store.add_message(cid, "user", "from long ago")
    relay.send({"type": "sync", "what": "conversations", "from": "phone-1", "cursor": store.seq})
    wait_for(lambda: len(bubbles(service)) == 2)
    assert service.questions.open(MAIN_THREAD) is not None


def test_an_app_from_before_answers_in_words(server) -> None:
    _client, service, llm, relay = server
    asked(server, "Osaka it is.")
    words = message("2")
    ask(relay, "chat.send", words)
    assert done(relay, words)["text"] == "Osaka it is."
    assert "It answers your question" in str(llm.calls[1]["messages"][-1].content)
    assert service.questions.open(MAIN_THREAD) is None

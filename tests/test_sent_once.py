"""A message of the web app is taken in once, however often it arrives (nanomuse/server/sent.py)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import LLMResponse
from nanomuse.server import create_app
from nanomuse.server.service import MuseService
from tests.test_server import events_of, wait_idle

MID = "0f8c1d2e3a4b5c6d7e8f9a0b1c2d3e4f"


@pytest.fixture()
def server(settings: Settings) -> Iterator[tuple[TestClient, MuseService, MockLLM]]:
    settings.server.token = "secret-token"
    llm = MockLLM([LLMResponse(content=t) for t in ("Done.", "Again.", "More.")])
    service = MuseService(settings, llm=llm)
    with TestClient(create_app(settings, service)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield client, service, llm


def send(client: TestClient, text: str = "Buy milk", **more: object):  # noqa: ANN202
    return client.post("/api/threads/main/send", json={"text": text, "mid": MID, **more})


def test_the_same_id_again_is_the_same_message(server):
    client, svc, _ = server
    assert client.get(f"/api/messages/{MID}").json()["state"] == "unknown"
    first = send(client).json()
    again = send(client).json()
    wait_idle(svc)
    assert first["state"] == again["state"] == "accepted"
    assert first["event"]["id"] == again["event"]["id"]
    assert first["event"]["mid"] == MID
    assert [e["text"] for e in events_of(client, kind="user")] == ["Buy milk"]
    assert len(events_of(client, kind="assistant")) == 1
    state = client.get(f"/api/messages/{MID}").json()
    assert (state["state"], state["thread"]) == ("accepted", "main")


def test_it_is_on_the_disk_before_the_page_hears_of_it(server, settings):
    client, _, _ = server
    send(client)
    # another process reads the same folder: a server that was killed right after the answer
    second = MuseService(settings, llm=MockLLM([]))
    assert second.sent(MID)["state"] == "accepted"
    assert [e["text"] for e in second.threads["main"].timeline.events if e["type"] == "user"] == [
        "Buy milk"
    ]


def test_a_cleared_chat_does_not_get_the_words_again(server):
    client, svc, _ = server
    send(client)
    wait_idle(svc)
    assert client.post("/api/threads/main/clear").status_code == 200
    again = send(client)
    assert again.json()["state"] == "accepted" and again.json()["event"] is None
    assert events_of(client, kind="user") == []


def test_other_words_under_the_same_id_are_refused(server):
    client, svc, _ = server
    send(client)
    assert send(client, "Buy bread").status_code == 409
    wait_idle(svc)
    assert [e["text"] for e in events_of(client, kind="user")] == ["Buy milk"]


def test_a_refused_message_leaves_no_receipt(server):
    client, svc, _ = server
    assert send(client, files=["attachments/gone.txt"]).status_code == 400
    assert client.get(f"/api/messages/{MID}").json()["state"] == "unknown"
    saved = client.post("/api/files/upload?name=list.txt", content=b"milk").json()["path"]
    assert send(client, files=[saved]).status_code == 200
    assert send(client, files=[saved]).status_code == 200
    wait_idle(svc)
    (event,) = events_of(client, kind="user")
    assert [f["path"] for f in event["files"]] == [saved]


def test_without_a_receipt_the_message_itself_is_the_proof(server, monkeypatch):
    client, svc, _ = server

    def full(*_: object) -> None:
        raise sqlite3.OperationalError("disk is full")

    monkeypatch.setattr(svc.sent_messages, "add", full)
    assert send(client).status_code == 503
    monkeypatch.undo()
    assert client.get(f"/api/messages/{MID}").json()["state"] == "accepted"
    assert send(client).status_code == 200
    wait_idle(svc)
    assert len(events_of(client, kind="user")) == 1


def test_a_chat_that_is_gone_and_an_id_that_is_none(server):
    client, _, _ = server
    body = {"text": "Hi", "mid": MID}
    assert client.post("/api/threads/nowhere/send", json=body).status_code == 404
    assert send(client, mid="NO").status_code == 400
    assert client.get("/api/messages/!!").status_code == 400


def test_an_older_page_without_an_id_sends_as_before(server):
    client, svc, _ = server
    for _ in range(2):
        reply = client.post("/api/threads/main/send", json={"text": "Hi"})
        assert reply.status_code == 200 and "state" not in reply.json()
    wait_idle(svc)
    assert len(events_of(client, kind="user")) == 2


def test_the_socket_takes_the_id_too(server):
    client, svc, _ = server
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"kind": "auth", "token": "secret-token"})
        frame = {"kind": "send", "thread": "main", "text": "Buy milk", "mid": MID}
        ws.send_json(frame)
        ws.send_json(frame)
        sent = []
        while len(sent) < 2:
            msg = ws.receive_json()
            if msg["kind"] == "sent":
                sent.append(msg)
        assert {m["mid"] for m in sent} == {MID}
        assert sent[0]["event"]["id"] == sent[1]["event"]["id"]
        ws.send_json({"kind": "send", "text": "no id"})
    wait_idle(svc)
    assert [e["text"] for e in events_of(client, kind="user")] == ["Buy milk", "no id"]

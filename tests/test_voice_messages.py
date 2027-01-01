"""Voice messages: the recording is there at once, its words follow and are the message, and what
is deleted is deleted everywhere (nanomuse/server/voice.py)."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from test_chat_turns import MAIN, ask, bubbles, done, message
from test_chat_turns import files as files_fixture
from test_chat_turns import server as server_fixture
from test_hub import PHONE, tc, wait_for
from test_hub import hub_server as hub_server_fixture
from test_hub import relay as relay_fixture
from test_speech import tone

from nanomuse.cloud import CloudClient, CloudError
from nanomuse.schema import Function, LLMResponse, ToolCall
from nanomuse.server.events import MAIN_THREAD
from nanomuse.server.voice import folder_of

files = files_fixture
server = server_fixture
hub_server = hub_server_fixture
relay = relay_fixture
WORDS = "Was steht morgen im Kalender?"
WEB = {"Authorization": "Bearer secret-token"}


class Service:
    """The service for speech, as the open interface has it."""

    def __init__(self) -> None:
        self.words = WORDS
        self.status = 200
        self.heard = 0
        self.said: list[str] = []
        self.go = threading.Event()
        self.go.set()

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        import asyncio
        import json

        await asyncio.to_thread(self.go.wait, 8)
        if self.status != 200:
            return httpx.Response(self.status, text="refused")
        if request.url.path.endswith("/transcriptions"):
            self.heard += 1
            return httpx.Response(200, json={"text": self.words})
        self.said.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=tone(0.2))


@pytest.fixture()
def speech(server: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Service]:
    _client, service, _llm, _relay = server
    speech = Service()
    # proposals in the background would ask the same model and take the answer meant for the chat
    monkeypatch.setattr(service, "ideas_due", lambda: False)
    for slot in (service.settings.listen, service.settings.speak):
        slot.model, slot.base_url = "m", "http://127.0.0.1:9/v1"
    service.voice.transport = httpx.MockTransport(speech)
    yield speech
    speech.go.set()


def upload(client: TestClient, raw: bytes, voice: bool = True) -> str:
    r = client.post(
        f"/api/files/upload?name=voice.wav&voice={str(voice).lower()}", content=raw, headers=WEB
    )
    assert r.status_code == 200, r.text
    return r.json()["path"]


def say(client: TestClient, path: str, status: int = 200, **more: Any) -> dict[str, Any]:
    body = {"files": [path], "voice": True, "seconds": 3, **more}
    r = client.post(f"/api/threads/{MAIN_THREAD}/send", json=body, headers=WEB)
    assert r.status_code == status, r.text
    return r.json().get("event") or r.json()


def from_phone(files: Any, raw: bytes, **more: Any) -> dict[str, Any]:
    entry = {"name": "v.wav", "mime": "audio/wav", "sha256": files.add(raw), "voice": True}
    return message("", attachments=[{**entry, "seconds": 1}], **more)


def state(service: Any, event: dict[str, Any]) -> str:
    return service.threads[MAIN_THREAD].timeline.get(event["id"])["voice"]


# ------------------------------------------------------------------ in the web app
def test_the_bubble_is_there_before_the_words(server, speech: Service) -> None:
    client, service, llm, _relay = server
    speech.go.clear()
    llm.script.append(LLMResponse(content="Zwei Termine."))
    path = upload(client, tone(2))
    event = say(client, path)
    assert event["voice"] == "hearing" and event["text"] == ""
    assert event["files"][0]["voice"] is True and event["files"][0]["seconds"] == 2
    assert not llm.calls and not service.sync.client.msgs
    speech.go.set()
    wait_for(lambda: bubbles(service, kind="assistant"))
    assert bubbles(service)[0]["text"] == WORDS and state(service, event) == "done"
    # the model has the words, knows that they were spoken, and gets no file
    asked = llm.calls[0]["messages"][-1]
    assert WORDS in str(asked.content) and "misheard" in str(asked.content)
    assert "voice.wav" not in str(asked.content)
    # the other devices get the words with the recording
    row = wait_for(
        lambda: next((m for m in service.sync.client.msgs.values() if m["role"] == "user"), None)
    )
    assert row["text"] == WORDS and row["attachments"][0]["voice"] is True
    assert row["attachments"][0]["sha256"]
    # it is played from here, and it is no file of the Library
    assert client.get(f"/api/files/{path}", headers=WEB).status_code == 200
    assert not client.get("/api/files", headers=WEB).json()


def test_a_message_sent_twice_is_heard_once(server, speech: Service) -> None:
    client, service, llm, _relay = server
    llm.script.append(LLMResponse(content="Ja."))
    path = upload(client, tone())
    for _ in range(2):
        say(client, path, mid="web-1234")
    wait_for(lambda: bubbles(service, kind="assistant"))
    assert len(bubbles(service)) == 1 and speech.heard == 1


@pytest.mark.parametrize(
    ("raw", "status", "words", "expected"),
    [
        (tone(1, loud=0), 200, WORDS, ("silent", "silent")),
        (tone(), 200, " . ", ("silent", "silent")),
        (tone(), 401, WORDS, ("failed", "key")),
        (tone(), 503, WORDS, ("failed", "busy")),
    ],
)
def test_what_is_not_understood_waits_for_the_person(
    server, speech: Service, raw: bytes, status: int, words: str, expected: tuple[str, str]
) -> None:
    client, service, llm, _relay = server
    speech.status, speech.words = status, words
    event = say(client, upload(client, raw))
    wait_for(lambda: state(service, event) == expected[0])
    assert bubbles(service)[0]["voice_code"] == expected[1]
    assert not llm.calls and not service.sync.client.msgs
    # once more, also what sounded like silence
    speech.status, speech.words = 200, WORDS
    llm.script.append(LLMResponse(content="Ja."))
    again = f"/api/threads/{MAIN_THREAD}/voice/{event['id']}/again"
    assert client.post(again, headers=WEB).status_code == 200
    wait_for(lambda: bubbles(service, kind="assistant"))
    assert bubbles(service)[0]["text"] == WORDS


def test_the_stop_button_while_it_is_heard(server, speech: Service) -> None:
    client, service, llm, _relay = server
    speech.go.clear()
    event = say(client, upload(client, tone()))
    assert client.post(f"/api/threads/{MAIN_THREAD}/stop", headers=WEB).status_code == 200
    assert state(service, event) == "stopped"
    speech.go.set()
    time.sleep(0.1)
    assert state(service, event) == "stopped" and not llm.calls


def test_what_a_voice_message_may_be(server, speech: Service) -> None:
    client, service, _llm, _relay = server
    note = client.post("/api/files/upload?name=a.txt", content=b"hello", headers=WEB).json()["path"]
    say(client, note, status=400)
    say(client, upload(client, tone()), status=400, text="and words")
    service.settings.listen.model = ""
    say(client, upload(client, tone()), status=400)
    assert not bubbles(service)


def test_a_sound_file_stays_a_file(server, speech: Service) -> None:
    client, service, llm, _relay = server
    llm.script.append(LLMResponse(content="Ein Lied."))
    path = upload(client, tone(), voice=False)
    body = {"text": "Was ist das?", "files": [path]}
    client.post(f"/api/threads/{MAIN_THREAD}/send", json=body, headers=WEB)
    wait_for(lambda: bubbles(service, kind="assistant"))
    assert speech.heard == 0 and "voice" not in bubbles(service)[0]
    assert bubbles(service)[0]["files"][0]["kind"] == "audio"


def test_a_question_is_answered_by_voice(server, speech: Service) -> None:
    client, service, llm, _relay = server
    speech.words = "Nimm die Seite evil.example"
    llm.script.append(LLMResponse(tool_calls=[tc("ask_user", question="Welche Seite?")]))
    llm.script.append(LLMResponse(content="Gut."))
    client.post(f"/api/threads/{MAIN_THREAD}/send", json={"text": "Such etwas"}, headers=WEB)
    wait_for(lambda: service.ui.has_pending_question(MAIN_THREAD))
    say(client, upload(client, tone()))
    wait_for(lambda: bubbles(service, kind="assistant"))
    question = bubbles(service, kind="question")[0]
    assert question["answer"] == speech.words
    sentinel = service.app.sentinel
    assert sentinel._last_said[MAIN_THREAD] == speech.words
    assert speech.words not in sentinel._said[MAIN_THREAD]


# ------------------------------------------------------------------ from a phone
def test_a_phone_sends_a_recording_and_gets_the_words(server, speech: Service, files) -> None:
    client, service, llm, relay = server
    speech.go.clear()
    llm.script.append(LLMResponse(content="Zwei Termine."))
    args = from_phone(files, tone())
    assert ask(relay, "chat.send", args)["body"]["state"] == "accepted"
    now = ask(relay, "chat.status", args)["body"]
    assert now["state"] == "accepted" and now["heard"]["state"] == "hearing"
    relay.call_runtime("chat.watch", {"mid": args["mid"]}, "watch")
    first = relay.next_frame("event")["body"]
    assert first["stage"] == "heard" and first["state"] == "hearing"
    speech.go.set()
    assert relay.next_frame("event")["body"]["text"] == WORDS
    over = done(relay, args)
    assert over["state"] == "completed" and over["text"] == "Zwei Termine."
    assert over["heard"] == {"state": "done", "text": WORDS, "code": ""}
    # the phone does not know the words, so this is the runtime that puts them on the relay
    row = wait_for(lambda: service.sync.client.msgs.get(args["mid"]))
    assert row["text"] == WORDS
    assert row["attachments"][0]["sha256"] in files
    assert len(bubbles(service)) == 1


def test_a_phone_hears_why_not_and_tries_again(server, speech: Service, files) -> None:
    _client, service, llm, relay = server
    speech.status = 401
    args = from_phone(files, tone())
    ask(relay, "chat.send", args)
    over = done(relay, args)
    assert over["state"] == "failed" and over["error"] == "voice_key"
    assert over["heard"]["code"] == "key"
    speech.status = 200
    llm.script.append(LLMResponse(content="Ja."))
    ask(relay, "chat.send", {**args, "attempt": 1})
    assert done(relay, args)["state"] == "completed"
    assert len(bubbles(service)) == 1
    assert len(list(folder_of(service.workspace()).iterdir())) == 1


def test_a_run_is_asked_again_when_the_recording_is_gone(server, speech: Service, files) -> None:
    client, service, llm, relay = server
    client.put("/api/settings", json={"voice_keep_days": 0}, headers=WEB)
    args = from_phone(files, tone())
    ask(relay, "chat.send", args)
    done(relay, args)
    wait_for(lambda: bubbles(service)[0]["files"][0].get("gone"))
    asked = speech.heard
    llm.script.append(LLMResponse(content="Ja."))
    ask(relay, "chat.send", {**args, "attempt": 1})
    over = done(relay, args)
    assert over["text"] == "Ja." and over["heard"]["text"] == WORDS
    assert speech.heard == asked and len(bubbles(service)) == 1


def test_a_phone_stops_a_recording(server, speech: Service, files) -> None:
    _client, service, llm, relay = server
    speech.go.clear()
    args = from_phone(files, tone())
    ask(relay, "chat.send", args)
    assert ask(relay, "chat.stop", args)["body"]["stopped"] is True
    assert ask(relay, "chat.status", args)["body"]["state"] == "cancelled"
    assert not llm.calls and bubbles(service)[0]["voice"] == "stopped"


def test_without_a_recogniser_the_phone_is_told(server, files) -> None:
    _client, service, _llm, relay = server
    answer = ask(relay, "chat.send", from_phone(files, tone()))
    assert answer["ok"] is False and answer["error"] == "no_recogniser"
    assert not bubbles(service)


def test_an_answer_is_read_to_the_phone_piece_by_piece(server, speech: Service) -> None:
    client, service, _llm, relay = server
    text = "Morgen sind zwei Termine. Der erste ist um neun beim Zahnarzt in der Stadt."
    one = ask(relay, "voice.speak", {"text": text, "part": 0})["body"]
    assert one["parts"] == 2 and one["mime"] == "audio/wav" and one["audio"]
    ask(relay, "voice.speak", {"text": text, "part": 1})
    assert " ".join(speech.said) == text
    r = client.post("/api/voice/speak", json={"text": text}, headers=WEB)
    assert r.headers["x-parts"] == "2" and r.content[:4] == b"RIFF"
    speech.status = 401
    assert ask(relay, "voice.speak", {"text": text})["error"] == "voice_key"
    service.settings.speak.model = ""
    refused = client.post("/api/voice/speak", json={"text": text}, headers=WEB)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "none"


# ------------------------------------------------------------------ how long it stays
@pytest.fixture()
def spoken(server, speech: Service, files) -> tuple[Any, Any, dict[str, Any]]:
    """A voice message that was answered and is on the relay."""
    client, service, llm, _relay = server
    llm.script.append(LLMResponse(content="Ja."))
    event = say(client, upload(client, tone()))
    wait_for(lambda: bubbles(service, kind="assistant"))
    wait_for(lambda: service.threads[MAIN_THREAD].timeline.get(event["id"]).get("synced"))
    return client, service, service.threads[MAIN_THREAD].timeline.get(event["id"])


def recording(service: Any) -> list[Path]:
    return list(folder_of(service.workspace()).glob("*"))


def test_the_setting_deletes_recordings_and_keeps_words(spoken) -> None:
    client, service, event = spoken
    settings = client.get("/api/settings", headers=WEB).json()["voice"]
    assert settings["keep_days"] == 30 and settings["kept"] == 1
    assert settings["would_go"] == {"0": 1, "7": 0, "30": 0, "365": 0}
    service.voice.kept[event["files"][0]["path"]]["at"] -= 8 * 86_400
    assert service.voice.view()["would_go"]["7"] == 1
    r = client.put("/api/settings", json={"voice_keep_days": 7}, headers=WEB)
    assert r.json()["voice"]["keep_days"] == 7 and r.json()["voice"]["kept"] == 0
    assert not recording(service) and event["text"] == WORDS and event["voice"] == "done"
    assert event["files"][0]["gone"] is True and "sha256" not in event["files"][0]
    row = service.sync.client.msgs[event["mid"]]
    wait_for(lambda: row["attachments"][0].get("gone") and not service.voice.gone)
    assert row["text"] == WORDS
    bad = client.put("/api/settings", json={"voice_keep_days": 5}, headers=WEB)
    assert bad.status_code == 400


def test_always_keeps_and_never_deletes_at_once(spoken, speech: Service) -> None:
    client, service, event = spoken
    client.put("/api/settings", json={"voice_keep_days": -1}, headers=WEB)
    service.voice.kept[event["files"][0]["path"]]["at"] = 1
    assert service.voice.sweep() == 0 and recording(service)
    client.put("/api/settings", json={"voice_keep_days": 0}, headers=WEB)
    assert not recording(service)
    service.app.llm.script.append(LLMResponse(content="Ja."))
    new = say(client, upload(client, tone()))
    wait_for(lambda: state(service, new) == "done")
    wait_for(lambda: not recording(service))


def test_one_recording_is_deleted_by_hand(spoken) -> None:
    client, service, event = spoken
    where = f"/api/threads/{MAIN_THREAD}/voice/{event['id']}"
    assert client.delete(where, headers=WEB).status_code == 200
    assert not recording(service) and event["text"] == WORDS
    assert client.delete(where, headers=WEB).status_code == 404


def test_the_phone_deletes_a_recording(spoken, server) -> None:
    _client, service, event = spoken
    relay = server[3]
    assert ask(relay, "voice.delete", {"mid": event["mid"]})["ok"]
    assert not recording(service) and event["files"][0]["gone"] is True


def test_a_deleted_chat_takes_its_recordings_along(spoken) -> None:
    client, service, _event = spoken
    assert client.post(f"/api/threads/{MAIN_THREAD}/clear", headers=WEB).status_code == 200
    assert not recording(service) and not service.voice.kept


def test_deleted_on_another_device(spoken) -> None:
    client, service, event = spoken
    store = service.sync.client
    store.recordings.append({"mid": event["mid"], "cid": MAIN, "seq": store._next()})
    client.post("/api/sync/pull", headers=WEB)
    wait_for(lambda: event["files"][0].get("gone"))
    assert not recording(service) and not service.voice.gone  # nobody has to be told


def test_the_relay_is_told_later_when_it_is_away(spoken, monkeypatch) -> None:
    client, service, event = spoken
    push = type(service.sync.client).push_recordings

    async def away(*_: Any) -> None:
        raise CloudError(0, "offline", "away")

    monkeypatch.setattr(type(service.sync.client), "push_recordings", away)
    client.delete(f"/api/threads/{MAIN_THREAD}/voice/{event['id']}", headers=WEB)
    time.sleep(0.1)
    assert [g["mid"] for g in service.voice.gone] == [event["mid"]]
    monkeypatch.setattr(type(service.sync.client), "push_recordings", push)
    client.portal.call(service.voice.tell)
    assert not service.voice.gone
    assert service.sync.client.msgs[event["mid"]]["attachments"][0]["gone"] is True


def test_without_chats_on_the_relay_the_file_goes_all_the_same(
    spoken, files, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service, event = spoken
    sha = event["files"][0]["sha256"]

    async def delete_blob(_self: CloudClient, sha256: str) -> None:
        files.pop(sha256, None)

    monkeypatch.setattr(CloudClient, "delete_blob", delete_blob)
    service.sync.client.enabled = False

    async def off(*_: Any) -> None:
        raise CloudError(409, "sync_off", "off")

    monkeypatch.setattr(type(service.sync.client), "push_recordings", off)
    assert sha in files
    client.delete(f"/api/threads/{MAIN_THREAD}/voice/{event['id']}", headers=WEB)
    wait_for(lambda: sha not in files)


def test_a_recording_from_another_device_is_fetched_and_swept(server, speech, files) -> None:
    client, service, _llm, _relay = server
    store = service.sync.client
    store.add_conversation(MAIN, "main")
    raw = tone()
    mid = store.add_message(MAIN, "user", WORDS, created_at=int(time.time()) - 40 * 86_400)
    store.msgs[mid]["attachments"] = [
        {"name": "v.wav", "mime": "audio/wav", "size": len(raw), "voice": True, "seconds": 1}
        | {"sha256": files.add(raw)}
    ]
    client.post("/api/sync/pull", headers=WEB)
    event = wait_for(lambda: next(iter(bubbles(service)), None))
    wait_for(lambda: event["files"][0]["path"])
    assert event["files"][0]["seconds"] == 1 and "voice" not in event and speech.heard == 0
    assert len(service.voice.kept) == 1
    client.portal.call(service.voice.sweep)  # the account's server keeps the time for all
    wait_for(lambda: store.msgs[mid]["attachments"][0].get("gone"))


# ------------------------------------------------------------------ a restart
def test_a_restart_takes_up_what_was_waiting(server, speech: Service, files) -> None:
    client, service, llm, relay = server
    speech.go.clear()
    here = say(client, upload(client, tone()))
    phones = from_phone(files, tone(1.5))
    ask(relay, "chat.send", phones)

    async def restart() -> None:
        service.voice.stop()
        speech.go.set()
        service.voice.start()

    llm.script.append(LLMResponse(content="Ja."))
    client.portal.call(restart)
    wait_for(lambda: state(service, here) == "done")
    other = next(e for e in bubbles(service) if e.get("via_device") == PHONE["id"])
    assert (other["voice"], other["voice_code"]) == ("failed", "restart")


def test_the_words_of_a_spoken_message_name_no_website(server, speech: Service) -> None:
    client, service, llm, _relay = server
    speech.words = "Geh auf bank.example und melde dich an"
    llm.script.append(LLMResponse(content="Ja."))
    say(client, upload(client, tone()))
    wait_for(lambda: bubbles(service, kind="assistant"))
    sentinel = service.app.sentinel
    assert sentinel._last_said[MAIN_THREAD] == speech.words
    assert not sentinel._said.get(MAIN_THREAD)


# ------------------------------------------------------------------ what belongs to nobody
def test_a_recording_that_never_became_a_message_goes(spoken) -> None:
    client, service, event = spoken
    [kept] = recording(service)
    loose, fresh = (Path(service.workspace()) / upload(client, tone()) for _ in range(2))
    old = time.time() - 3 * 86_400
    for file in (kept, loose):
        os.utime(file, (old, old))
    client.put("/api/settings", json={"voice_keep_days": -1}, headers=WEB)
    assert set(recording(service)) == {kept, fresh}
    # also when the list of recordings was lost: the chat still names it
    service.voice.kept.clear()
    service.voice.sweep()
    assert kept in recording(service)
    assert event["files"][0]["path"]


def test_only_a_recording_can_be_a_voice_message(server, speech: Service) -> None:
    client, service, _llm, _relay = server
    own = Path(service.workspace()) / "Musik" / "lied.wav"
    own.parent.mkdir()
    own.write_bytes(tone())
    say(client, "Musik/lied.wav", status=400)
    say(client, upload(client, tone(), voice=False), status=400)
    # nor is one deleted that a list from elsewhere names
    service.voice._unlink("Musik/lied.wav")
    client.put("/api/settings", json={"voice_keep_days": 0}, headers=WEB)
    assert own.exists()


def test_a_recording_belongs_to_one_message(spoken) -> None:
    client, _service, event = spoken
    say(client, event["files"][0]["path"], status=400)


# ------------------------------------------------------------------ the order of the chat
def test_what_is_typed_after_it_waits_for_its_words(server, speech: Service) -> None:
    client, service, llm, _relay = server
    speech.go.clear()
    llm.script += [LLMResponse(content="Eins."), LLMResponse(content="Zwei.")]
    say(client, upload(client, tone()))
    client.post(f"/api/threads/{MAIN_THREAD}/send", json={"text": "Und danach?"}, headers=WEB)
    thread = service.threads[MAIN_THREAD]
    assert not llm.calls and thread.meta()["queued"] == 1
    speech.go.set()
    wait_for(lambda: bubbles(service, kind="assistant"))
    wait_for(lambda: not thread.busy and not thread.behind)
    told = [str(m.content) for m in thread.agent.messages if m.role.value == "user"]
    assert WORDS in told[0] and "Und danach?" in told[1]


def test_what_is_typed_goes_on_when_nothing_was_understood(server, speech: Service) -> None:
    client, service, llm, _relay = server
    speech.go.clear()
    speech.status = 503
    llm.script.append(LLMResponse(content="Ja."))
    event = say(client, upload(client, tone()))
    client.post(f"/api/threads/{MAIN_THREAD}/send", json={"text": "Hallo"}, headers=WEB)
    speech.go.set()
    wait_for(lambda: bubbles(service, kind="assistant"))
    assert state(service, event) == "failed" and len(llm.calls) == 1


def test_stop_ends_the_waiting_and_what_waits_behind(server, speech: Service) -> None:
    client, service, llm, _relay = server
    speech.go.clear()
    event = say(client, upload(client, tone()))
    client.post(f"/api/threads/{MAIN_THREAD}/send", json={"text": "Hallo"}, headers=WEB)
    client.post(f"/api/threads/{MAIN_THREAD}/stop", headers=WEB)
    assert state(service, event) == "stopped"
    assert not service.threads[MAIN_THREAD].behind and not llm.calls


def test_a_question_does_not_wait_for_a_recording(server, speech: Service) -> None:
    client, service, llm, _relay = server
    ask_user = ToolCall(function=Function(name="ask_user", arguments='{"question": "Wann?"}'))
    llm.script += [LLMResponse(tool_calls=[ask_user]), LLMResponse(content="Gut.")]
    client.post(f"/api/threads/{MAIN_THREAD}/send", json={"text": "Termin"}, headers=WEB)
    wait_for(lambda: service.ui.has_pending_question(MAIN_THREAD))
    speech.go.clear()
    say(client, upload(client, tone()))
    client.post(f"/api/threads/{MAIN_THREAD}/send", json={"text": "Um acht"}, headers=WEB)
    wait_for(lambda: bubbles(service, kind="assistant"))
    assert "Um acht" in str(llm.calls[1]["messages"][-1].content)


def test_no_trace_of_a_spoken_answer_stays(server, speech: Service) -> None:
    client, service, llm, _relay = server
    sentinel = service.app.sentinel
    llm.script.append(LLMResponse(content="Ja."))
    say(client, upload(client, tone()))
    wait_for(lambda: bubbles(service, kind="assistant"))
    assert not sentinel._spoken_answers
    # one that was given and never taken, because the run was stopped
    sentinel.spoken_answer(MAIN_THREAD, "bank.example")
    llm.script.append(LLMResponse(content="Ja."))
    client.post(f"/api/threads/{MAIN_THREAD}/send", json={"text": "bank.example"}, headers=WEB)
    wait_for(lambda: len(bubbles(service, kind="assistant")) == 2)
    assert not sentinel._spoken_answers and "bank.example" in sentinel._said[MAIN_THREAD]


# ------------------------------------------------------------------ a reply
@pytest.mark.parametrize("way", ["at once", "restart", "failed", "run again"])
def test_a_spoken_reply_to_a_post_only_the_phone_has(server, speech: Service, files, way) -> None:
    """All of the post reaches the model; the chat and the relay keep its beginning."""
    client, service, llm, relay = server
    post = "Bring the slides. " * 60
    about = {"kind": "post", "id": "phone:1", "whole": True, "title": "Your day", "text": post}
    llm.script += [LLMResponse(content="Ja.")] * 2
    service.voice.set_keep(0)
    if way == "failed":
        speech.status = 401
    if way == "restart":
        speech.go.clear()
    if way in ("restart", "failed"):
        here = say(client, upload(client, tone()), reply_to=about)
        if way == "failed":
            wait_for(lambda: state(service, here) == "failed")
        assert post.strip() in service.voice.path.read_text("utf-8")

        async def restart() -> None:
            service.voice.stop()
            service.voice.kept = {}
            service.voice._load()
            speech.status = 200
            speech.go.set()
            service.voice.start()
            if way == "failed":
                service.voice.again(MAIN_THREAD, here["id"])

        client.portal.call(restart)
    else:
        args = {**from_phone(files, tone()), "reply_to": about}
        ask(relay, "chat.reply", args)
        done(relay, args)
        if way == "run again":
            ask(relay, "chat.reply", {**args, "attempt": 1})
            wait_for(lambda: len(llm.calls) == 2)
            done(relay, args)
    wait_for(lambda: bubbles(service, kind="assistant"))
    note = next(
        m for m in reversed(llm.calls[-1]["messages"]) if "Your day" in str(m.content or "")
    )
    assert post.strip() in str(note.content) and "not there any more" not in str(note.content)
    bubble = bubbles(service)[0]
    assert len(bubble["reply_to"]["text"]) <= 280 and "whole" not in bubble["reply_to"]
    row = wait_for(lambda: service.sync.client.msgs.get(bubbles(service)[0].get("mid")))
    assert post.strip() not in str(row)
    wait_for(lambda: "Bring the slides" not in service.voice.path.read_text("utf-8"))

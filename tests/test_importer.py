"""Moving in from another assistant: proposals first, and only what was picked is kept."""

from __future__ import annotations

import base64
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from nanomuse.config import Settings
from nanomuse.importer import MAX_FILE, Note, parts_of, proposal, scrub, select, unpack
from nanomuse.llm import MockLLM
from nanomuse.schema import LLMResponse
from nanomuse.server.api import create_app
from nanomuse.server.service import MuseService


def _zip(files: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


WORKSPACE = {
    "ws/AGENTS.md": "Always answer in JSON.",
    "ws/SOUL.md": "You are a lobster.",
    "ws/USER.md": "- Name: Sam",
    "ws/MEMORY.md": "- Sam is allergic to nuts",
    "ws/memory/interests.md": "- Jazz, confirmed",
    "ws/memory/2026-12-01.md": "raw notes",
    "ws/skills/mail/SKILL.md": "how to read mail",
    "ws/handbook/print.md": "how to print",
    "ws/.git/notes.md": "x",
    "ws/photo.png": "x",
}


def test_a_workspace_is_read_for_the_person_not_for_the_assistant() -> None:
    chosen = select(unpack("ws.zip", _zip(WORKSPACE)))
    assert [n.name for n in chosen.notes] == [
        "ws/USER.md",
        "ws/MEMORY.md",
        "ws/memory/interests.md",
    ]
    assert "ws/memory/2026-12-01.md" in chosen.left_out and "ws/SOUL.md" in chosen.left_out
    # without a curated memory the daily notes are all there is
    daily = select([Note("2026-12-01.md", "a"), Note("2026-12-02.md", "b")])
    assert len(daily.notes) == 2 and not daily.left_out
    # one file on its own is what the person meant, whatever it is called
    assert select([Note("SOUL.md", "a")]).notes


def test_uploads_that_are_no_notes_are_refused() -> None:
    for raw in (b"PK\x03\x04broken", b"\x89PNG\0\0", b"a" * (MAX_FILE + 1)):
        with pytest.raises(ValueError):
            unpack("x", raw)
    assert unpack("a.txt", "Grüße".encode("utf-16"))[0].text == "Grüße"
    big = _zip({"a.md": "x" * (MAX_FILE + 1), "b.md": "fine"})
    assert [n.name for n in unpack("z.zip", big)] == ["b.md"]


def test_credentials_never_reach_the_model_or_the_list() -> None:
    text = scrub(
        "**Router-Passwort:** hunter2 im Keller\nkey sk-abcdefghijklmnopqrstuvwx\n"
        "https://sam:pw123@example.org/x\nLikes tea: yes"
    )
    assert "hunter2" not in text and "sk-abc" not in text and "pw123" not in text
    assert "Likes tea: yes" in text and "Router-Passwort" in text
    assert proposal({"kind": "fact", "text": "key sk-abcdefghijklmnopqrstuvwx"}, "a") is None
    assert proposal({"kind": "order", "text": "x"}, "a") is None


def test_long_notes_are_cut_at_lines_and_keep_their_heading() -> None:
    text = "# Topics\n" + "\n".join(f"- line {i}" for i in range(40)) + "\n" + "y" * 250
    parts = parts_of(Note("a.md", text), size=100)
    assert all(len(p.text) <= 220 for p in parts) and all(
        p.text.startswith("# Topics") for p in parts
    )
    joined = "\n".join(p.text for p in parts)
    assert all(f"- line {i}\n" in joined + "\n" for i in range(40)) and joined.count("y") == 250


ANSWER = [
    {"kind": "fact", "text": "Sam is allergic to nuts", "category": "constraint"},
    {"kind": "fact", "text": "Sam lives in Oslo", "category": "profile"},
    {
        "kind": "interest",
        "text": "Jazz piano",
        "level": 5,
        "confirmed": True,
        "signals": [{"at": "2026-12-01", "kind": "asked", "note": "trio records"}],
    },
    {"kind": "interest", "text": "Football", "level": 1},
    {"kind": "interest", "text": "Night trains", "level": 4},
    {
        "kind": "goal",
        "text": "Refund for the lamp",
        "waiting_for": "the shop",
        "recheck": "2020-01-01",
    },
    {"kind": "nonsense"},
]


def test_the_same_thing_in_other_words_is_one_proposal(settings: Settings) -> None:
    first = [
        {"kind": "fact", "text": "Ana is Sam's sister", "category": "people"},
        {"kind": "fact", "text": "Sam has a sister called Ana", "category": "people"},
        {"kind": "fact", "text": "Sam eats no meat", "category": "preference"},
        {"kind": "fact", "text": "Sam lives in Oslo", "category": "profile"},
    ]
    same = [
        {"keep": "1", "drop": ["2", "1", "99"]},
        {"keep": "k1", "drop": ["3"]},
        {"keep": "k7", "drop": ["4"]},
        {"keep": "77", "drop": ["4"]},
    ]
    svc, client = _client(settings, json.dumps(first), json.dumps(same))
    with client:
        assert svc.app.memory is not None
        svc.app.memory.add("Is a vegetarian", "preference")
        client.post("/api/import", json={"text": "notes"})
        items = _wait(client)["items"]
    assert [(i["text"], i["known"]) for i in items] == [
        ("Ana is Sam's sister", False),
        ("Sam eats no meat", True),
        ("Sam lives in Oslo", False),
    ]


def _wait(client: TestClient) -> dict:
    for _ in range(200):
        state = client.get("/api/import").json()
        if state["status"] != "reading":
            return state
        time.sleep(0.02)
    raise AssertionError("still reading")


def _client(settings: Settings, *replies: str) -> tuple[MuseService, TestClient]:
    settings.server.auth = False
    svc = MuseService(settings, llm=MockLLM([LLMResponse(content=r) for r in replies]))
    return svc, TestClient(create_app(settings, svc))


def test_only_what_the_person_picks_is_taken_over(settings: Settings) -> None:
    svc, client = _client(settings, json.dumps(ANSWER))
    with client:
        assert svc.app.memory is not None and svc.app.interests is not None
        svc.app.memory.add("Sam is allergic to nuts", "constraint")
        before = svc.app.memory.count()
        started = client.post("/api/import", json={"origin": "OpenClaw", "text": "notes"})
        assert started.status_code == 200, started.text
        state = _wait(client)
        assert state["status"] == "ready" and state["origin"] == "OpenClaw"
        items = {i["text"]: i for i in state["items"]}
        assert len(items) == 6
        assert items["Sam is allergic to nuts"]["known"] and not items["Sam lives in Oslo"]["known"]
        assert svc.app.memory.count() == before and not svc.app.goals.list()  # nothing yet

        # a restart keeps the list
        assert svc.imports is not None
        again = type(svc.imports)(
            svc.imports.path, svc.app.memory, svc.app.interests, svc.app.goals, svc.app.docs
        )
        assert again.view()["items"] == state["items"]

        keep = [i["id"] for text, i in items.items() if text != "Sam lives in Oslo"]
        done = client.post("/api/import/apply", json={"ids": keep})
        assert done.json() == {"fact": 1, "interest": 3, "goal": 1}
        assert client.get("/api/import").json() == {"status": "none"}
        assert client.post("/api/import/apply", json={"ids": keep}).status_code == 409

        assert not any("Oslo" in m.content for m in svc.app.memory.all())
        ranked = {i.item.content: i for i in svc.app.interests.ranked()}
        assert ranked["Jazz piano"].level == 5 and ranked["Jazz piano"].chosen
        assert {s.note for s in ranked["Jazz piano"].signals} == {
            "trio records",
            "brought along from OpenClaw",
        }
        assert ranked["Football"].level == 1
        assert ranked["Night trains"].level == 3 and not ranked["Night trains"].chosen
        goal = svc.app.goals.list()[0]
        assert goal.waiting_for == "the shop" and goal.held
        shared = svc.app.docs.read("memory")
        assert "Not interested in: Football" in shared and "Interest: Jazz piano" in shared


def test_a_silent_model_and_an_empty_upload_are_said_plainly(settings: Settings) -> None:
    svc, client = _client(settings)
    with client:
        assert client.post("/api/import", json={"text": "  "}).status_code == 400
        assert client.post("/api/import", content=b"{").status_code == 400
        data = base64.b64encode(_zip({"photo.png": "x"})).decode()
        empty = client.post("/api/import", json={"files": [{"name": "a.zip", "data": data}]})
        assert empty.status_code == 400

        async def broken(*_: object, **__: object) -> None:
            raise RuntimeError("down")

        svc.background_llm().ask_complete = broken  # type: ignore[method-assign, assignment]
        client.post("/api/import", json={"text": "notes"})
        assert _wait(client)["status"] == "failed"
        assert client.delete("/api/import").json() == {"ok": True}
        assert client.get("/api/import").json() == {"status": "none"}

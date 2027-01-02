"""What the server asks the iPhone: fetched by the phone and sealed, also while Puck is closed."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_phone_data import FakeHub
from test_phone_events import WHERE, event, svc, tell  # noqa: F401

from nanomuse.cloud import CloudError
from nanomuse.hub.client import HubError
from nanomuse.phone_questions import ALONE_PER_HOUR, PhoneQuestions
from nanomuse.sentinel.gate import _current_task
from nanomuse.server.service import MuseService
from nanomuse.tools.phone_data import PhoneData

OPEN = {
    "id": "i1",
    "name": "iPhone",
    "kind": "phone",
    "online": True,
    "actions": ["info", "phone.tool", "phone.look"],
}
CLOSED = {**OPEN, "online": False}


class Phone:
    """Stands in for the app: fetches what waits and answers it."""

    def __init__(self, questions: PhoneQuestions, output: str = '{"lat": 1.0}', told: int = 1):
        self.questions, self.output, self.told = questions, output, told
        self.asked: list[dict[str, Any]] = []
        self.looks = 0

    async def look(self, *_: Any, **__: Any) -> int:
        self.looks += 1
        for one in self.questions.waiting("i1") if self.told else []:
            self.asked.append(one)
            if self.output:
                body = {"id": one["id"], "ok": True, "output": self.output}
                self.questions.answered([body])
        return self.told


def tool(tmp_path: Path, device: dict[str, Any], **phone: Any) -> tuple[PhoneData, Phone]:
    questions = PhoneQuestions()
    there = Phone(questions, **phone)
    questions.wake = there.look
    return PhoneData(hub=FakeHub(device), workspace=tmp_path, questions=questions), there


@pytest.fixture
def by_person() -> Any:
    token = _current_task.set(SimpleNamespace(run="person", id="t", conversation_id="c"))  # type: ignore[arg-type]
    yield
    _current_task.reset(token)


@pytest.fixture(autouse=True)
def soon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PhoneQuestions.ask, "__defaults__", (0.05,))


async def test_where_the_person_is_never_goes_open_past_the_relay(tmp_path: Path) -> None:
    data, there = tool(tmp_path, OPEN)
    sent: list[tuple[str, Any]] = []

    async def call(_id: str, action: str, args: Any, timeout: float = 0) -> Any:
        sent.append((action, args))
        await there.look()
        return {"ok": True}

    data.hub.call = call
    result = await data.execute(area="location", command="remember --name Gym")
    assert "lat" in result.output and there.asked[0]["args"] == ["remember", "--name", "Gym"]
    assert sent == [("phone.look", {})]


async def test_an_older_app_is_asked_as_before(tmp_path: Path) -> None:
    data, there = tool(tmp_path, {**OPEN, "actions": ["phone.tool"]})
    await data.execute(area="location", command="current")
    assert data.hub.calls[0]["area"] == "location" and not there.looks


async def test_a_closed_phone_is_woken_and_answers(tmp_path: Path, by_person: None) -> None:
    data, there = tool(tmp_path, CLOSED, output='{"steps": 4000}')
    assert "4000" in (await data.execute(area="health", command="steps --days 1")).output
    # what changes something, and what iOS keeps from a closed app, waits for the open one
    for area, command in (("calendar", "create --title x"), ("photos", "list"), ("clipboard", "")):
        assert "phone_closed" in (await data.execute(area=area, command=command)).error
    assert there.looks == 1


@pytest.mark.parametrize("code", ("timeout", "device_offline"))
async def test_a_phone_just_locked_is_woken(tmp_path: Path, by_person: None, code: str) -> None:
    """The relay still takes it for connected, but iOS has put the app to sleep."""
    data, there = tool(tmp_path, OPEN)
    sent: list[str] = []

    async def call(_id: str, action: str, args: Any, timeout: float = 0) -> Any:
        assert timeout < 10 or action == "phone.tool"
        sent.append(action)
        if action == "phone.look":
            raise HubError(code, "no answer")
        return {"ok": True, "output": "open"}

    data.hub.call = call
    for area, command in (("location", "current"), ("health", "steps --days 1")):
        assert "lat" in (await data.execute(area=area, command=command)).output
    assert there.looks == 2 and sent == ["phone.look"] * 2
    # what changes something, or needs Puck open, is asked once and not tried before
    for area, command in (("calendar", "create --title x"), ("photos", "list")):
        assert "open" in (await data.execute(area=area, command=command)).output
    assert there.looks == 2 and sent[2:] == ["phone.tool"] * 2


async def test_an_open_phone_has_time_to_ask_for_permission(tmp_path: Path) -> None:
    data, there = tool(tmp_path, OPEN)
    sent: list[tuple[str, float]] = []

    async def call(_id: str, action: str, args: Any, timeout: float = 0) -> Any:
        sent.append((action, timeout))
        return {"ok": True, "output": "open"}

    data.hub.call = call
    assert "open" in (await data.execute(area="health", command="steps --days 1")).output
    assert [a for a, _ in sent] == ["phone.look", "phone.tool"] and sent[1][1] > 100
    assert not there.looks


async def test_by_itself_it_wakes_the_phone_twice_an_hour(tmp_path: Path) -> None:
    data, there = tool(tmp_path, CLOSED)
    for _ in range(ALONE_PER_HOUR):
        assert (await data.execute(area="location", command="current")).error is None
    refused = await data.execute(area="location", command="current")
    assert "twice in the last hour" in refused.error and there.looks == ALONE_PER_HOUR
    token = _current_task.set(SimpleNamespace(run="person", id="t", conversation_id="c"))  # type: ignore[arg-type]
    try:
        assert (await data.execute(area="location", command="current")).error is None
    finally:
        _current_task.reset(token)


async def test_without_an_answer_it_names_what_it_knew_last(
    svc: MuseService,  # noqa: F811
    tmp_path: Path,
    by_person: None,  # noqa: F811
) -> None:
    tell(svc, event(source=WHERE, kind="arrive", place="Gym", ago=3600))
    data, there = tool(tmp_path, CLOSED, output="")
    data.events = svc.app.phone_events
    said = (await data.execute(area="location", command="current")).error
    assert "Last known" in said and "Gym" in said and "iOS decides" in said
    assert not there.questions.waiting("i1")  # nothing is left over for later
    there.told = 0
    said = (await data.execute(area="location", command="current")).error
    assert "notifications from Puck are off" in said


async def test_question_and_answer_are_sealed(svc: MuseService) -> None:  # noqa: F811
    questions = svc.app.phone_questions
    look = asyncio.Event()

    async def told() -> None:
        look.set()

    asking = asyncio.create_task(questions.ask("location", ["current"], "i1", told, 5))
    await look.wait()
    assert tell(svc, call="questions") == {"questions": []}  # for another phone
    (one,) = tell(svc, call="questions", device_id="i1")["questions"]
    assert one["area"] == "location" and one["args"] == ["current"]
    body = {"id": one["id"], "ok": True, "output": "here"}
    assert tell(svc, call="answers", answers=[{"id": "other"}, body]) == {"taken": 1}
    assert (await asking or {})["output"] == "here"
    assert tell(svc, call="answers", answers=[body]) == {"taken": 0}


@pytest.mark.parametrize(("view", "told"), [({"look": True}, 1), ({}, 0), (None, 0)])
async def test_only_a_relay_that_can_is_asked_to_wake(
    svc: MuseService,  # noqa: F811
    view: Any,
    told: int,
    monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    sent: list[Any] = []

    class Cloud:
        api_key = ""

        async def push_view(self) -> Any:
            if view is None:
                raise CloudError(502, "upstream", "gone")
            return view

        async def push_send(self, payload: Any) -> Any:
            sent.append(payload)
            return {"sent": 1, "phones": 1}

    monkeypatch.setattr(type(svc.hub), "signed_in", property(lambda _s: True))
    monkeypatch.setattr(svc.hub, "_key", lambda: "k")
    monkeypatch.setattr(svc.hub, "cloud", Cloud())
    assert await svc.app.phone_questions.wake() == told  # type: ignore[misc]
    assert sent == ([{"kind": "look"}] if told else [])


def test_the_hour_passes() -> None:
    questions = PhoneQuestions()
    assert [questions.allowed(False) for _ in range(3)] == [True, True, False]
    questions._alone = [t - 3601 for t in questions._alone]
    assert questions.allowed(False)

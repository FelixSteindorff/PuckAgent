"""``phone_data``: one thing of the iPhone's at a time (docs/hub.md, ``phone.tool``)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse.hub.client import HubError
from nanomuse.schema import RiskLevel
from nanomuse.tools.phone_data import PhoneData

IPHONE = {
    "id": "i1",
    "name": "iPhone",
    "kind": "phone",
    "online": True,
    "actions": ["info", "phone.tool"],
}


class FakeHub:
    def __init__(self, *devices: dict[str, Any], answer: Any = None):
        connected = asyncio.Event()
        connected.set()
        self.client = SimpleNamespace(connected=connected)
        self.devices, self.answer = devices, answer or {"ok": True, "output": "{}"}
        self.calls: list[dict[str, Any]] = []

    def others(self) -> list[dict[str, Any]]:
        return list(self.devices)

    def find(self, query: str) -> dict[str, Any] | None:
        return next((d for d in self.devices if d["name"] == query), None)

    async def call(self, _id: str, action: str, args: Any, timeout: float = 0) -> Any:
        assert action == "phone.tool"
        self.calls.append(args)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def tool(tmp_path: Path, *devices: dict[str, Any], answer: Any = None) -> PhoneData:
    return PhoneData(hub=FakeHub(*devices, answer=answer), workspace=tmp_path)


@pytest.mark.parametrize(
    ("area", "command", "risk", "private"),
    [
        ("photos", "list --days 3", RiskLevel.SAFE, True),
        ("photos", "delete --ids a", RiskLevel.SENSITIVE, True),
        ("photos", "--limit 1 delete --ids a", RiskLevel.SENSITIVE, True),
        ("photos", "--help", RiskLevel.SAFE, False),
        ("location", "", RiskLevel.SAFE, True),
        ("weather", "", RiskLevel.SAFE, False),
        ("health", "log --type water --value 1", RiskLevel.MODERATE, True),
        ("homekit", "list", RiskLevel.SAFE, True),
        ("homekit", "set --name Door --characteristic lock --value 0", RiskLevel.SENSITIVE, True),
        ("calendar", "delete --id 1", RiskLevel.SENSITIVE, True),
        ("alarm", "cancel --all", RiskLevel.SENSITIVE, True),
    ],
)
def test_risk_is_honest(
    tmp_path: Path, area: str, command: str, risk: RiskLevel, private: bool
) -> None:
    a = tool(tmp_path).assess({"area": area, "command": command})
    assert a.risk == risk and a.reads_private_data is private


async def test_a_picture_comes_back_to_be_looked_at(tmp_path: Path) -> None:
    picture = {
        "name": "../IMG 1.jpg",
        "mime": "image/jpeg",
        "data": base64.b64encode(b"p").decode(),
    }
    t = tool(tmp_path, IPHONE, answer={"ok": True, "output": '{"id": 1}', "files": [picture]})
    r = await t.execute(area="photos", command="export --id 'a b' --size medium")
    assert t.hub.calls == [
        {"area": "photos", "args": ["export", "--id", "a b", "--size", "medium"]}
    ]
    assert r.ok and "from-devices/iPhone/IMG_1.jpg" in r.output
    assert Path(r.images[0]).read_bytes() == b"p"
    assert Path(r.images[0]).is_relative_to(tmp_path / "from-devices")


async def test_where_the_phone_is_reaches_the_weather(tmp_path: Path) -> None:
    said: list[str] = []
    t = tool(tmp_path, IPHONE, answer={"ok": True, "output": '{"data": {}}'})
    t.on_location = said.append
    await t.execute(area="location", command="current")
    assert said == ['{"data": {}}']
    # a look-up of some other place is not where the person is
    await t.execute(area="location", command="geocode --lat 1 --lng 2")
    await t.execute(area="weather", command="current")
    t.hub.answer = {"ok": False, "error": "denied"}
    await t.execute(area="location", command="current")
    assert len(said) == 1


@pytest.mark.parametrize("device", [None, {**IPHONE, "online": False}])
async def test_a_closed_puck_is_said_plainly(tmp_path: Path, device: Any) -> None:
    r = await tool(tmp_path, *([device] if device else [])).execute(
        area="location", command="current"
    )
    assert not r.ok and "Puck is closed on the iPhone" in r.error


async def test_closed_while_it_was_asked(tmp_path: Path) -> None:
    gone = HubError("device_offline", "gone")
    r = await tool(tmp_path, IPHONE, answer=gone).execute(area="homekit", command="list")
    assert not r.ok and "closed there before it answered" in r.error


async def test_an_older_phone_and_two_phones(tmp_path: Path) -> None:
    old = {**IPHONE, "actions": ["info"]}
    r = await tool(tmp_path, old).execute(area="photos", command="list")
    assert "older version" in r.error
    two = tool(tmp_path, IPHONE, {**IPHONE, "id": "i2", "name": "Second"})
    assert "name one" in (await two.execute(area="photos", command="list")).error
    assert (await two.execute(area="photos", command="list", device="Second")).ok


async def test_a_refusal_and_a_file_for_the_library(tmp_path: Path) -> None:
    r = await tool(tmp_path, IPHONE, answer={"ok": False, "error": "not allowed"}).execute(
        area="health", command="steps"
    )
    assert not r.ok and "not allowed" in r.error
    (tmp_path / "a.png").write_bytes(b"x")
    t = tool(tmp_path, IPHONE)
    assert (await t.execute(area="photos", command="import", file="a.png")).ok
    assert t.hub.calls[0]["file"]["name"] == "a.png"
    assert not (await t.execute(area="photos", command="import", file="../b")).ok
    assert not (await t.execute(area="photos", command="list", file="a.png")).ok

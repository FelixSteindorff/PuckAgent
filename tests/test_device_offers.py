"""A device tool whose device does not offer the step answers at once, and nobody is asked."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse.config import SentinelSettings
from nanomuse.hub.helpers import not_offered
from nanomuse.schema import Function, ToolCall
from nanomuse.sentinel import AuditLog, Sentinel
from nanomuse.tools.devices import device_tools
from nanomuse.ui import ApprovalDecision, HeadlessUI

IPHONE = ["info", "open", "notify", "phone.tool", "approve.any"]
EVERY = ["info", "shell", "files", "file.get", "file.put", "open", "screen", "notify", "task"]
CALLS: dict[str, dict[str, Any]] = {
    "device_shell": {"command": "rm -rf notes"},
    "device_files": {"path": "Downloads"},
    "device_get": {"path": "Downloads/bill.pdf"},
    "device_put": {"local_path": "a.txt", "remote_path": "a.txt", "force": True},
    "device_screen": {},
    "delegate": {"task": "find the bill"},
}


class Hub:
    """The devices of an account, and what reached them."""

    device_name = "server"

    def __init__(self, actions: list[str] | None, online: bool = True) -> None:
        self.it = {"id": "x", "name": "Kim's", "kind": "phone", "online": online}
        if actions is not None:
            self.it["actions"] = actions
        self.called: list[str] = []

    def find(self, query: str) -> dict[str, Any] | None:
        return self.it if query == "Kim's" else None

    def others(self) -> list[dict[str, Any]]:
        return [self.it]

    async def call(self, to: str, action: str, args: Any, **more: Any) -> dict[str, Any]:
        self.called.append(action)
        return {"ok": True}


class Asked(HeadlessUI):
    def __init__(self) -> None:
        super().__init__(approve=True)
        self.cards: list[str] = []

    async def ask_approval(self, request: Any) -> ApprovalDecision:
        self.cards.append(request.tool)
        return await super().ask_approval(request)


async def run(hub: Hub, tmp_path: Path, name: str, device: str = "Kim's") -> SimpleNamespace:
    (tmp_path / "a.txt").write_text("hello")
    ui = Asked()
    gate = Sentinel(SentinelSettings(mode="strict"), AuditLog(tmp_path / "audit.jsonl"), ui)
    tool = next(t for t in device_tools(hub, ui, tmp_path) if t.name == name)  # type: ignore[arg-type]
    words = json.dumps({"device": device, **CALLS[name]})
    call = ToolCall(function=Function(name=name, arguments=words))
    return SimpleNamespace(result=await gate.guard(call, tool), cards=ui.cards)


@pytest.mark.parametrize("name", CALLS)
async def test_what_an_iphone_does_not_offer_is_not_asked_about(name: str, tmp_path: Path) -> None:
    hub = Hub(IPHONE)
    done = await run(hub, tmp_path, name)
    assert not done.result.ok and done.cards == [] and hub.called == []
    said = done.result.for_model()
    assert "Kim's does not offer this" in said
    assert "phone_data, device_open, device_notify." in said


@pytest.mark.parametrize("actions", [EVERY, [], None], ids=["offered", "empty", "older"])
@pytest.mark.parametrize("name", ["device_shell", "device_files", "device_get", "device_put"])
async def test_what_it_offers_is_asked_about_as_before(
    name: str, actions: list[str] | None, tmp_path: Path
) -> None:
    hub = Hub(actions)
    done = await run(hub, tmp_path, name)
    assert done.cards == [name] and len(hub.called) == 1


async def test_offline_and_unknown_are_told_of_as_before(tmp_path: Path) -> None:
    away = await run(Hub(IPHONE, online=False), tmp_path, "device_files")
    assert "offline right now" in away.result.for_model() and away.cards == ["device_files"]
    nobody = await run(Hub(IPHONE), tmp_path, "device_files", device="Nobody's")
    assert "no device matches" in nobody.result.for_model() and nobody.cards == ["device_files"]


def test_a_helper_keeps_its_own_words() -> None:
    helper = {"name": "Desk", "kind": "computer", "actions": ["shell", "files", "level"]}
    assert not_offered(helper, "shell") == ""
    assert not_offered(helper, "task").startswith("no Puck runs on Desk")
    assert not_offered(helper, "screen").endswith("device_shell, device_files.")

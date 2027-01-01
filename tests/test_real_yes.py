"""A step is allowed by a real yes, never by a text that looks like one."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.server import create_app
from nanomuse.server.service import MuseService


@pytest.mark.parametrize("said", ["false", "true", "yes", 1, [True], None, True])
def test_only_a_real_yes_allows_a_step(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, said: Any
) -> None:
    settings.server.token = "secret-token"
    svc = MuseService(settings, MockLLM([]))
    heard: list[bool] = []

    def decide(_card: str, approved: bool, *_: Any, **__: Any) -> bool:
        heard.append(approved)
        return True

    monkeypatch.setattr(svc, "decide", decide)
    yes = said is True
    with TestClient(create_app(settings, service=svc)) as client:
        bearer = {"Authorization": "Bearer secret-token"}
        r = client.post("/api/approvals/ap-1", json={"approved": said}, headers=bearer)
        assert (r.status_code, heard) == ((200, [True]) if yes else (422, []))
        heard.clear()
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"kind": "auth", "token": "secret-token"})
            ws.send_json({"kind": "approval", "id": "ap-1", "approved": said})
            ws.send_json({"kind": "ping"})
            while ws.receive_json().get("kind") != "pong":
                pass
    assert heard == [yes]

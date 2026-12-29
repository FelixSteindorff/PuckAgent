"""One choice of model for the chat and the background, with the config file's as the stand-in."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from nanomuse.config import LLMSettings, Settings
from nanomuse.server import create_app
from nanomuse.server.service import MuseService

LOCAL = "http://192.0.2.5:8000/v1"
GATE = "https://gateway.example/v1"


class Upstream:
    """Every model host at once: which one was asked for what, and how it answers."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, str, dict[str, Any]]] = []
        self.status: dict[str, int] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        host = request.url.host
        self.asked.append((host, body["model"], request.headers.get("authorization", ""), body))
        status = self.status.get(host, 200)
        if status == 0:
            raise httpx.ConnectError("no route")
        if status >= 400:
            return httpx.Response(status, json={"error": {"message": "limit reached"}})
        return httpx.Response(200, json={"model": body["model"], "choices": []})


@pytest.fixture()
def world(settings: Settings) -> tuple[MuseService, Upstream, TestClient]:
    settings.server.token = "secret-token"
    settings.server.share_url = "http://192.0.2.7:8787"
    settings.llm = LLMSettings(
        model="qwen", base_url=LOCAL, api_key="k-local", extra_body={"think": False}
    )
    settings.file_llm = settings.llm.model_copy(deep=True)
    svc = MuseService(settings)
    svc.app.vault.set("ENDPOINT_EP_1_API_KEY", "k-gate")
    svc.connections.endpoints._write(
        [
            {
                "id": "ep-1",
                "label": "Gate",
                "base_url": GATE,
                "api_key": "{{vault:ENDPOINT_EP_1_API_KEY}}",
                "models": ["big", "small"],
            }
        ]
    )
    upstream = Upstream()
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    client = TestClient(create_app(settings, svc))
    return svc, upstream, client


def _ask(svc: MuseService, client: TestClient, model: str) -> Any:
    return client.post(
        "/models/v1/chat/completions",
        json={"model": model, "messages": []},
        headers={"Authorization": f"Bearer {svc.roles.key()}"},
    )


def _choose(client: TestClient, role: str, source: str = "", model: str = "") -> Any:
    return client.put(
        "/api/models/roles",
        json={"role": role, "source": source, "model": model},
        headers={"Authorization": "Bearer secret-token"},
    )


def test_unchosen_roles_and_plain_ids_go_to_the_files_model(world: Any) -> None:
    svc, upstream, client = world
    for name in ("chat", "background", "qwen"):
        assert _ask(svc, client, name).json()["model"] == "qwen"
    assert upstream.asked[0][2] == "Bearer k-local"
    assert upstream.asked[0][3]["think"] is False


def test_each_role_has_its_own_model(world: Any) -> None:
    svc, upstream, client = world
    view = _choose(client, "chat", "ep-1", "big").json()
    assert view["roles"]["chat"]["answers"] == "big"
    assert view["roles"]["background"]["answers"] == "qwen"
    _choose(client, "background", "ep-1", "small")
    assert _ask(svc, client, "chat").json()["model"] == "big"
    assert _ask(svc, client, "background").json()["model"] == "small"
    assert _ask(svc, client, "qwen").json()["model"] == "qwen"
    host, _model, auth, body = upstream.asked[0]
    assert (host, auth) == ("gateway.example", "Bearer k-gate") and "think" not in body
    # back to the file's model, in the running settings too
    view = _choose(client, "chat").json()
    assert view["roles"]["chat"]["chosen"] is False
    assert (svc.settings.llm.model, svc.settings.llm.base_url) == ("qwen", LOCAL)
    assert "llm" not in svc.connections.data


@pytest.mark.parametrize("status", [429, 401, 503, 0])
def test_the_stand_in_answers_and_the_other_rests(world: Any, status: int) -> None:
    svc, upstream, client = world
    _choose(client, "chat", "ep-1", "big")
    upstream.status["gateway.example"] = status
    assert _ask(svc, client, "chat").json()["model"] == "qwen"
    assert _ask(svc, client, "chat").json()["model"] == "qwen"
    assert [a[0] for a in upstream.asked].count("gateway.example") == 1
    role = svc.roles.view()["roles"]["chat"]
    assert role["model"] == "big" and role["answers"] == "qwen" and role["failed"]


def test_one_bad_request_puts_nothing_to_rest(world: Any) -> None:
    svc, upstream, client = world
    _choose(client, "chat", "ep-1", "big")
    upstream.status["gateway.example"] = 400
    assert _ask(svc, client, "chat").json()["model"] == "qwen"
    upstream.status.clear()
    assert _ask(svc, client, "chat").json()["model"] == "big"


def test_the_last_error_is_passed_on(world: Any) -> None:
    svc, upstream, client = world
    upstream.status["192.0.2.5"] = 400
    answer = _ask(svc, client, "chat")
    assert answer.status_code == 400 and "limit" in answer.text


def test_the_runtimes_own_clients_follow(world: Any) -> None:
    svc, _upstream, client = world
    assert svc.background_llm() is not svc.app.llm
    _choose(client, "chat", "ep-1", "big")
    chat = svc.roles.route("chat")
    assert chat.base_url == "http://127.0.0.1:8787/models/v1" and chat.model == "chat"
    assert svc.roles.route("background").model == "qwen"
    _choose(client, "background", "ep-1", "small")
    assert svc.roles.route("background").model == "background"


def test_the_devices_read_and_change_it_with_the_gateways_key(world: Any) -> None:
    svc, _upstream, client = world
    key = {"Authorization": f"Bearer {svc.roles.key()}"}
    body = {"role": "background", "source": "ep-1", "model": "small"}
    assert client.put("/models/v1/roles", json=body).status_code == 401
    view = client.put("/models/v1/roles", json=body, headers=key).json()
    assert view["roles"]["background"]["source"] == "ep-1"
    assert client.get("/models/v1/roles", headers=key).json() == view
    body["model"] = "huge"
    answer = client.put("/models/v1/roles", json=body, headers=key)
    assert answer.status_code == 400 and "huge" in answer.json()["error"]["message"]


def test_what_cannot_be_chosen_and_who_may_ask(world: Any) -> None:
    svc, _upstream, client = world
    assert _choose(client, "chat", "ep-1", "huge").status_code == 400
    assert _choose(client, "chat", "ep-9", "big").status_code == 400
    assert _choose(client, "chat", "chatgpt", "gpt").status_code == 400  # not signed in
    assert _choose(client, "other").status_code == 400
    assert client.post("/models/v1/chat/completions", json={}).status_code == 401
    key = {"Authorization": f"Bearer {svc.roles.key()}"}
    assert client.get("/api/state", headers=key).status_code == 401
    assert client.get("/models/v1/models", headers=key).status_code == 200
    svc.settings.server.share_url = ""
    assert client.get("/models/v1/models", headers=key).status_code == 404
    # a removed endpoint: the stand-in, not an error
    svc.connections.data["background_model"] = {"source": "ep-gone", "model": "x"}
    assert svc.roles.chosen("background") is None


def test_a_routine_runs_on_the_background_model_and_the_chat_does_not(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    from nanomuse.llm import MockLLM
    from nanomuse.schema import LLMResponse

    def _says(text: str) -> LLMResponse:
        return LLMResponse(content=text)

    chat, background = (
        MockLLM([_says("from the chat model")]),
        MockLLM([_says("from the background")]),
    )
    settings.server.token = "secret-token"
    svc = MuseService(settings, llm=chat)
    monkeypatch.setattr(svc, "background_llm", lambda: background)
    svc._background_llm = background
    with TestClient(create_app(settings, svc)) as client:
        client.headers["Authorization"] = "Bearer secret-token"

        def said(thread: str) -> str:
            for _ in range(100):
                events = client.get(f"/api/threads/{thread}/events").json()
                events = events if isinstance(events, list) else events["events"]
                texts = [e.get("text", "") for e in events if e.get("type") == "assistant"]
                if texts:
                    return str(texts[-1])
                time.sleep(0.05)
            return ""

        first = client.post("/api/threads", json={"title": "a"}).json()["id"]
        client.post(f"/api/threads/{first}/send", json={"text": "hello"})
        assert said(first) == "from the chat model"
        second = client.post("/api/threads", json={"title": "b"}).json()["id"]
        client.portal.call(  # type: ignore[union-attr]
            lambda: _send(svc, second, "look around", "Routine")
        )
        assert said(second) == "from the background"


async def _send(svc: MuseService, thread: str, text: str, label: str) -> None:
    out = svc.send(thread, text, source="reminder", label=label)
    if hasattr(out, "__await__"):
        await out

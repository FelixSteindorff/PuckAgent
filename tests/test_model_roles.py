"""One choice of model for the chat and the background, with the config file's as the stand-in."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from nanomuse.config import CHATGPT_PROVIDER, LLMSettings, Settings
from nanomuse.llm import session as llm_session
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


def _ask_with_key(svc: MuseService, client: TestClient) -> None:
    client.post(
        "/models/v1/chat/completions",
        json={"model": "chat", "messages": [], "prompt_cache_key": "k-1"},
        headers={"Authorization": f"Bearer {svc.roles.key()}"},
    )


def test_the_conversations_key_goes_to_those_who_use_it_and_to_nobody_else(world: Any) -> None:
    svc, upstream, client = world
    openai = LLMSettings(model="o", base_url="https://api.openai.com/v1", api_key="k")
    chatgpt = LLMSettings(provider=CHATGPT_PROVIDER, model="c")
    own = openai.model_copy(update={"extra_body": {"prompt_cache_key": "mine"}})
    gate = LLMSettings(model="g", base_url=GATE, api_key="k")
    chosen = gate.model_copy(update={"extra_body": {"prompt_cache_key": "mine"}})
    slots = [openai, chatgpt, own, gate, chosen, svc.settings.file_llm]
    for slot in slots:
        svc.roles._targets = lambda _asked, slot=slot: [svc.roles._target(slot)]
        _ask_with_key(svc, client)
    keys = [body.get("prompt_cache_key") for *_, body in upstream.asked]
    assert keys == ["k-1", "k-1", "mine", None, "mine", None]


def test_a_chat_of_a_device_that_sends_no_key_gets_one_that_stays(world: Any) -> None:
    svc, upstream, client = world
    slot = LLMSettings(provider=CHATGPT_PROVIDER, model="c")
    svc.roles._targets = lambda _asked: [svc.roles._target(slot)]

    def ask(user: str, *said: str) -> str:
        roles = ("user", "assistant", "user")
        messages = [{"role": r, "content": t} for r, t in zip(roles, said, strict=False)]
        client.post(
            "/models/v1/chat/completions",
            json={
                "model": "chat",
                "user": user,
                "messages": [{"role": "system", "content": str(len(said))}, *messages],
            },
            headers={"Authorization": f"Bearer {svc.roles.key()}"},
        )
        return str(upstream.asked[-1][-1]["prompt_cache_key"])

    first = ask("a", "Plan my trip")
    assert first == ask("a", "Plan my trip", "Where to?", "Rome")
    assert len({first, ask("a", "Another chat"), ask("b", "Plan my trip")}) == 3
    assert "trip" not in first


def test_the_stand_in_does_not_get_the_key_of_the_first_one(world: Any) -> None:
    svc, upstream, client = world
    first = LLMSettings(model="o", base_url="https://api.openai.com/v1", api_key="k")
    both = [svc.roles._target(first), svc.roles._target(svc.settings.file_llm)]
    svc.roles._targets = lambda _asked: both
    upstream.status["api.openai.com"] = 503
    _ask_with_key(svc, client)
    assert [body.get("prompt_cache_key") for *_, body in upstream.asked] == ["k-1", None]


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


# ---------------------------------------------------------------------- how long the chat thinks


def _at(svc: MuseService, address: str, models: list[str], about: Any = None) -> None:
    row = {"id": "ep-1", "label": "Gate", "base_url": address, "models": models}
    row["api_key"] = "{{vault:ENDPOINT_EP_1_API_KEY}}"
    svc.connections.endpoints._write([{**row, "about": about or {}}])


@pytest.mark.parametrize(
    ("address", "model", "about", "levels", "sent"),
    [
        (
            "https://api.moonshot.ai/v1",
            "kimi-k3",
            [],
            ["low", "high", "max"],
            {"reasoning_effort": "high"},
        ),
        (
            "https://api.deepseek.com/v1",
            "deepseek-flash",
            [],
            ["low", "high", "max"],
            {"reasoning_effort": "high", "thinking": {"type": "enabled"}},
        ),
        (
            "https://openrouter.ai/api/v1",
            "some/model",
            ["talk", "think:high", "think:low"],
            ["low", "high"],
            {"reasoning": {"effort": "high"}},
        ),
        # a server at home that runs a model known to take levels
        (
            "http://10.0.0.5:11434/v1",
            "gpt-oss:20b",
            [],
            ["low", "medium", "high"],
            {"reasoning_effort": "high"},
        ),
    ],
)
def test_the_level_goes_out_as_the_provider_wants_it(
    world: Any, address: str, model: str, about: list[str], levels: list[str], sent: Any
) -> None:
    svc, upstream, client = world
    _at(svc, address, [model], {model: about})
    _choose(client, "chat", "ep-1", model)
    assert svc.roles.effort()["levels"] == levels
    _ask(svc, client, "chat")
    assert not set(sent) & set(upstream.asked[-1][3])  # automatic sends nothing
    svc.roles.choose_effort("high")
    _ask(svc, client, "chat")
    body = upstream.asked[-1][3]
    assert {k: body.get(k) for k in sent} == sent
    # the background keeps its own way
    _choose(client, "background", "ep-1", model)
    _ask(svc, client, "background")
    assert not set(sent) & set(upstream.asked[-1][3])


@pytest.mark.parametrize(
    ("address", "model"),
    [
        (GATE, "gpt-oss"),  # nobody says what this place takes
        ("https://api.anthropic.com/v1", "claude-sonnet-5-5"),  # its address ignores the field
        ("https://api.moonshot.ai/v1", "kimi-k2.6"),
    ],
)
def test_no_levels_where_none_can_be_sent(world: Any, address: str, model: str) -> None:
    svc, _upstream, client = world
    _at(svc, address, [model])
    _choose(client, "chat", "ep-1", model)
    assert svc.roles.effort() == {"levels": [], "chosen": "", "automatic": ""}
    with pytest.raises(ValueError):
        svc.roles.choose_effort("high")


def test_a_level_the_next_model_lacks_is_forgotten(world: Any) -> None:
    svc, upstream, client = world
    _at(svc, "https://api.moonshot.ai/v1", ["kimi-k3", "kimi-k3.2-flash", "kimi-k2.6"])
    _choose(client, "chat", "ep-1", "kimi-k3.2-flash")
    svc.roles.choose_effort("high")
    _choose(client, "chat", "ep-1", "kimi-k3")
    assert svc.roles.effort()["chosen"] == "high"
    _choose(client, "chat", "ep-1", "kimi-k2.6")
    assert "chat_effort" not in svc.connections.data
    _choose(client, "chat", "ep-1", "kimi-k3")
    assert svc.roles.effort()["chosen"] == ""
    # and the stand-in is asked as ever
    svc.roles.choose_effort("max")
    upstream.status["api.moonshot.ai"] = 503
    assert _ask(svc, client, "chat").json()["model"] == "qwen"
    assert "reasoning_effort" not in upstream.asked[-1][3]


# ---------------------------------------------------------------------- what a provider wants


def _talk(svc: MuseService, client: TestClient) -> Any:
    messages = [{"role": "assistant", "content": "", "reasoning_content": "hm"}]
    return client.post(
        "/models/v1/chat/completions",
        json={"model": "chat", "messages": messages, "temperature": 0.3, "max_tokens": 9},
        headers={"Authorization": f"Bearer {svc.roles.key()}"},
    )


def test_claude_gets_no_temperature_and_kimi_its_thoughts(world: Any) -> None:
    svc, upstream, client = world
    _at(svc, "https://api.anthropic.com/v1", ["claude-sonnet-5-5"])
    _choose(client, "chat", "ep-1", "claude-sonnet-5-5")
    _talk(svc, client)
    host, _model, _auth, body = upstream.asked[-1]
    assert host == "api.anthropic.com" and "temperature" not in body
    assert "reasoning_content" not in body["messages"][0]
    _at(svc, "https://api.moonshot.ai/v1", ["kimi-k3"])
    _choose(client, "chat", "ep-1", "kimi-k3")
    assert svc.roles.route("chat").pass_reasoning is True
    _talk(svc, client)
    body = upstream.asked[-1][3]
    assert body["messages"][0]["reasoning_content"] == "hm" and body["temperature"] == 0.3


def test_a_field_a_model_refuses_is_left_out_from_then_on(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nanomuse.llm import manners

    monkeypatch.setattr(manners, "_refused", {})
    svc, _upstream, client = world
    asked: list[dict[str, Any]] = []

    def picky(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        asked.append(body)
        why = ""
        if "max_tokens" in body:
            why = "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead."
        elif "temperature" in body:
            why = "Unsupported value: 'temperature' does not support 0.3 with this model."
        if why:
            return httpx.Response(400, json={"error": {"message": why}})
        return httpx.Response(200, json={"model": body["model"], "choices": []})

    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(picky))
    _choose(client, "chat", "ep-1", "big")
    assert _talk(svc, client).json()["model"] == "big"
    assert len(asked) == 3 and asked[-1]["max_completion_tokens"] == 9
    assert _talk(svc, client).json()["model"] == "big"
    assert len(asked) == 4


async def test_the_direct_client_learns_it_too(monkeypatch: pytest.MonkeyPatch) -> None:
    import openai

    from nanomuse.llm import manners
    from nanomuse.llm.openai_chat import OpenAIChatLLM
    from nanomuse.schema import LLMResponse, Message

    monkeypatch.setattr(manners, "_refused", {})
    llm = OpenAIChatLLM(LLMSettings(model="o9", base_url=GATE, api_key="k", stream=False))
    asked: list[dict[str, Any]] = []

    async def once(params: dict[str, Any]) -> LLMResponse:
        asked.append(params)
        if "temperature" in params:
            answer = httpx.Response(400, request=httpx.Request("POST", GATE))
            raise openai.BadRequestError("temperature is not supported", response=answer, body=None)
        return LLMResponse(content="OK")

    monkeypatch.setattr(llm, "_ask_once", once)
    assert (await llm.ask([Message.user("hi")])).content == "OK"
    assert (await llm.ask([Message.user("hi")])).content == "OK"
    assert ["temperature" in a for a in asked] == [True, False, False]
    await llm.close()


@pytest.mark.parametrize(
    "why",
    [
        "Unsupported value: 'reasoning_effort' does not support 'high' with this model.",
        "invalid level 'high'",
    ],
)
def test_a_refused_level_does_not_stop_the_chat(
    world: Any, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    from nanomuse.llm import manners

    monkeypatch.setattr(manners, "_refused", {})
    svc, _upstream, client = world
    _at(svc, "https://api.deepseek.com/v1", ["deepseek-flash"])
    _choose(client, "chat", "ep-1", "deepseek-flash")
    svc.roles.choose_effort("high")
    asked: list[dict[str, Any]] = []

    def picky(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        asked.append(body)
        if "reasoning_effort" in body:
            return httpx.Response(400, json={"error": {"message": why}})
        return httpx.Response(200, json={"model": body["model"], "choices": []})

    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(picky))
    assert _talk(svc, client).json()["model"] == "deepseek-flash"  # not the stand-in
    assert len(asked) == 2 and not {"thinking", "reasoning_effort"} & set(asked[-1])
    # what is shown is what is sent
    assert svc.roles.effort()["chosen"] == "" and "chat_effort" not in svc.connections.data
    assert "high" not in svc.roles.effort()["levels"] and "low" in svc.roles.effort()["levels"]
    assert _talk(svc, client).json()["model"] == "deepseek-flash" and len(asked) == 3


def test_thoughts_missing_from_a_chat_are_not_a_refused_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nanomuse.llm import manners

    monkeypatch.setattr(manners, "_refused", {})
    body = {"model": "m", "reasoning_effort": "high"}
    why = "thinking is enabled but reasoning_content is missing in message 3"
    assert manners.learn(body, GATE, 400, why) is False
    assert manners.learn(body, GATE, 500, "reasoning_effort") is False
    assert manners.fit(body, GATE) is body


async def test_the_responses_client_asks_without_a_refused_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import openai

    from nanomuse.llm import manners
    from nanomuse.llm.openai_responses import OpenAIResponsesLLM
    from nanomuse.schema import LLMResponse

    monkeypatch.setattr(manners, "_refused", {})
    llm = OpenAIResponsesLLM(LLMSettings(model="o9", base_url=GATE, api_key="k", stream=False))
    asked: list[dict[str, Any]] = []

    async def once(params: dict[str, Any], *_: Any) -> LLMResponse:
        asked.append(params)
        if "effort" in params.get("reasoning", {}):
            answer = httpx.Response(400, request=httpx.Request("POST", GATE))
            raise openai.BadRequestError("bad reasoning.effort", response=answer, body=None)
        return LLMResponse(content="OK")

    monkeypatch.setattr(llm, "_send_as_is", once)
    params = {"model": "o9", "reasoning": {"effort": "xhigh", "summary": "auto"}}
    assert (await llm._send(params, None)).content == "OK"
    assert asked[-1]["reasoning"] == {"summary": "auto"}
    await llm.close()


def test_a_chosen_kimi_stays_when_another_one_is_suggested(world: Any) -> None:
    """Moonshot ends ``kimi-k2.6``: what a person chose is not changed for them."""
    from nanomuse.llm import catalogue

    svc, upstream, client = world
    _at(svc, "https://api.moonshot.ai/v1", ["kimi-k2.6"])
    _choose(client, "chat", "ep-1", "kimi-k2.6")
    _choose(client, "background", "ep-1", "kimi-k2.6")
    entry = catalogue.load().get("moonshot")
    assert entry is not None and entry.defaults["chat"] == "kimi-k3"
    again = MuseService(svc.settings)  # the update
    again.roles._client = svc.roles._client
    for models in (["kimi-k2.6"], ["kimi-k3"]):  # also when the list no longer names it
        _at(again, "https://api.moonshot.ai/v1", models)
        for role in ("chat", "background"):
            assert again.roles.chosen(role).model == "kimi-k2.6"
            _ask(again, TestClient(create_app(again.settings, again)), role)
            assert upstream.asked[-1][:2] == ("api.moonshot.ai", "kimi-k2.6")


@pytest.mark.parametrize("status", [429, 0])
def test_an_error_names_the_model_that_was_asked(world: Any, status: int) -> None:
    """For the count of it: the chat's own name in the request is no model."""
    svc, upstream, client = world
    upstream.status["192.0.2.5"] = status
    answer = _ask(svc, client, "chat")
    assert answer.status_code >= 400
    assert llm_session.asked_model(answer.headers) == "qwen"

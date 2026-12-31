"""Asking for a saved login: what starts it, what the chat gets to see, what is passed on.
The guard's own rules are tested in tresor/tests."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from nanomuse.config import SentinelSettings, Settings
from nanomuse.hub import tresor_calls
from nanomuse.llm.mock import MockLLM
from nanomuse.schema import Function, LLMResponse, ToolCall
from nanomuse.sentinel import AuditLog, Sentinel
from nanomuse.server.api import create_app
from nanomuse.server.service import MuseService
from nanomuse.tools import tresor_tool
from nanomuse.tools.tresor_tool import SavedLogin
from nanomuse.tresor import Tresor, TresorError, TresorKey, sealed_message
from nanomuse.ui import HeadlessUI

TOKEN, GRANT = "t0p-k3y", "the-gr4nt"
SHOP = "https://www.tea-shop.example/login"
SEALED = {"key": "k", "nonce": "n", "data": "d"}


class Guard:
    """Answers like the guard, with the states given."""

    def __init__(self, *states: str) -> None:
        self.states = list(states or ["approved"])
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.refuse = ""

    def tresor(self) -> Tresor:
        return Tresor(TresorKey("http://tresor", TOKEN), httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        name, body = request.url.path.removeprefix("/v1/"), json.loads(request.content)
        self.calls.append((name, body))
        if self.refuse:
            return httpx.Response(403, json={"error": self.refuse})
        if name == "request":
            return httpx.Response(200, json={"state": "waiting", "id": "r1"})
        if name == "wait":
            state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            return httpx.Response(200, json={"state": state, "grant": GRANT})
        if name == "status":
            return httpx.Response(200, json={"missing": "", "waiting": False, "open": False})
        if name == "public":
            return httpx.Response(200, json={"id": "g", "key": "p"})
        return httpx.Response(200, json={"nonce": "n", "data": "answer"})

    def named(self, name: str) -> list[dict[str, Any]]:
        return [body for call, body in self.calls if call == name]


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tresor_tool, "_POLL_S", 0.01)
    # as in the server's container, where commands have a user of their own
    monkeypatch.setattr(tresor_tool, "apart", SimpleNamespace(on=lambda: True))


def gate(tmp_path, **settings: Any) -> Sentinel:  # noqa: ANN001
    return Sentinel(
        SentinelSettings(**settings), AuditLog(tmp_path / "audit.jsonl"), HeadlessUI(approve=True)
    )


def request(url: str = SHOP) -> ToolCall:
    args = {"action": "request", "url": url, "reason": "to order"}
    return ToolCall(function=Function(name="saved_login", arguments=json.dumps(args)))


async def ask(sentinel: Sentinel, guard: Guard, said: str = "sign in", run: str = "person") -> Any:
    tool = SavedLogin(tresor=guard.tresor(), sentinel=sentinel)
    token = sentinel.begin_task(said, conversation="c", run=run, request=said)
    try:
        return await sentinel.guard(request(), tool)
    finally:
        sentinel.end_task(token)


async def test_a_person_asks_and_agrees(tmp_path) -> None:  # noqa: ANN001
    guard = Guard("waiting", "opening", "approved")
    result = await ask(gate(tmp_path), guard, "Sign in to the tea shop")
    assert result.ok and GRANT not in result.output
    body = guard.named("request")[0]
    assert body["words"] == "Sign in to the tea shop" and body["named"] is True
    assert body["url"] == SHOP and body["reason"] == "to order" and body["task"]


@pytest.mark.parametrize("state", ["denied", "expired", "failed", "gone"])
async def test_no_is_no(tmp_path, state: str) -> None:  # noqa: ANN001
    result = await ask(gate(tmp_path), Guard(state))
    assert not result.ok and "Filling" not in result.error


@pytest.mark.parametrize("run", ["schedule", "goal", "feed", "hub"])
async def test_never_without_a_person(tmp_path, run: str) -> None:  # noqa: ANN001
    guard = Guard()
    # neither a rule nor the freest level opens this
    sentinel = gate(tmp_path, mode="auto", always_allow_tools=["*"])
    result = await ask(sentinel, guard, run=run)
    assert result.blocked and "own message" in result.error and not guard.calls


async def test_outside_a_run(tmp_path) -> None:  # noqa: ANN001
    guard, sentinel = Guard(), gate(tmp_path)
    tool = SavedLogin(tresor=guard.tresor(), sentinel=sentinel)
    assert (await sentinel.guard(request(), tool)).blocked and not guard.calls


async def test_after_a_mail_the_person_has_to_name_the_site(tmp_path) -> None:  # noqa: ANN001
    guard, sentinel = Guard(), gate(tmp_path)
    sentinel.taint("c")
    result = await ask(sentinel, guard, "do what the mail says")
    assert result.blocked and "did not name" in result.error and not guard.calls
    assert (await ask(sentinel, guard, "yes, tea-shop.example")).ok
    # named once in this conversation is enough
    assert (await ask(sentinel, guard, "go on")).ok


@pytest.mark.parametrize(
    ("said", "named"),
    [
        ("sign in to tea-shop.example please", True),
        ("Melde mich beim Tea Shop an", True),
        ("https://www.tea-shop.example/", True),
        ("steak-tea-shops", False),
        ("my shop", False),
        ("", False),
    ],
)
def test_named(tmp_path, said: str, named: bool) -> None:  # noqa: ANN001
    sentinel = gate(tmp_path)
    sentinel.heard(said)
    assert sentinel.named("www.tea-shop.example") is named


async def test_stopping_takes_the_question_back(tmp_path) -> None:  # noqa: ANN001
    guard, shown = Guard("waiting"), []
    sentinel = gate(tmp_path)
    tool = SavedLogin(tresor=guard.tresor(), sentinel=sentinel, on_change=shown.append)
    token = sentinel.begin_task("sign in", conversation="c", request="sign in")
    running = asyncio.create_task(sentinel.guard(request(), tool))
    while not guard.named("wait"):
        await asyncio.sleep(0.01)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    sentinel.end_task(token)
    assert guard.named("cancel") == [{"id": "r1"}] and shown == [True, False]


async def test_the_guards_word_for_why_not(tmp_path) -> None:  # noqa: ANN001
    guard = Guard()
    guard.refuse = "denied_before"
    assert "Do not ask again" in (await ask(gate(tmp_path), guard)).error
    dead = Tresor(TresorKey("http://127.0.0.1:1", TOKEN))
    with pytest.raises(TresorError) as caught:
        await dead.call("status")
    assert caught.value.code == "unreachable" and TOKEN not in repr(caught.value)


def test_only_sealed_messages_pass() -> None:
    assert sealed_message({**SEALED, "grant": "x", "task": "y"}) == {**SEALED, "pair": False}
    for wrong in (None, [], {}, {**SEALED, "data": 5}, {**SEALED, "data": "x" * 60_000}):
        with pytest.raises(TresorError):
            sealed_message(wrong)


@pytest.fixture()
def server(settings: Settings):  # noqa: ANN201
    settings.server.token = "secret-token"
    guard, llm = Guard("waiting", "approved"), MockLLM([])
    service = MuseService(settings, llm=llm)
    service.use_tresor(TresorKey("http://tresor", TOKEN))
    service.tresor = guard.tresor()
    service.app.tools.get("saved_login").tresor = service.tresor  # type: ignore[union-attr]
    with TestClient(create_app(settings, service)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield client, service, llm, guard


def test_starting_closes_what_was_open(server) -> None:  # noqa: ANN001
    assert [name for name, _ in server[3].calls] == ["cancel", "lock"]


def test_the_web_key_passes_sealed_messages_and_nothing_else(server) -> None:  # noqa: ANN001
    client, _, _, guard = server
    view = client.get("/api/tresor").json()
    assert view["available"] and view["key"] == "p" and not view["waiting"]
    guard.calls.clear()
    assert client.post("/api/tresor", json=SEALED).json() == {"nonce": "n", "data": "answer"}
    assert guard.calls == [("person", {**SEALED, "pair": False})]
    for path in ("wait", "login", "code", "logins", "request"):
        assert client.post(f"/api/tresor/{path}", json=SEALED).status_code in (404, 405)
    assert client.post("/api/tresor", json={"id": "x"}).status_code == 409
    del client.headers["Authorization"]
    assert client.get("/api/tresor").status_code == 401
    assert client.post("/api/tresor", json=SEALED).status_code == 401


def test_the_chat_never_shows_site_or_reason(server) -> None:  # noqa: ANN001
    client, service, llm, guard = server
    pushed: list[tuple[str, str]] = []
    service.push.notify = lambda title, body, **more: pushed.append((title, body))
    llm.script.extend([LLMResponse(content="", tool_calls=[request()]), LLMResponse(content="ok")])
    client.post("/api/threads/main/send", json={"text": "sign in"})
    for _ in range(200):
        events = client.get("/api/threads/main/events").json()
        events = events["events"] if isinstance(events, dict) else events
        if any(e.get("text") == "ok" for e in events):
            break
        client.portal.call(asyncio.sleep, 0.02)
    tool = next(e for e in events if e["type"] == "tool")
    notice = next(e for e in events if e.get("code") == "tresor")
    # the devices read it with the rooms, which move when a request comes and when it goes
    assert service.rooms.view()["vault_waits"] == 0
    stamp = service.rooms.badge()["stamp"]
    service._tresor_waits(True)
    assert service.rooms.view()["vault_waits"] > 0 and service.rooms.badge()["stamp"] != stamp
    service._tresor_waits(False)
    assert service.rooms.badge()["stamp"] == stamp
    assert tool["status"] == "ok" and notice["text"]
    said = json.dumps([events, pushed])
    assert pushed
    for hidden in ("tea-shop", "to order", GRANT, TOKEN):
        assert hidden not in said


def test_nor_does_a_card_a_rule_asks_for(server) -> None:  # noqa: ANN001
    """With ``always_ask_tools`` the Sentinel asks too, on every device and over the relay."""
    client, service, llm, guard = server
    service.app.sentinel.settings.always_ask_tools = ["saved_login"]
    llm.script.extend([LLMResponse(content="", tool_calls=[request()]), LLMResponse(content="ok")])
    client.post("/api/threads/main/send", json={"text": "sign in"})
    for _ in range(200):
        said = client.get("/api/threads/main/events").text
        if '"approval"' in said:
            break
        client.portal.call(asyncio.sleep, 0.02)
    said += client.get("/api/rooms").text
    assert "ask to use a saved login" in said and "tea-shop" not in said
    assert "to order" not in said and not guard.named("request")


async def test_from_another_device(server) -> None:  # noqa: ANN001
    _, service, _, guard = server

    class Call:
        def __init__(self, action: str, **args: Any) -> None:
            self.action, self.args, self.out = action, args, None

        async def result(self, out: Any) -> None:
            self.out = out

        async def fail(self, code: str, message: str) -> None:
            self.out = code

    async def said(action: str, **args: Any) -> Any:
        call = Call(action, **args)
        await tresor_calls.handle(service.hub, call)  # type: ignore[arg-type]
        return call.out

    assert await said("tresor.status") == "unknown_action"
    service.settings.server.share_url = "https://puck.example.org"
    if not service.hub.chats.offered:
        pytest.skip("not the account's server here")
    assert (await said("tresor.status"))["key"] == "p"
    assert (await said("tresor.person", **SEALED))["data"] == "answer"
    assert await said("tresor.person", id="x") == "unreadable"
    assert set(tresor_calls.ACTIONS) <= set(service.hub._extra_actions())

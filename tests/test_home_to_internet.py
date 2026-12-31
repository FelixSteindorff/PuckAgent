"""A model at home that does not answer: nobody on the internet steps in unless it is allowed."""

from __future__ import annotations

import json
import socket
from typing import Any

import httpx
import pytest

from nanomuse import place as places
from nanomuse.config import LLMSettings, Settings
from nanomuse.memory.embeddings import embedding_target
from nanomuse.place import Places, at_home, look_up, place
from nanomuse.server.failures import HELD, HOME_ONLY, HeldBack, why
from nanomuse.server.service import MuseService

HOME = "http://10.1.2.3:8000/v1"
HOME_TOO = "http://10.1.2.4:8000/v1"
NET = "https://gateway.example/v1"
NET_TOO = "https://second.example/v1"


class Upstream:
    """Every host at once; ``down`` says how one fails (0: no connection)."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.down: dict[str, int] = {}
        self.says = "no"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = str(request.url.host)
        self.asked.append(host)
        status = self.down.get(host, 200)
        if status == 0:
            raise httpx.ConnectError("no route")
        if status >= 400:
            return httpx.Response(status, json={"error": {"message": self.says}})
        model = json.loads(request.content)["model"] if request.content else ""
        return httpx.Response(200, json={"model": model, "choices": []})

    def drop(self) -> list[str]:
        asked, self.asked = self.asked, []
        return asked


def make(settings: Settings, upstream: Upstream, file: str = NET) -> MuseService:
    settings.server.token = "secret-token"
    settings.server.share_url = "http://192.0.2.7:8787"
    settings.llm = LLMSettings(model="from-file", base_url=file, api_key="k")
    settings.file_llm = settings.llm.model_copy(deep=True)
    svc = MuseService(settings)
    svc.connections.endpoints._write(
        [
            {"id": pid, "label": pid, "base_url": url, "api_key": "", "models": models}
            for pid, url, models in (
                ("home", HOME, ["h1", "h2", "oss:cloud"]),
                ("home2", HOME_TOO, ["k1"]),
                ("net", NET, ["n1", "n2"]),
                ("net2", NET_TOO, ["m1"]),
            )
        ]
    )
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    return svc


@pytest.fixture
def upstream() -> Upstream:
    return Upstream()


async def ask(svc: MuseService, name: str) -> tuple[int, dict[str, Any], Any]:
    answer = await svc.roles.answer({"model": name, "messages": []})
    if hasattr(answer, "body_iterator"):
        body = b"".join([c async for c in answer.body_iterator])
    else:
        body = bytes(answer.body)
    return answer.status_code, json.loads(body), answer.headers


def host(url: str) -> str:
    return str(httpx.URL(url).host)


WHERE = {"home": HOME, "home2": HOME_TOO, "net": NET, "net2": NET_TOO}
MODEL = {"home": "h1", "home2": "k1", "net": "n1", "net2": "m1"}


# ---------------------------------------------------------------- every way there is


@pytest.mark.parametrize("failure", [0, 401, 404, 429, 503])
@pytest.mark.parametrize("allowed", [False, True])
@pytest.mark.parametrize("second", ["home2", "net2"])
@pytest.mark.parametrize("first", ["home", "net"])
@pytest.mark.parametrize("way", ["chat", "background", "own", "call"])
async def test_every_way(
    settings: Settings,
    upstream: Upstream,
    way: str,
    first: str,
    second: str,
    allowed: bool,
    failure: int,
) -> None:
    svc = make(settings, upstream)
    roles = svc.roles
    roles.choose_standin(second, MODEL[second])
    name = way
    if way in ("chat", "background"):
        roles.choose(way, first, MODEL[first])
    elif way == "own":
        roles.choose("chat", second, MODEL[second])
        svc.threads["main"].model = {"source": first, "model": MODEL[first]}
        name = "chat:main"
    else:
        roles.choose("chat", second, MODEL[second])
        roles.choose_for_calls(first, MODEL[first])
        name = "call:main"
    roles.allow_internet(allowed)
    status, body, _ = await ask(svc, name)
    assert status == 200 and body["model"] == MODEL[first]
    assert upstream.drop() == [host(WHERE[first])]
    upstream.down[host(WHERE[first])] = failure
    held = first == "home" and second == "net2" and not allowed
    for _ in range(2):  # the second time it rests, or is asked again when nobody else may
        status, body, headers = await ask(svc, name)
        if held:
            assert status == 400 and body["error"]["code"] == HOME_ONLY
            assert (body["error"]["model"], body["error"]["other"]) == ("h1", "m1")
        else:
            assert status == 200 and body["model"] == MODEL[second]
            assert "m1" in headers["x-puck-stepped-in"] or second == "home2"
    if held:
        assert upstream.asked == [host(HOME)] * 2  # nothing at all went to the internet
    else:
        assert upstream.asked == [host(WHERE[first])] + [host(WHERE[second])] * 2


async def test_at_home_the_next_one_at_home_does(settings: Settings, upstream: Upstream) -> None:
    """The chat's own at home, the general one on the internet, the stand-in at home."""
    svc = make(settings, upstream)
    svc.roles.choose("chat", "net", "n1")
    svc.roles.choose_standin("home2", "k1")
    svc.threads["main"].model = {"source": "home", "model": "h1"}
    upstream.down[host(HOME)] = 503
    status, body, _ = await ask(svc, "chat:main")
    assert (status, body["model"]) == (200, "k1")
    assert upstream.asked == [host(HOME), host(HOME_TOO)]
    # the first of the row decides, not the one that failed last
    upstream.down[host(HOME_TOO)] = 0
    upstream.drop()
    status, body, _ = await ask(svc, "chat:main")
    assert body["error"]["code"] == HOME_ONLY and host(NET) not in upstream.asked


async def test_chat_on_the_internet_and_the_rest_at_home(
    settings: Settings, upstream: Upstream
) -> None:
    """Chat and background on the internet; the stand-in, the memory search, recognising and
    reading aloud at home: all as before, and the switch makes no difference."""
    svc = make(settings, upstream, file=HOME)
    settings.memory.embedding_model = "embed"
    settings.memory.embedding_base_url = HOME
    for slot, model in ((settings.listen, "ears"), (settings.speak, "mouth")):
        slot.base_url, slot.model = HOME, model
    svc.roles.choose("chat", "net", "n1")
    svc.roles.choose("background", "net", "n2")
    svc.roles.choose_standin("home2", "k1")
    before = [t[2].model for t in svc.roles._targets("chat")]
    assert before == ["n1", "k1"]
    for name in ("chat", "background", "chat:main", "call:main"):
        assert svc.roles.held_back(name) is None
    upstream.down[host(NET)] = 429
    for name in ("chat", "background", "chat:main"):
        assert (await ask(svc, name))[1]["model"] == "k1"
    tasks = {t["id"]: t for t in svc.models_page.view()["tasks"]}
    for task in ("chat", "background"):
        assert tasks[task]["standin"]["model"] == "k1" and tasks[task]["standin_answers"]
        assert tasks[task]["standin_held"] is None
    # what has one model and no stand-in goes where it is set to, and nowhere else

    def goes() -> list[tuple[str, str]]:
        slots = [svc.models_page.slot(t) for t in ("listen", "speak")]
        own = [(slot.address, slot.model) for slot in slots if slot is not None]
        return [*own, embedding_target(settings.memory, settings.llm)]

    before_that = goes()
    assert [address for address, _ in before_that] == [HOME] * 3
    svc.roles.allow_internet(True)
    assert goes() == before_that
    for name in ("chat", "background"):
        assert (await ask(svc, name))[1]["model"] == "k1"


async def test_this_once_is_for_one_chat(settings: Settings, upstream: Upstream) -> None:
    svc = make(settings, upstream)
    svc.roles.choose("chat", "home", "h1")
    upstream.down[host(HOME)] = 0
    svc.roles.once.add("main")
    assert (await ask(svc, "chat:main"))[1]["model"] == "from-file"
    upstream.drop()
    for name in ("chat:other", "chat", "background"):
        await ask(svc, name)
    background = svc.roles.held_back("background")
    assert background is None  # it is on the file's model, on the internet by choice
    assert upstream.asked == [host(HOME), host(HOME), host(NET)]
    svc.roles.once.clear()
    assert (await ask(svc, "chat:main"))[0] == 400


async def test_a_cloud_model_of_a_server_at_home_is_on_the_internet(
    settings: Settings, upstream: Upstream
) -> None:
    svc = make(settings, upstream)
    svc.roles.choose("chat", "home", "h1")
    svc.roles.choose_standin("home", "oss:cloud")
    assert svc.roles.held_back("chat") is not None
    svc.roles.choose("chat", "home", "oss:cloud")
    svc.roles.choose_standin("net", "n1")
    assert svc.roles.held_back("chat") is None


@pytest.mark.parametrize(
    ("status", "says", "reason"),
    [
        (400, "maximum context length is 8192 tokens", "too_long"),
        (413, "", "too_long"),
        (500, "the request exceeds the available context size", "too_long"),
        (400, "unknown field", "refused"),
        (404, "no such model", "refused"),
        (429, "slow down", "away"),
        (503, "loading", "away"),
        (0, "", "away"),
    ],
)
async def test_it_says_why(
    settings: Settings, upstream: Upstream, status: int, says: str, reason: str
) -> None:
    svc = make(settings, upstream)
    svc.roles.choose("chat", "home", "h1")
    upstream.down[host(HOME)], upstream.says = status, says
    code, body, _ = await ask(svc, "chat")
    assert code == 400 and body["error"]["why"] == reason
    assert body["error"]["message"] == HELD[reason].format(model="h1", other="from-file")


def test_why_reads_what_was_noted() -> None:
    assert why("not reachable (ConnectError)") == why("HTTP 502 bad gateway") == why("") == "away"


# ---------------------------------------------------------------- a provider that is gone


@pytest.mark.parametrize("on_call", [False, True])
async def test_a_removed_provider_at_home_leads_nowhere_by_itself(
    settings: Settings, upstream: Upstream, on_call: bool
) -> None:
    svc = make(settings, upstream)
    main = svc.threads["main"]
    svc.roles.choose("chat", "net", "n1")
    if on_call:
        svc.roles.choose_for_calls("home", "h1")
    else:
        main.model = {"source": "home", "model": "h1"}
    svc.connections.endpoints.remove("home")
    svc = again = MuseService(settings)  # it is still so after a restart
    main = again.threads["main"]
    with pytest.raises(HeldBack) as held:
        svc.chat_models.client(main, on_call)
    assert held.value.extra == {"why": "gone", "model": "h1", "other": "n1"}
    if not on_call:
        svc.roles.once.add("main")
        once = svc.chat_models.client(main)
        assert once is not None
        await once.close()
        svc.roles.once.clear()
    svc.roles.allow_internet(True)
    assert svc.chat_models.client(main, on_call) is None
    assert main.model is None and svc.roles.on_calls() is None


@pytest.mark.parametrize(("source", "general"), [("net2", "net"), ("home", "home2")])
async def test_any_other_removed_provider_is_as_before(
    settings: Settings, upstream: Upstream, source: str, general: str
) -> None:
    svc = make(settings, upstream)
    await svc.roles.look_around()
    svc.roles.choose("chat", general, MODEL[general])
    svc.threads["main"].model = {"source": source, "model": MODEL[source]}
    svc.connections.endpoints.remove(source)
    assert svc.chat_models.client(svc.threads["main"]) is None
    assert svc.threads["main"].model is None


async def test_without_the_shared_address(settings: Settings, upstream: Upstream) -> None:
    """Nobody steps in there, but for a model that is missing from its provider's list."""
    svc = make(settings, upstream)
    settings.server.share_url = ""
    main = svc.threads["main"]
    svc.roles.choose("chat", "net", "n1")
    main.model = {"source": "home", "model": "not-listed"}
    with pytest.raises(HeldBack):
        svc.chat_models.client(main)
    svc.roles.allow_internet(True)
    assert svc.chat_models.client(main) is None


# ---------------------------------------------------------------- the page


async def test_the_switch_on_the_page(settings: Settings, upstream: Upstream) -> None:
    svc = make(settings, upstream)
    svc.roles.choose("chat", "home", "h1")
    view = svc.models_page.view()
    chat = next(t for t in view["tasks"] if t["id"] == "chat")
    assert view["standin_internet"] is False and chat["standin"] is None
    assert chat["standin_held"]["model"] == "from-file"
    upstream.down[host(HOME)] = 0
    await ask(svc, "chat")
    role = svc.roles.view()["roles"]["chat"]
    assert role["failed"] and role["answers"] == "h1"
    view = await svc.models_page.act({"op": "standin_internet", "allow": True})
    chat = next(t for t in view["tasks"] if t["id"] == "chat")
    assert view["standin_internet"] is True and chat["standin_held"] is None
    assert chat["standin"]["model"] == "from-file" and chat["standin_answers"]
    assert MuseService(settings).roles.internet_ok
    await svc.models_page.act({"op": "standin_internet", "allow": False})
    assert not MuseService(settings).roles.internet_ok


# ---------------------------------------------------------------- where a server is


def test_what_the_address_alone_tells() -> None:
    assert [
        place(f"http://{h}/v1")
        for h in ("localhost", "10.0.0.4", "box", "box.lan", "100.64.0.9", "box.example")
    ] == ["here", "home", "home", "home", "internet", "internet"]


def names(monkeypatch: pytest.MonkeyPatch, known: dict[str, list[str]]) -> list[str]:
    asked: list[str] = []

    def look(name: str, *_: Any) -> Any:
        asked.append(name)
        if name not in known:
            raise OSError("no such name")
        return [(0, 0, 0, "", (ip, 0)) for ip in known[name]]

    monkeypatch.setattr(socket, "getaddrinfo", look)
    return asked


def test_a_name_is_where_its_addresses_are(monkeypatch: pytest.MonkeyPatch) -> None:
    public = "93.184.216.34"
    names(
        monkeypatch,
        {
            "vpn": ["100.64.0.9", "fd7a::1"],
            "away": [public],
            "both": ["10.0.0.4", public],
            "proxy": ["198.18.0.7"],  # what some proxies answer for every name
        },
    )
    assert [look_up(n) for n in ("vpn", "away", "both", "proxy", "gone")] == [
        "home",
        "internet",
        "",
        "",
        None,
    ]
    assert [at_home(n) for n in ("vpn", "away", "both", "proxy", "gone")] == [True] + [False] * 4


async def test_a_name_nobody_can_look_up_is_where_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    known = {"llm.example.org": ["10.0.0.4"]}
    asked = names(monkeypatch, known)
    data: dict[str, Any] = {}
    url, literal = "https://llm.example.org/v1", "http://100.64.0.9:8000/v1"
    here = Places(lambda: data, lambda: None)
    assert (here.of(url), here.of(literal)) == ("", "home")
    await here.look([url, literal, "https://api.openai.com/v1"])
    assert here.of(url) == "home" and asked == ["llm.example.org"]
    await here.look([url])
    assert len(asked) == 1  # looked at a moment ago
    known.clear()
    monkeypatch.setattr(places, "AGAIN_S", 0.0)
    again = Places(lambda: data, lambda: None)
    await again.look([url])
    assert again.of(url) == "home"


async def test_the_unknown_is_the_careful_side(
    settings: Settings, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    names(monkeypatch, {})
    svc = make(settings, upstream, file=HOME)
    svc.roles.choose("chat", "net", "n1")
    svc.roles.choose_standin("net2", "m1")
    upstream.down[host(NET)] = 0
    assert (await ask(svc, "chat"))[0] == 400  # may be at home, and the other one may not
    svc.roles.choose_standin("home", "h1")
    assert (await ask(svc, "chat"))[1]["model"] == "h1"

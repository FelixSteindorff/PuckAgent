"""The page *Models*: what was set before shows as it is, and changes go where they belong."""

from __future__ import annotations

import asyncio
import copy
import ipaddress
import json
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from nanomuse.config import load_settings
from nanomuse.llm import usage_log
from nanomuse.llm.chatgpt import ChatGPTError, Token, TokenStore
from nanomuse.place import place
from nanomuse.server import create_app
from nanomuse.server.models_page import ModelsPage
from nanomuse.server.service import MuseService
from nanomuse.speech import client as speech_client


class Host:
    """An OpenAI-compatible server on 127.0.0.1 with a model list, chat and embeddings."""

    def __init__(self, models: list[str], key: str = "") -> None:
        self.models, self.key = models, key
        self.asked: list[tuple[str, str, dict[str, Any]]] = []
        self.down = False
        host = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, status: int, data: Any) -> None:
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _do(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}")
                bearer = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                host.asked.append((self.path, bearer, body))
                if host.down:
                    return self._answer(503, {"error": {"message": "down"}})
                if host.key and bearer != host.key:
                    return self._answer(401, {"error": {"message": "wrong key"}})
                if self.path == "/v1/models":
                    return self._answer(200, {"data": [{"id": m} for m in host.models]})
                if self.path == "/v1/embeddings":
                    rows = [
                        {"object": "embedding", "index": i, "embedding": [1.0, float(i)]}
                        for i, _ in enumerate(body["input"])
                    ]
                    return self._answer(200, {"object": "list", "model": "m", "data": rows})
                if self.path == "/v1/chat/completions":
                    message = {"role": "assistant", "content": "OK"}
                    choice = {"index": 0, "message": message, "finish_reason": "stop"}
                    return self._answer(
                        200, {"id": "1", "object": "chat.completion", "choices": [choice]}
                    )
                return self._answer(404, {"error": {"message": "no such page"}})

            do_GET = do_POST = _do

            def log_message(self, *args: Any) -> None:
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/v1"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def paths(self) -> list[str]:
        return [p for p, _, _ in self.asked]


@pytest.fixture()
def hosts() -> Iterator[Any]:
    made: list[Host] = []

    def make(models: list[str], key: str = "") -> Host:
        made.append(Host(models, key))
        return made[-1]

    yield make
    for h in made:
        h.http.shutdown()
        h.http.server_close()


def _task(view: dict[str, Any], task: str) -> dict[str, Any]:
    return next(t for t in view["tasks"] if t["id"] == task)


def _provider(view: dict[str, Any], pid: str) -> dict[str, Any]:
    return next(p for p in view["providers"] if p["id"] == pid)


async def _settled(page: ModelsPage, task: str) -> dict[str, Any]:
    for _ in range(300):
        if (row := _task(page.view(), task))["state"] != "checking":
            return row
        await asyncio.sleep(0.02)
    raise AssertionError("the check did not end")


async def _read(page: ModelsPage) -> dict[str, Any]:
    if page._recall_task is not None:
        await asyncio.wait_for(asyncio.gather(page._recall_task, return_exceptions=True), 10)
    return page.view()["recall"]


GATE = "https://gateway.example/v1"


@pytest.fixture()
def moved(
    tmp_path: Path, hosts: Any, monkeypatch: pytest.MonkeyPatch
) -> tuple[MuseService, Host, Host, Path]:
    """A server as it was set up before the page: the chat on the ChatGPT sign-in, the config
    file's local server standing in, a background model, recall on an Ollama of its own."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    local, ollama = hosts(["qwen3:8b"], "k-local"), hosts(["qwen3-embedding:0.6b", "llama3.1"])
    data = tmp_path / "data"
    data.mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{data.as_posix()}"\n'  # a backslash is an escape in TOML
        f'[llm]\nprovider = "openai"\nmodel = "qwen3:8b"\nbase_url = "{local.url}"\n'
        'api_key = "k-local"\n'
        '[server]\nshare_url = "http://192.0.2.7:8787"\ntoken = "secret-token"\n'
        "[agent]\nstream = false\n",
        encoding="utf-8",
    )
    token = Token(access="a", refresh="r", expires_at=4_000_000_000, account_id="x")
    TokenStore.in_dir(data).save(token)
    (data / "app-settings.json").write_text(
        json.dumps(
            {
                "llm": {"provider": "chatgpt", "model": "gpt-5.2-codex", "base_url": ""},
                "endpoints": [
                    {
                        "id": "ep-1",
                        "label": "Gate",
                        "base_url": GATE,
                        "api_key": "",
                        "models": ["b"],
                    }
                ],
                "background_model": {"source": "ep-1", "model": "b"},
                "embeddings": {
                    "mode": "on",
                    "model": "qwen3-embedding:0.6b",
                    "base_url": ollama.url,
                },
            }
        ),
        encoding="utf-8",
    )
    svc = MuseService(load_settings(config))
    _keep_inside(svc, {})
    return svc, local, ollama, config


def _keep_inside(svc: MuseService, lists: dict[str, Any]) -> list[str]:
    """What the page asks of 192.0.2.x and of names stays here: ``lists`` by host, a model list
    or a status. The servers on 127.0.0.1 are asked for real. The hosts asked are returned."""
    asked: list[str] = []
    real = httpx.AsyncHTTPTransport()

    class Inside(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            asked.append(f"{request.method} {request.url.host}{request.url.path}")
            if request.url.host == "127.0.0.1":
                return await real.handle_async_request(request)
            answer = lists.get(request.url.host, 503)
            if isinstance(answer, int):
                return httpx.Response(answer, json={"error": {"message": "down"}})
            return httpx.Response(200, json={"data": [{"id": m} for m in answer]})

    svc.models_page.transport = Inside()
    svc.chatgpt.http = httpx.AsyncClient(transport=Inside())
    return asked


async def _lists_read(page: ModelsPage) -> dict[str, Any]:
    page.read_lists()
    assert page._reading is not None
    await asyncio.wait_for(page._reading, 10)
    return page.view()


async def test_what_was_set_before_stays_exactly_as_it_was(moved: Any) -> None:
    svc, local, ollama, config = moved
    file = svc.data_dir / "app-settings.json"
    before = json.loads(file.read_text())
    slots = copy.deepcopy(
        [svc.settings.llm, svc.settings.file_llm, svc.settings.memory, svc.settings.gui]
    )
    page = svc.models_page
    view = page.view()
    for _ in range(3):
        view = page.view()
    chat, background, recall = (_task(view, t) for t in ("chat", "background", "recall"))
    assert (chat["source"], chat["provider"], chat["model"]) == (
        "chatgpt",
        "ChatGPT",
        "gpt-5.2-codex",
    )
    assert chat["standin"]["model"] == "qwen3:8b"
    assert (background["source"], background["model"]) == ("ep-1", "b")
    assert background["standin"]["model"] == "qwen3:8b"
    assert (recall["source"], recall["model"]) == ("slot:recall", "qwen3-embedding:0.6b")
    assert _provider(view, "slot:recall")["address"] == ollama.url
    assert _provider(view, "slot:recall")["place"] == "here"
    assert _provider(view, "file")["keep"] == "config"
    # looking changes nothing, here or on disk, and asks nobody
    assert json.loads(file.read_text()) == before
    assert slots == [svc.settings.llm, svc.settings.file_llm, svc.settings.memory, svc.settings.gui]
    assert not local.asked and not ollama.asked
    # nor does a start afterwards
    again = MuseService(load_settings(config))
    assert again.models_page.view()["tasks"] == view["tasks"]


async def test_leaving_an_address_keeps_it_as_a_provider(moved: Any) -> None:
    svc, _, ollama, config = moved
    page = svc.models_page
    view = await page.act({"op": "choose", "task": "recall", "source": "off"})
    assert view["error"] is None and _task(view, "recall")["state"] == "off"
    row = next(p for p in view["providers"] if p["address"] == ollama.url)
    assert row["id"].startswith("ep-") and row["tasks"] == []
    model = "qwen3-embedding:0.6b"
    view = await page.act({"op": "choose", "task": "recall", "source": row["id"], "model": model})
    assert view["error"] is None  # at home: nothing to agree to
    assert svc.settings.memory.embedding_base_url == ollama.url
    assert (await _read(page))["state"] == "done"
    # the other tasks were not touched
    assert _task(view, "chat")["source"] == "chatgpt"
    assert _task(view, "background")["source"] == "ep-1"
    # and it holds after a start
    again = MuseService(load_settings(config))
    assert _task(again.models_page.view(), "recall")["source"] == row["id"]


async def test_the_files_model_can_do_another_task_with_its_own_key(moved: Any) -> None:
    svc, local, _, _ = moved
    page = svc.models_page
    view = await page.act(
        {"op": "choose", "task": "background", "source": "file", "model": "qwen3:8b"}
    )
    assert view["error"] is None
    row = next(p for p in view["providers"] if p["address"] == local.url)
    assert _task(view, "background")["source"] == row["id"]
    slot = svc.roles.chosen("background")
    assert slot is not None and slot.endpoint == local.url
    assert svc.app.vault.resolve(slot.api_key) == "k-local"
    assert "k-local" not in json.dumps(view) + (svc.data_dir / "app-settings.json").read_text()


async def test_only_what_fits_is_taken(moved: Any) -> None:
    svc, _, _, _ = moved
    page = svc.models_page

    async def refused(**body: Any) -> str:
        return str(((await page.act({"op": "choose", **body}))["error"] or {}).get("code"))

    embed = "qwen3-embedding:0.6b"
    assert await refused(task="chat", source="slot:recall", model=embed) == "unfit"
    assert await refused(task="recall", source="chatgpt", model="gpt-5.2-codex") == "unfit"
    assert await refused(task="chat", source="ep-1", model="nowhere") == "no_model"
    assert await refused(task="chat", source="ep-9", model="b") == "no_provider"
    assert await refused(task="speech", source="ep-1", model="b") == "no_task"
    # not known: taken, and said
    view = await page.act({"op": "choose", "task": "chat", "source": "ep-1", "model": "b"})
    assert view["error"] is None and _task(view, "chat")["fit"] == "unknown"
    with pytest.raises(ValueError):
        await page.act({"op": "format"})


async def test_memories_go_to_the_internet_only_after_a_yes(moved: Any) -> None:
    svc, _, ollama, _ = moved
    page = svc.models_page
    body = {"op": "choose", "task": "recall", "source": "ep-1", "model": "b"}
    view = await page.act(body)
    assert view["error"]["code"] == "consent"
    assert svc.settings.memory.embedding_base_url == ollama.url
    assert page._recall_task is None
    for no in ("false", "true", 1):  # only a real yes is one
        assert (await page.act({**body, "consent": no}))["error"]["code"] == "consent"

    # agreed: every memory again, and nothing before that
    started: list[str] = []
    page._start_recall = lambda: started.append(  # type: ignore[method-assign]
        svc.settings.memory.embedding_base_url
    )
    view = await page.act({**body, "consent": True})
    assert view["error"] is None and started == [GATE]
    assert svc.settings.memory.embedding_api_key == ""  # Ollama had none, the gateway has none


def _reads(page: ModelsPage) -> list[str]:
    started: list[str] = []
    page._start_recall = lambda: started.append(page._texts_go())  # type: ignore[method-assign]
    return started


async def test_the_chat_takes_the_memories_along_only_after_a_yes(moved: Any) -> None:
    svc, local, _, _ = moved
    page, started = svc.models_page, _reads(svc.models_page)
    svc.connections.set_embeddings({"mode": "auto", "model": "", "base_url": "", "api_key": ""})
    assert page._texts_go() == ""  # the chat is a sign-in: nowhere
    body = {"op": "choose", "task": "chat", "source": "ep-1", "model": "b"}
    view = await page.act(body)
    assert view["error"] == {"code": "consent", "detail": "Gate"}
    assert _task(view, "chat")["source"] == "chatgpt" and page._texts_go() == ""

    view = await page.act({**body, "recall": "off"})
    assert view["error"] is None and _task(view, "chat")["source"] == "ep-1"
    assert _task(view, "recall")["state"] == "off" and not started and page._texts_go() == ""

    # to the server at home without a question, and back out only with one
    svc.connections.set_embeddings({"mode": "auto"})
    view = await page.act({"op": "choose", "task": "chat", "source": "", "model": ""})
    assert view["error"] is None and page._texts_go() == local.url and not started
    assert (await page.act(body))["error"]["code"] == "consent"
    view = await page.act({**body, "consent": True})
    assert view["error"] is None and started == [GATE]


async def test_a_search_with_its_own_provider_stays_when_the_chat_moves(moved: Any) -> None:
    svc, _, ollama, _ = moved
    page = svc.models_page
    view = await page.act({"op": "choose", "task": "chat", "source": "ep-1", "model": "b"})
    assert view["error"] is None and page._texts_go() == ollama.url


async def test_a_chat_that_cannot_change_leaves_the_search_on(
    moved: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    svc.connections.set_embeddings({"mode": "auto", "model": "", "base_url": "", "api_key": ""})

    async def fails(*_: Any) -> None:
        raise ValueError("no")

    monkeypatch.setattr(page, "_give", fails)
    body = {"op": "choose", "task": "chat", "source": "ep-1", "model": "b", "recall": "off"}
    assert (await page.act(body))["error"]["code"] == "other"
    assert svc.settings.memory.embeddings == "auto"


async def test_signing_out_asks_when_the_standin_is_on_the_internet(
    moved: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    svc.connections.set_embeddings({"mode": "auto", "model": "", "base_url": "", "api_key": ""})
    far = svc.settings.llm.model_copy(
        update={"provider": "openai", "model": "b", "base_url": GATE, "api_key": "k"}
    )
    monkeypatch.setattr(page, "_spare", lambda: far)
    body = {"op": "remove", "provider": "chatgpt", "tasks": ["chat"]}
    assert (await page.act(body))["error"]["code"] == "consent" and svc.chatgpt.signed_in()
    view = await page.act({**body, "recall": "off"})
    assert view["error"] is None and not svc.chatgpt.signed_in()
    assert _task(view, "recall")["state"] == "off"


async def test_automatic_recall_on_the_internet_takes_a_real_yes(moved: Any) -> None:
    svc, _, ollama, _ = moved
    svc.settings.llm.provider, svc.settings.llm.base_url = "openai", GATE
    body = {"op": "choose", "task": "recall", "source": ""}
    for no in (None, "false", "true", 1):
        view = await svc.models_page.act({**body, "consent": no})
        assert view["error"]["code"] == "consent"
    assert svc.settings.memory.embedding_base_url == ollama.url


async def test_a_new_address_takes_the_memories_along_only_after_a_yes(
    moved: Any, hosts: Any
) -> None:
    svc, _, ollama, _ = moved
    page, started = svc.models_page, _reads(svc.models_page)
    far = "https://far.example/v1"
    body = {"op": "change", "provider": "slot:recall", "address": far}
    rows = svc.connections.endpoints.rows()
    view = await page.act(body)
    assert view["error"] == {"code": "consent", "detail": "far.example"}
    # refused means untouched: no new row, no question to the new address
    assert svc.connections.endpoints.rows() == rows and page._texts_go() == ollama.url

    # another server at home: no question, but every memory again
    second = hosts(["qwen3-embedding:0.6b"])
    view = await page.act({**body, "address": second.url})
    assert view["error"] is None and started == [second.url]
    pid = _task(view, "recall")["source"]
    # a new name moves nothing
    await page.act({"op": "change", "provider": pid, "label": "Box"})
    assert started == [second.url]

    async def listed(*_: Any) -> list[str]:
        return ["qwen3-embedding:0.6b"]

    svc.connections.endpoints._models_for = listed
    view = await page.act({**body, "provider": pid, "consent": True})
    assert view["error"] is None and started == [second.url, far]
    # from one server on the internet to another it asks again, on the same server it does not
    assert (await page.act({**body, "provider": pid, "address": "https://else.example/v1"}))[
        "error"
    ]["code"] == "consent"
    view = await page.act({**body, "provider": pid, "address": "https://far.example/v2"})
    assert view["error"] is None and len(started) == 2
    other = "https://else.example/v1"
    view = await page.act({**body, "provider": pid, "address": other, "recall": "off"})
    assert view["error"] is None and _provider(view, pid)["address"] == other
    assert _task(view, "recall")["state"] == "off" and len(started) == 2


async def test_a_new_address_of_the_chat_takes_an_automatic_search_along(moved: Any) -> None:
    svc, _, _, _ = moved
    page, started = svc.models_page, _reads(svc.models_page)
    svc.connections.set_llm({"endpoint": "ep-1", "model": "b"})
    svc.connections.set_embeddings({"mode": "auto", "model": "", "base_url": "", "api_key": ""})
    body = {"op": "change", "provider": "ep-1", "address": "https://far.example/v1"}
    assert (await page.act(body))["error"]["code"] == "consent"

    async def listed(*_: Any) -> list[str]:
        return ["b"]

    svc.connections.endpoints._models_for = listed
    view = await page.act({**body, "consent": True})
    assert view["error"] is None and started == ["https://far.example/v1"]


async def test_a_new_recall_model_reads_every_memory_in_again(moved: Any) -> None:
    svc, _, ollama, _ = moved
    for i in range(40):
        svc.app.memory.add(f"fact number {i} about harbour {i * 7}")
    ollama.models.append("nomic-embed-text")
    page = svc.models_page
    view = await page.act({"op": "check", "provider": "slot:recall"})
    for _ in range(300):
        if (_provider(page.view(), "slot:recall")["check"] or {}).get("state") == "ok":
            break
        await asyncio.sleep(0.02)
    ollama.asked.clear()
    view = await page.act(
        {"op": "choose", "task": "recall", "source": "slot:recall", "model": "nomic-embed-text"}
    )
    assert view["error"] is None and view["recall"]["state"] == "running"
    done = await _read(page)
    assert (done["state"], done["done"], done["total"], done["indexed"]) == ("done", 40, 40, 40)
    sent = [t for p, _, b in ollama.asked if p == "/v1/embeddings" for t in b["input"]]
    assert len(sent) == 40 and _task(page.view(), "recall")["state"] == "ok"

    ollama.down = True
    await page.act({"op": "recall"})
    failed = await _read(page)
    assert failed["state"] == "failed" and failed["done"] == 0


async def test_a_check_says_what_is_wrong(moved: Any) -> None:
    svc, _, ollama, _ = moved
    page = svc.models_page
    await page.act({"op": "check", "task": "recall"})
    assert (await _settled(page, "recall"))["state"] == "ok"
    ollama.key = "now-wanted"
    await page.act({"op": "check", "task": "recall"})
    row = await _settled(page, "recall")
    assert (row["state"], row["code"]) == ("failed", "key")


async def test_connect_use_and_remove(moved: Any, hosts: Any) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    house = hosts(["llama3.1", "flux-1", "bge-m3"], "k-house")
    view = await page.act({"op": "connect", "address": house.url, "key": "wrong"})
    assert view["error"]["code"] == "key" and len(view["providers"]) == 4
    view = await page.act(
        {"op": "connect", "address": house.url, "key": "k-house", "label": "House"}
    )
    assert view["error"] is None
    row = next(p for p in view["providers"] if p["label"] == "House")
    assert row["models"][1] == {"id": "flux-1", "for": {"image": "yes"}}
    assert (await page.act({"op": "connect", "address": house.url}))["error"]["code"] == "known"

    for task, model in (("background", "llama3.1"), ("image", "flux-1"), ("recall", "bge-m3")):
        view = await page.act({"op": "choose", "task": task, "source": row["id"], "model": model})
        assert view["error"] is None, view["error"]
    await _read(page)
    await page.act({"op": "check", "task": "background"})
    assert (await _settled(page, "background"))["state"] == "ok"
    # a picture costs money: only the list is asked
    house.asked.clear()
    await page.act({"op": "check", "task": "image"})
    image = await _settled(page, "image")
    assert (image["state"], image["code"]) == ("ok", "listed_only")
    assert set(house.paths()) == {"/v1/models"}

    used = _provider(page.view(), row["id"])["tasks"]
    assert set(used) == {"background", "image", "recall"}
    view = await page.act({"op": "remove", "provider": row["id"]})
    assert view["error"]["code"] == "in_use" and _task(view, "image")["source"] == row["id"]
    view = await page.act({"op": "remove", "provider": row["id"], "tasks": used})
    assert view["error"] is None and row["id"] not in {p["id"] for p in view["providers"]}
    # the background follows the default; the memories go nowhere nobody chose
    assert _task(view, "background")["source"] == ""
    assert _task(view, "recall")["state"] == "off"
    assert not [n for n in svc.app.vault.names() if row["id"][3:].upper() in n]


async def test_a_new_address_does_not_get_the_old_key(moved: Any, hosts: Any) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    one, two = hosts(["llama3.1"], "k-one"), hosts(["llama3.1"])
    await page.act({"op": "connect", "address": one.url, "key": "k-one"})
    pid = svc.connections.endpoints.id_for(one.url)
    view = await page.act({"op": "change", "provider": pid, "address": two.url})
    assert view["error"] is None and _provider(view, pid)["key"] == "none"
    assert two.asked and all(bearer == "" for _, bearer, _ in two.asked)


async def test_signing_out_leaves_the_chat_to_the_standin(moved: Any) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    view = await page.act({"op": "remove", "provider": "chatgpt", "tasks": ["chat"]})
    assert view["error"] is None and not svc.chatgpt.signed_in()
    assert (_task(view, "chat")["source"], _task(view, "chat")["model"]) == ("", "qwen3:8b")


async def test_a_sign_in_given_up_is_no_failure(
    moved: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    status = svc.chatgpt.status()

    def said(code: str) -> str:
        monkeypatch.setattr(
            svc.chatgpt, "status", lambda: {**status, "error": "why", "error_code": code}
        )
        return page.view()["signin"]["error"]

    assert (said("cancelled"), said("error")) == ("", "why")

    def refuse(url: str) -> None:
        raise ChatGPTError("bad_callback", "no code in it")

    monkeypatch.setattr(svc.chatgpt, "callback", refuse)
    view = await page.act({"op": "signin", "url": "http://localhost:1455/?x"})
    assert view["error"]["code"] == "callback"


async def test_the_background_model_counts_without_a_shared_address(moved: Any) -> None:
    svc, _, _, _ = moved
    svc.settings.server.share_url = ""
    svc.swap_background_llm()
    llm: Any = svc.background_llm()
    assert getattr(llm, "inner", llm).settings.base_url == GATE
    # without a stand-in, none is promised
    assert _task(svc.models_page.view(), "background")["standin"] is None


def test_the_same_page_for_the_web_and_the_other_devices(moved: Any) -> None:
    svc, _, _, _ = moved
    client = TestClient(create_app(svc.settings, svc))
    web = {"Authorization": "Bearer secret-token"}
    gate = {"Authorization": f"Bearer {svc.roles.key()}"}
    assert client.get("/api/models/page").status_code == 401
    assert client.get("/models/v1/page").status_code == 401
    svc.models_page._read_at = time.monotonic()  # nothing is read meanwhile
    one = client.get("/api/models/page?standin=1", headers=web).json()
    assert client.get("/models/v1/page?speech=1&standin=1", headers=gate).json() == one
    # an app that has no words for the newer tasks does not get them
    speech = client.get("/models/v1/page?speech=1", headers=gate).json()["tasks"]
    assert {t["id"] for t in one["tasks"]} - {t["id"] for t in speech} == {"standin"}
    older = client.get("/models/v1/page", headers=gate).json()["tasks"]
    assert {t["id"] for t in speech} - {t["id"] for t in older} == {"listen", "speak"}
    body = {"op": "choose", "task": "background", "source": "", "model": ""}
    assert client.post("/models/v1/page", headers=gate, json=body).json()["error"] is None
    assert client.post("/models/v1/page", headers=gate, json={"op": "x"}).status_code == 400
    assert client.post("/api/models/page", headers=web, json={"op": "x"}).status_code == 400
    # an app from before the page reads the same choice where it always did
    roles = client.get("/api/models/roles", headers=web).json()["roles"]
    assert roles["background"]["chosen"] is False and roles["chat"]["source"] == "chatgpt"


def test_an_older_app_is_not_offered_what_cannot_talk(moved: Any) -> None:
    svc, _, _, _ = moved
    endpoints = svc.connections.endpoints
    rows = endpoints.rows()
    endpoints._write([{**rows[0], "models": ["b", "bge-m3", "flux-1", "llama3.1"]}])
    choice = next(c for c in svc.roles.view()["choices"] if c["source"] == "ep-1")
    assert choice["models"] == ["b", "llama3.1"]


@pytest.mark.parametrize(
    ("address", "where"),
    [
        ("http://127.0.0.1:11434/v1", "here"),
        ("http://localhost:1234/v1", "here"),
        ("http://192.168.7.9:8000/v1", "home"),
        ("http://[fd00::5]:8000/v1", "home"),
        ("http://box.lan:8000/v1", "home"),
        ("http://box:8000/v1", "home"),
        ("https://api.example.com/v1", "internet"),
        ("http://8.8.8.8/v1", "internet"),
        ("http://192.168.evil.example/v1", "internet"),
    ],
)
def test_where_an_address_is(address: str, where: str) -> None:
    assert place(address) == where


async def test_speech_is_off_until_it_is_chosen_and_says_where_it_goes(moved: Any) -> None:
    from test_speech import tone

    svc, _, _, config = moved
    page = svc.models_page
    rows = svc.connections.endpoints.rows()
    models = ["b", "whisper-1", "whisper-large-v3", "tts-1"]
    svc.connections.endpoints._write([{**rows[0], "models": models}])
    listen, speak = (_task(page.view(), t) for t in ("listen", "speak"))
    assert (listen["model"], speak["model"], speak["voices"]) == ("", "", [])
    assert not svc.voice.can("listen")
    # what is said goes to somebody else's machine: that is asked first
    body = {"op": "choose", "task": "listen", "source": "ep-1", "model": "whisper-1"}
    assert (await page.act(body))["error"] == {"code": "consent", "detail": "Gate"}
    assert not svc.voice.can("listen")
    view = await page.act({**body, "consent": True})
    assert view["error"] is None and svc.voice.can("listen")
    assert (_task(view, "listen")["source"], _task(view, "listen")["model"]) == (
        "ep-1",
        "whisper-1",
    )
    # another model of the same service was agreed to already
    view = await page.act({**body, "model": "whisper-large-v3"})
    assert view["error"] is None

    asked: list[tuple[str, bytes]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path, request.content))
        if request.url.path.endswith("/voices"):
            return httpx.Response(200, json={"voices": ["anna", {"id": "ben"}]})
        if request.url.path.endswith("/transcriptions"):
            return httpx.Response(200, json={"text": ""})
        return httpx.Response(200, content=tone(0.1))

    page.transport = httpx.MockTransport(answer)
    body = {"op": "choose", "task": "speak", "source": "ep-1", "model": "tts-1", "consent": True}
    await page.act(body)
    view = await page.act({"op": "voice", "voice": "anna", "speed": 1.25})
    assert (_task(view, "speak")["voice"], _task(view, "speak")["speed"]) == ("anna", 1.25)
    for task in ("listen", "speak"):
        assert await page._try_task(task) == ("answers", "")
    assert _task(page.view(), "speak")["voices"] == ["anna", "ben"]
    assert b'"anna"' in asked[-1][1]
    # both stand after a restart
    again = MuseService(load_settings(config))
    assert again.voice.can("listen") and again.settings.speak.voice == "anna"
    # another service has other voices, and off is off
    view = await page.act({**body, "source": "", "model": ""})
    assert not svc.voice.can("speak") and _task(view, "speak")["voice"] == ""


async def test_a_model_that_does_not_hear_is_not_offered_for_it(moved: Any) -> None:
    page = moved[0].models_page
    endpoints = moved[0].connections.endpoints
    endpoints._write([{**endpoints.rows()[0], "models": ["b", "bge-m3"]}])
    body = {"op": "choose", "task": "listen", "source": "ep-1", "model": "bge-m3", "consent": True}
    assert (await page.act(body))["error"]["code"] == "unfit"


# ---------------------------------------------------------------- who steps in


async def test_another_model_can_step_in(moved: Any) -> None:
    svc, _, ollama, _ = moved
    page = svc.models_page
    row = _task(page.view(), "standin")
    assert (row["source"], row["automatic"]["model"], row["state"]) == ("", "qwen3:8b", "untried")
    view = await page.act({"op": "choose", "task": "standin", "source": "ep-1", "model": "b"})
    assert view["error"] is None and svc.connections.data["standin_model"]["source"] == "ep-1"
    # the background is on the very same model: it cannot step in for itself
    assert _task(view, "chat")["standin"] == {"provider": "Gate", "model": "b"}
    assert _task(view, "background")["standin"] is None
    assert "standin" in _provider(view, "ep-1")["tasks"]
    assert [t[2].model for t in svc.roles._targets("chat")] == ["gpt-5.2-codex", "b"]
    assert [t[2].model for t in svc.roles._targets("background")] == ["b"]
    # a model that only compares texts cannot
    refused = await page.act(
        {
            "op": "choose",
            "task": "standin",
            "source": "slot:recall",
            "model": "qwen3-embedding:0.6b",
        }
    )
    assert refused["error"]["code"] == "unfit"
    # the file's own model is the same as no choice
    view = await page.act(
        {"op": "choose", "task": "standin", "source": "file", "model": "qwen3:8b"}
    )
    assert view["error"] is None and "standin_model" not in svc.connections.data
    assert _task(view, "chat")["standin"]["model"] == "qwen3:8b"
    assert ollama.asked == []


async def test_it_steps_in_for_the_files_model_too_and_goes_with_its_provider(moved: Any) -> None:
    svc, local, _, config = moved
    page = svc.models_page
    svc.roles.allow_internet(True)  # from the file's model at home to the gateway
    await page.act({"op": "choose", "task": "chat", "source": "", "model": ""})
    assert svc.roles.route("chat") is None
    await page.act({"op": "choose", "task": "standin", "source": "ep-1", "model": "b"})
    route = svc.roles.route("chat")
    assert route is not None and route.model == "chat"
    assert [t[2].model for t in svc.roles._targets("chat")] == ["qwen3:8b", "b"]
    assert [t[2].model for t in svc.roles._targets("qwen3:8b")] == ["qwen3:8b"]
    # after a restart as well
    again = MuseService(load_settings(config))
    assert again.app.llm.settings.model == "chat"
    row = _task(page.view(), "chat")
    assert (row["source"], row["model"], row["standin"]["model"]) == ("", "qwen3:8b", "b")
    # without its provider the file's model steps in again
    tasks = _provider(page.view(), "ep-1")["tasks"]
    view = await page.act({"op": "remove", "provider": "ep-1", "tasks": tasks})
    assert view["error"] is None and svc.roles.steps_in().model == "qwen3:8b"
    assert local.asked == []


def test_nothing_steps_in_without_the_shared_address(moved: Any) -> None:
    svc, _, _, _ = moved
    svc.settings.server.share_url = ""
    svc.connections.data["standin_model"] = {"source": "ep-1", "model": "b"}
    assert "standin" not in {t["id"] for t in svc.models_page.view()["tasks"]}
    assert svc.roles.steps_in().model == "qwen3:8b"


# ---------------------------------------------------------------- the lists by themselves


async def test_a_provider_handed_over_without_models_gets_its_list_here(moved: Any) -> None:
    """The iPhone hands its old providers over and asks none of them for models."""
    svc, *_ = moved
    _keep_inside(svc, {"handed.example": ["m-1", "m-2"]})
    pid = svc.connections.endpoints.put_synced(
        "record",
        label="Handed over",
        base_url="https://handed.example/v1",
        api_key="k-handed",
        models=[],
        origin={"url": "https://handed.example/v1", "fields": {}},
    )
    assert svc.app.vault.resolve(svc.connections.endpoints.get(pid)["api_key"]) == "k-handed"
    view = await _lists_read(svc.models_page)
    assert [m["id"] for m in _provider(view, pid)["models"]] == ["m-1", "m-2"]


async def test_opening_the_page_reads_the_lists_and_does_not_wait(moved: Any) -> None:
    svc, local, ollama, _ = moved
    page = svc.models_page
    asked = _keep_inside(svc, {"gateway.example": ["b", "new-1"]})
    before = json.loads(json.dumps(svc.connections.data))
    first = page.opened()
    assert first["reading"] is True and [m["id"] for m in _provider(first, "ep-1")["models"]] == [
        "b"
    ]
    await asyncio.wait_for(page._reading, 10)
    view = page.opened()  # just read: not again
    assert view["reading"] is False
    assert [m["id"] for m in _provider(view, "ep-1")["models"]] == ["b", "new-1"]
    assert _provider(view, "ep-1")["list"]["at"] > 0
    count = len(asked)
    page.opened()
    await asyncio.sleep(0)
    assert len(asked) == count
    # only lists, never a model
    assert set(local.paths()) | set(ollama.paths()) == {"/v1/models"}
    assert not [a for a in asked if "completions" in a or "embeddings" in a or "responses" in a]
    # and no choice is another one now
    for key in ("llm", "background_model", "embeddings"):
        assert svc.connections.data[key] == before[key]


async def test_a_provider_that_is_away_keeps_its_list(moved: Any) -> None:
    svc, local, _, config = moved
    page = svc.models_page
    lists: dict[str, Any] = {"gateway.example": ["b", "c"]}
    _keep_inside(svc, lists)
    local.models.append("extra")
    await _lists_read(page)
    lists["gateway.example"], local.down = 503, True
    view = await _lists_read(page)
    gate, file = _provider(view, "ep-1"), _provider(view, "file")
    assert [m["id"] for m in gate["models"]] == ["b", "c"] and gate["list"]["code"] == "other"
    assert gate["list"]["at"] > 0
    assert {m["id"] for m in file["models"]} == {"qwen3:8b", "extra"}
    # the list of a provider that only stands in the file is still known after a restart
    again = MuseService(load_settings(config)).models_page.view()
    assert {m["id"] for m in _provider(again, "file")["models"]} == {"qwen3:8b", "extra"}


async def test_typed_names_stay_when_a_list_is_read(moved: Any) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    _keep_inside(svc, {"typed.example": ["listed"]})
    body = {"op": "connect", "address": "https://typed.example/v1", "models": "mine"}
    assert (await page.act(body))["error"] is None
    view = await _lists_read(page)
    row = next(p for p in view["providers"] if p["address"] == "https://typed.example/v1")
    assert {m["id"] for m in row["models"]} == {"mine", "listed"}


async def test_a_missing_model_is_told_once(moved: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    svc, _, _, config = moved
    page = svc.models_page
    lists: dict[str, Any] = {"gateway.example": 503}
    _keep_inside(svc, lists)
    told: list[tuple[str, str]] = []
    night = [True]

    def notify(title: str, body: str, **_: Any) -> None:
        told.append((title, body))

    for one in (svc,):
        monkeypatch.setattr(type(one.push), "reachable", property(lambda _: True))
        monkeypatch.setattr(type(one.profile), "in_quiet_hours", lambda *_: night[0])
        monkeypatch.setattr(one.push, "notify", notify)
    # a provider that does not answer says nothing about its models
    assert _task(await _lists_read(page), "background")["unlisted"] is False
    lists["gateway.example"] = ["c"]
    view = await _lists_read(page)
    row = _task(view, "background")
    assert row["unlisted"] is True and row["model"] == "b"  # still chosen
    assert told == []  # not at night
    night[0] = False
    page.tick()
    assert len(told) == 1 and "b (Gate)" in told[0][1]
    for _ in range(2):
        await _lists_read(page)
    assert len(told) == 1
    # it comes back and goes again: known already, also after a restart
    lists["gateway.example"] = ["b"]
    assert _task(await _lists_read(page), "background")["unlisted"] is False
    again = MuseService(load_settings(config))
    monkeypatch.setattr(again.push, "notify", notify)
    lists["gateway.example"] = ["c"]
    _keep_inside(again, lists)
    assert _task(await _lists_read(again.models_page), "background")["unlisted"] is True
    assert len(told) == 1


async def test_what_ollama_names_with_its_tag_is_not_missing(moved: Any) -> None:
    svc, _, ollama, _ = moved
    svc.settings.memory.embedding_model = "bge-m3"
    ollama.models[:] = ["bge-m3:latest"]
    assert _task(await _lists_read(svc.models_page), "recall")["unlisted"] is False


async def test_the_daily_reading_comes_by_itself(moved: Any) -> None:
    svc, _, _, _ = moved
    page = svc.models_page
    page.tick()
    assert page._reading is None  # not in the first minute
    page._made_at -= 61
    page.tick()
    first = page._reading
    assert first is not None
    await asyncio.wait_for(first, 10)
    page.tick()
    assert page._reading is first
    page._read_at -= 86_401
    page.tick()
    assert page._reading is not first
    await page.close()


async def test_the_chatgpt_list_is_asked_with_the_sign_in(moved: Any) -> None:
    svc, _, _, _ = moved
    listed = [{"slug": "gpt-new"}, {"slug": "gpt-5.2-codex"}, {"slug": "x", "visibility": "hide"}]

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": listed})

    svc.chatgpt.http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    view = await _lists_read(svc.models_page)
    ids = [m["id"] for m in _provider(view, "chatgpt")["models"]]
    assert ids == ["gpt-new", "gpt-5.2-codex"]


async def test_the_chat_can_think_longer_with_the_chatgpt_plan(moved: Any) -> None:
    svc, _, _, _ = moved
    levels = [{"effort": "low"}, {"effort": "high"}, {"effort": "ultra"}]
    rows = [{"slug": "gpt-5.2-codex", "supported_reasoning_levels": levels}, {"slug": "gpt-new"}]
    answer = httpx.MockTransport(lambda r: httpx.Response(200, json={"models": rows}))
    svc.chatgpt.http = httpx.AsyncClient(transport=answer)
    page = svc.models_page
    view = await _lists_read(page)
    assert _task(view, "chat")["effort"]["levels"] == ["low", "high"]
    assert "effort" not in _task(view, "background")
    view = await page.act({"op": "effort", "level": "max"})
    assert view["error"]["code"] == "no_level"
    view = await page.act({"op": "effort", "level": "high"})
    assert _task(view, "chat")["effort"]["chosen"] == "high"
    slot = svc.roles._targets("chat")[0][2]
    assert slot.extra_body == {"reasoning_effort": "high"}
    view = await page.act({"op": "effort", "level": ""})
    assert _task(view, "chat")["effort"]["chosen"] == ""
    assert "chat_effort" not in svc.connections.data


async def test_openai_naming_just_the_built_in_models_is_an_answer(moved: Any) -> None:
    from nanomuse.llm.chatgpt import BUILTIN_MODELS

    svc, _, _, _ = moved
    status = 200

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"models": [{"slug": m} for m in BUILTIN_MODELS]})

    svc.chatgpt.http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    view = await _lists_read(svc.models_page)
    assert _provider(view, "chatgpt")["list"]["code"] == ""
    # and no answer is still told apart from it
    svc.chatgpt.shared()[2]._cached = []
    status = 503
    view = await _lists_read(svc.models_page)
    assert _provider(view, "chatgpt")["list"]["code"] == "unreachable"


async def test_a_failure_in_use_shows_on_the_page(moved: Any) -> None:
    from nanomuse.speech.client import SpeechError

    svc, _, _, _ = moved
    page = svc.models_page
    svc.settings.listen.model, svc.settings.listen.base_url = "whisper-1", GATE
    with pytest.raises(SpeechError), page.using("listen"):
        raise SpeechError("unreachable", "no route")
    row = _task(page.view(), "listen")
    assert (row["state"], row["code"]) == ("failed", "unreachable")
    with pytest.raises(SpeechError), page.using("listen"):
        raise SpeechError("too_large")
    with page.using("listen"):
        pass
    assert _task(page.view(), "listen")["state"] == "ok"


async def test_the_search_offers_the_range_of_the_known_servers(
    moved: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nanomuse.server import local_models

    svc, _, _, _ = moved
    scan = svc.models_page.scan
    scan.addresses = lambda: [ipaddress.IPv4Address("172.18.0.2")]
    monkeypatch.setattr(local_models, "in_container", lambda: True)
    assert svc.models_page.view()["scan"]["own"] == ["172.18.0.0/24"]
    rows = svc.connections.endpoints.rows()
    for i, host in enumerate(("192.168.7.9", "10.1.2.3", "192.168.7.20", "172.18.0.1", "8.8.8.8")):
        rows.append({"id": f"ep-h{i}", "base_url": f"http://{host}:11434/v1", "models": ["m"]})
    svc.connections.endpoints._write(rows)
    view = svc.models_page.view()["scan"]
    assert view["own"] == ["192.168.7.0/24", "10.1.2.0/24", "172.18.0.0/24"]
    assert view["near"] == ["192.168.7.0/24", "10.1.2.0/24"]
    scan.ports = {}
    scan.start("")
    assert scan.range == "192.168.7.0/24"
    await scan.stop()


async def test_the_voices_of_a_model_on_ollama(moved: Any) -> None:
    """Ollama has no list of voices of its own: it says them of the model."""
    from test_speech import tone

    svc, _, _, _ = moved
    page = svc.models_page
    box = "http://192.0.2.9:11434/v1"
    endpoints = svc.connections.endpoints
    row = {"id": "ep-o", "label": "Box", "base_url": box, "models": ["phonon:40m-de", "kokoro"]}
    endpoints._write([*endpoints.rows(), row])
    spoken: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if request.url.path == "/api/show":
            phonon = body["model"] == "phonon:40m-de"
            facts = {
                "voices": ["Annika", "default", "Jule"] if phonon else ["af_sky"],
                "details": {"family": "gradium_phonon_tts" if phonon else "kokoro"},
            }
            return httpx.Response(200, json=facts)
        if request.url.path.endswith("/audio/speech"):
            spoken.append(body)
            return httpx.Response(200, content=tone(0.1))
        return httpx.Response(404)

    page.transport = svc.voice.transport = httpx.MockTransport(answer)
    body = {"op": "choose", "task": "speak", "source": "ep-o", "consent": True}
    view = _task(await page.act({**body, "model": "phonon:40m-de"}), "speak")
    # without a check, and "default" is what no choice means anyway
    assert view["voices"] == ["Annika", "Jule"] and view["voice"] == ""
    assert view["has_speed"] is False
    view = _task(await page.act({**body, "model": "kokoro"}), "speak")
    assert view["voices"] == ["af_sky"] and view["has_speed"] is True
    # after a restart they come with the lists
    page._voices.clear()
    assert _task(await _lists_read(page), "speak")["voices"] == ["af_sky"]
    # a voice is tried without being saved, and a failure of it is none of the saved one's
    await svc.voice.speak("Hello.", voice="af_bella", speed=1.5)
    assert (spoken[-1]["voice"], spoken[-1]["speed"]) == ("af_bella", 1.5)
    assert svc.settings.speak.voice == "" and "speak" not in page._checks


async def test_a_saved_speed_does_not_silence_a_voice_without_one(moved: Any) -> None:
    from test_speech import tone

    svc, _, _, config = moved
    page = svc.models_page
    endpoints = svc.connections.endpoints
    box = "http://192.0.2.19:11434/v1"
    row = {"id": "ep-o", "label": "Box", "base_url": box, "models": ["phonon:40m-de", "kokoro"]}
    endpoints._write([*endpoints.rows(), row])
    spoken: list[tuple[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if not request.url.path.endswith("/audio/speech"):
            return httpx.Response(404)  # nobody says that this voice has one speed only
        spoken.append((body["model"], body.get("speed")))
        if body["model"] == "phonon:40m-de" and "speed" in body:
            return httpx.Response(400, text="only speed 1 is supported")
        return httpx.Response(200, content=tone(0.1))

    page.transport = svc.voice.transport = httpx.MockTransport(answer)
    choose = {"op": "choose", "task": "speak", "source": "ep-o", "consent": True}
    await page.act({**choose, "model": "kokoro"})
    await page.act({"op": "voice", "voice": "", "speed": 1.25})
    await page.act({**choose, "model": "phonon:40m-de"})
    # reading aloud, which learns it, and the check
    assert (await svc.voice.speak("Hello."))[0]
    assert await page._try_task("speak") == ("answers", "")
    assert spoken == [("phonon:40m-de", s) for s in (1.25, None, None)]
    # the check learns it by itself as well
    speech_client._refused.clear()
    assert await page._try_task("speak") == ("answers", "")
    # the speed is still there for a voice that has one, also after a restart
    assert MuseService(load_settings(config)).settings.speak.speed == 1.25
    await page.act({**choose, "model": "kokoro"})
    await svc.voice.speak("Hello.")
    assert spoken[-1] == ("kokoro", 1.25)


def test_the_page_says_what_the_models_were_asked(moved: Any) -> None:
    svc, page = moved[0], moved[0].models_page
    file = svc.settings.data_dir / usage_log.FILE
    assert page.view()["usage"] == {}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    for calls in (1, 2):
        with file.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"ts": now, "model": "m", "kind": "chat", "in": 5}) + "\n")
        assert page.view()["usage"]["week"]["each"][0]["calls"] == calls

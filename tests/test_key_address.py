"""A key goes to the server it was given for and to no other one."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nanomuse.config import (
    LLMSettings,
    MemorySettings,
    Settings,
    load_settings,
    same_server,
)
from nanomuse.memory.embeddings import Embedder, embedding_target
from nanomuse.server.service import MuseService

LOCAL = "http://192.0.2.5:8000/v1"
OTHER = "https://gateway.example/v1"


@pytest.fixture(autouse=True)
def _no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def load(tmp_path: Path, toml: str, app: dict[str, Any]) -> Settings:
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    (data / "app-settings.json").write_text(json.dumps(app))
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{data.as_posix()}"\n'
        f'[llm]\nmodel = "qwen"\nbase_url = "{LOCAL}"\napi_key = "k-local"\n'
        'extra_headers = {{ X-User = "u" }}\n'.replace("{{", "{").replace("}}", "}")
        + toml
    )
    return load_settings(config)


def test_same_server() -> None:
    assert same_server("https://a.example/v1", "https://A.example:443/other")
    assert not same_server("https://a.example/v1", "http://a.example/v1")
    assert not same_server("https://a.example/v1", "https://a.example.org/v1")
    assert not same_server("http://a.example:1/v1", "http://a.example:2/v1")
    assert not same_server("", "") and not same_server(None, None)


# ----------------------------------------------------------------------------- recall by meaning
@pytest.mark.parametrize("provider", ["chatgpt", "gemini_oauth"])
async def test_a_sign_in_has_no_embeddings_and_nothing_is_asked(provider: str) -> None:
    llm = LLMSettings(provider=provider, model="m", api_key="k-local")
    e = Embedder(MemorySettings(embeddings="on"), llm)
    assert e.client is None and e.base_url == "" and not e.usable
    e.reset()
    assert not e.usable and await e.embed(["a memory"]) is None
    assert "embedding_base_url" in e.reason
    await e.close()
    own = Embedder(MemorySettings(embedding_base_url="http://127.0.0.1:11434/v1"), llm)
    assert own.usable and own.client is not None and own.client.api_key == "EMPTY"


def test_the_chat_key_stays_with_the_chat_server() -> None:
    llm = LLMSettings(base_url=LOCAL, api_key="k-local")
    assert embedding_target(MemorySettings(), llm) == (LOCAL, "k-local")
    assert embedding_target(MemorySettings(embedding_base_url=OTHER), llm) == (OTHER, "")
    # another path of the same server is still that server
    same = "http://192.0.2.5:8000/embed/v1"
    assert embedding_target(MemorySettings(embedding_base_url=same), llm) == (same, "k-local")
    # a key without an address follows no chat model
    alone = MemorySettings(embedding_api_key="k-emb")
    assert embedding_target(alone, llm) == (LOCAL, "k-local")


def test_a_catalogue_provider_is_asked_at_its_own_address() -> None:
    base, key = embedding_target(MemorySettings(), LLMSettings(provider="bailian", api_key="k-q"))
    assert "openai.com" not in base and base and key == "k-q"


# ----------------------------------------------------------------------------- the settings files
def test_the_files_key_does_not_follow_the_app_elsewhere(tmp_path: Path) -> None:
    s = load(tmp_path, "", {"llm": {"provider": "chatgpt", "model": "gpt", "base_url": ""}})
    assert s.llm.base_url is None and s.llm.api_key == "" and s.llm.extra_headers == {}
    assert s.file_llm is not None and s.file_llm.api_key == "k-local"

    keyless = {"provider": "openai", "model": "m", "base_url": OTHER, "api_key": ""}
    s = load(tmp_path, "", {"llm": keyless})
    assert s.llm.base_url == OTHER and s.llm.api_key == "" and s.llm.extra_headers == {}

    # another model on the file's own server keeps the file's key
    s = load(tmp_path, "", {"llm": {"model": "other"}})
    assert s.llm.model == "other" and s.llm.api_key == "k-local"
    assert s.llm.extra_headers == {"X-User": "u"}


def test_a_slots_key_does_not_follow_the_app_elsewhere(tmp_path: Path) -> None:
    toml = (
        '[memory]\nembedding_base_url = "https://emb.example/v1"\nembedding_api_key = "k-emb"\n'
        '[gui]\nmodel = "eye"\nbase_url = "https://eye.example/v1"\napi_key = "k-eye"\n'
        '[image]\nmodel = "pic"\nbase_url = "https://pic.example/v1"\napi_key = "k-pic"\n'
    )
    s = load(tmp_path, toml, {"embeddings": {"mode": "on"}, "gui": {"model": "eye2"}})
    assert s.memory.embedding_api_key == "k-emb" and s.gui.api_key == "k-eye"
    moved = {"base_url": OTHER}
    s = load(tmp_path, toml, {"embeddings": moved, "gui": moved, "image": moved})
    assert (s.memory.embedding_api_key, s.gui.api_key, s.image.api_key) == ("", "", "")


def test_a_key_alone_in_the_file_is_for_the_files_model(tmp_path: Path) -> None:
    toml = '[memory]\nembedding_api_key = "k-emb"\n'
    s = load(tmp_path, toml, {"llm": {"provider": "chatgpt", "model": "gpt"}})
    assert embedding_target(s.memory, s.llm) == (LOCAL, "k-emb")


# ----------------------------------------------------------------------------- the service
@pytest.fixture()
def svc(settings: Settings) -> MuseService:
    settings.llm = LLMSettings(model="qwen", base_url=LOCAL, api_key="k-local")
    settings.file_llm = settings.llm.model_copy(deep=True)
    return MuseService(settings)


def test_the_first_choice_in_the_app_leaves_the_files_key(svc: MuseService) -> None:
    conn = svc.connections
    conn.set_llm({"provider": "openai", "model": "m", "base_url": OTHER})
    assert svc.settings.llm.base_url == OTHER and svc.settings.llm.api_key == ""
    conn.set_llm({"provider": "chatgpt", "model": "gpt"})
    assert svc.app.embedder is not None and svc.app.embedder.client is None
    view = conn.view()["embeddings"]
    assert view["effective_base_url"] == "" and view["available"] is False


async def test_a_new_address_for_recall_drops_the_old_key(svc: MuseService) -> None:
    conn = svc.connections
    view = conn.set_embeddings({"base_url": "https://emb.example/v1", "api_key": "k-emb"})
    assert view["key_source"] == "vault"
    assert conn.set_embeddings({"mode": "on"})["key_source"] == "vault"
    assert conn.set_embeddings({"base_url": OTHER})["key_source"] == "none"
    assert svc.app.embedder is not None and svc.app.embedder.client is not None
    assert svc.app.embedder.client.api_key == "EMPTY"
    # a key typed without an address is for the model's server, also after the model changed
    view = conn.set_embeddings({"base_url": "", "api_key": "k-emb"})
    assert view["base_url"] == LOCAL
    conn.set_embeddings({"base_url": "", "api_key": ""})
    conn.set_llm({"provider": "chatgpt", "model": "gpt"})
    with pytest.raises(ValueError, match="address"):
        conn.set_embeddings({"api_key": "k-emb"})


def test_a_slots_key_goes_when_its_provider_does(svc: MuseService) -> None:
    conn = svc.connections
    for set_slot in (conn.set_gui, lambda b: conn.set_media("image", b)):
        set_slot({"model": "a", "base_url": "https://a.example/v1", "api_key": "k-a"})
        assert set_slot({"model": "b"})["key_source"] == "vault"
        assert set_slot({"base_url": OTHER})["key_source"] == "none"


def test_the_hands_do_not_fall_back_to_openai(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[LLMSettings] = []
    monkeypatch.setattr("nanomuse.app.create_llm", lambda s, **_: built.append(s))
    s = svc.settings
    s.gui.model = "eye"
    s.llm = LLMSettings(provider="chatgpt", model="gpt", api_key="k-local")
    svc.app.make_gui_llm()
    assert built[-1].provider == "chatgpt" and built[-1].api_key == ""
    s.llm = LLMSettings(provider="bailian", api_key="k-q")
    svc.app.make_gui_llm()
    assert built[-1].base_url == s.llm.endpoint and built[-1].api_key == "k-q"
    s.gui.provider = "chatgpt"
    svc.app.make_gui_llm()
    assert built[-1].provider == "chatgpt" and built[-1].api_key == ""


def test_the_clips_host_never_gets_the_picture_hosts_key(svc: MuseService) -> None:
    s = svc.settings
    s.image.model, s.image.base_url, s.image.api_key = "pic", "https://pic.example/v1", "k-pic"
    s.video.model, s.video.base_url = "clip", "https://clip.example/v1"
    ep = svc.avatar.endpoint()
    assert ep is not None and ep.api_key == "k-pic" and ep.video_key == ""
    s.video.base_url = LOCAL  # the chat model's own server
    ep = svc.avatar.endpoint()
    assert ep is not None and ep.video_key == "k-local"


async def test_a_start_leaves_the_sign_in_as_the_chat_model(
    svc: MuseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sign-in has no key of its own. The account must not take its place for that."""
    hub, taken = svc.hub, []

    async def use(model: str = "") -> None:
        taken.append(model)

    async def nothing() -> None: ...

    monkeypatch.setattr(type(hub), "signed_in", True)
    monkeypatch.setattr(hub, "use_as_model", use)
    monkeypatch.setattr(hub, "refresh_chat_models", nothing)
    monkeypatch.setattr(hub, "join", nothing)
    svc.connections.set_llm({"provider": "chatgpt", "model": "gpt"})
    await hub.start()
    assert taken == []
    svc.connections.set_llm({"provider": "openai", "model": "m", "base_url": OTHER})
    await hub.start()
    assert taken == [""]
    await hub.stop()

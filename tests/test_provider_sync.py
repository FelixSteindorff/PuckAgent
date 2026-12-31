"""Model providers shared by the account's devices, and the one ChatGPT sign-in behind them."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nanomuse.cloud import CloudError
from nanomuse.config import Settings
from nanomuse.hub.provider_sync import CHATGPT_SHARE_KEY, reachable_url, sync_id
from nanomuse.llm import MockLLM
from nanomuse.server import create_app
from nanomuse.server import service as service_module
from nanomuse.server.service import MuseService

GATEWAY = "https://gateway.example/v1"
OPENROUTER = {"provider": "openrouter", "base_url": "https://openrouter.ai/api/v1"}
GROQ = {"provider": "groq", "base_url": "https://api.groq.com/openai/v1"}


class FakeRelay:
    def __init__(self) -> None:
        self.api_key = ""
        self.base_url = "https://relay.example"
        self.rows: dict[str, dict[str, Any]] = {}
        self.rev = 0
        self.enabled = True
        self.writes: list[tuple[str, str]] = []

    def put(self, rid: str, **fields: Any) -> None:
        self.rev += 1
        self.rows[rid] = {
            "id": rid,
            "rev": self.rev,
            "deleted": False,
            "enabled": True,
            "protocol": "openai",
            **fields,
        }

    async def _request(
        self, method: str, path: str, body: Any = None, token: Any = None, headers: Any = None
    ) -> dict[str, Any]:
        assert headers["X-Nanomuse-Device"]
        rid = path.rsplit("/", 1)[-1]
        if method == "GET":
            rows = list(self.rows.values()) if self.enabled else []
            return {"enabled": self.enabled, "rev": self.rev, "providers": rows}
        self.writes.append((method, rid))
        if not self.enabled:
            raise CloudError(409, "providers_sync_off", "off")
        if method == "DELETE":
            self.rev += 1
            self.rows[rid] = {"id": rid, "rev": self.rev, "deleted": True}
        else:
            self.put(rid, **body)
        return {"id": rid, "rev": self.rev}


@pytest.fixture()
def pair(settings: Settings) -> tuple[MuseService, FakeRelay]:
    settings.server.token = "secret-token"
    svc = MuseService(settings, llm=MockLLM([]))
    svc.app.vault.set(service_module.CLOUD_KEY, "nm_test")
    relay = FakeRelay()
    svc.hub.cloud = relay  # type: ignore[assignment]
    return svc, relay


def _sync(svc: MuseService) -> bool:
    return asyncio.run(svc.hub.providers.sync())


def _add(svc: MuseService, url: str = GATEWAY, key: str = "sk-1") -> str:
    svc.connections.endpoints._write(
        [
            *svc.connections.endpoints.rows(),
            {"id": "ep-1", "label": "Mine", "base_url": url, "api_key": "", "models": ["m1"]},
        ]
    )
    svc.app.vault.set("ENDPOINT_EP_1_API_KEY", key)
    rows = svc.connections.endpoints.rows()
    rows[-1]["api_key"] = "{{vault:ENDPOINT_EP_1_API_KEY}}"
    svc.connections.endpoints._write(rows)
    return sync_id(url)[0]


def test_a_provider_from_another_device_can_answer_here(pair: Any) -> None:
    svc, relay = pair
    relay.put("custom-abc", label="Gate", base_url=GATEWAY, api_key="sk-9", models=["m1", "m2"])
    assert _sync(svc)
    (row,) = svc.connections.endpoints.rows()
    assert (row["label"], row["base_url"], row["models"]) == ("Gate", GATEWAY, ["m1", "m2"])
    assert svc.app.vault.resolve(row["api_key"]) == "sk-9"
    assert "sk-9" not in str(svc.connections.data)
    svc.connections.set_llm({"endpoint": row["id"], "model": "m2"})
    assert svc.settings.llm.endpoint == GATEWAY
    # nothing goes back, however often it runs
    assert _sync(svc) and relay.writes == []


def test_the_page_names_the_record_of_a_provider(pair: Any) -> None:
    svc, relay = pair
    relay.put("custom-abc", label="Gate", base_url=GATEWAY, api_key="sk-9", models=["m1"])
    relay.put("anthropic", label="A", base_url="https://api.anthropic.com", protocol="anthropic")
    relay.put("custom-az", label="Z", base_url="https://z.example", azure_mode=True)
    assert _sync(svc)
    records = {p["label"]: p["record"] for p in svc.models_page.view()["providers"]}
    assert records["Gate"] == "custom-abc" and records["A"] == "anthropic"
    assert "custom-az" not in records.values()  # kept for others, of no use here


def test_added_renamed_and_removed_here_reaches_the_others(pair: Any) -> None:
    svc, relay = pair
    rid = _add(svc)
    _sync(svc)
    assert relay.rows[rid]["api_key"] == "sk-1" and relay.rows[rid]["append_v1"] is True
    asyncio.run(svc.connections.endpoints.update("ep-1", {"label": "New name"}))
    _sync(svc)
    assert relay.rows[rid]["label"] == "New name"
    svc.connections.endpoints.remove("ep-1")
    _sync(svc)
    assert relay.rows[rid]["deleted"] is True
    count = len(relay.writes)
    _sync(svc)
    assert len(relay.writes) == count and svc.connections.endpoints.rows() == []


def test_removed_elsewhere_goes_here_unless_the_chat_uses_it(pair: Any) -> None:
    svc, relay = pair
    rid = _add(svc)
    _sync(svc)
    svc.connections.set_llm({"endpoint": "ep-1", "model": "m1"})
    relay.rows[rid] = {"id": rid, "rev": 9, "deleted": True}
    writes = len(relay.writes)
    _sync(svc)
    _sync(svc)
    assert len(svc.connections.endpoints.rows()) == 1 and len(relay.writes) == writes


def test_removed_elsewhere_goes_here(pair: Any) -> None:
    svc, relay = pair
    relay.put("custom-abc", label="Gate", base_url=GATEWAY, api_key="sk-9", models=["m1"])
    _sync(svc)
    relay.rows["custom-abc"] = {"id": "custom-abc", "rev": 9, "deleted": True}
    _sync(svc)
    assert svc.connections.endpoints.rows() == [] and relay.writes == []


def test_a_vendor_in_the_chat_slot_is_shared_and_stays_when_the_slot_moves_on(pair: Any) -> None:
    svc, relay = pair
    svc.connections.set_llm({**OPENROUTER, "model": "a/b", "api_key": "sk-or"})
    _sync(svc)
    assert relay.rows["openrouter"]["api_key"] == "sk-or"
    assert relay.rows["openrouter"]["models"] == ["a/b"]
    svc.connections.set_llm({**GROQ, "model": "x", "api_key": "sk-gq"})
    _sync(svc)
    assert relay.rows["groq"]["api_key"] == "sk-gq"
    assert relay.rows["openrouter"]["deleted"] is False
    (row,) = svc.connections.endpoints.rows()
    assert row["base_url"] == "https://openrouter.ai/api/v1"


def test_a_key_that_cannot_be_read_removes_nothing(pair: Any) -> None:
    svc, relay = pair
    rid = _add(svc)
    _sync(svc)
    svc.app.vault.delete("ENDPOINT_EP_1_API_KEY")
    _sync(svc)
    assert relay.rows[rid]["deleted"] is False


def test_a_changed_address_moves_the_row_added_here(pair: Any) -> None:
    svc, relay = pair
    rid = _add(svc)
    _sync(svc)
    relay.put(rid, label="Mine", base_url="https://moved.example/v1", api_key="sk-2", models=["m1"])
    _sync(svc)
    (row,) = svc.connections.endpoints.rows()
    assert row["id"] == "ep-1" and row["base_url"] == "https://moved.example/v1"


def test_switched_off_sends_nothing(pair: Any) -> None:
    svc, relay = pair
    _add(svc)
    relay.enabled = False
    assert not _sync(svc) and relay.writes == []


def test_addresses_the_runtime_can_speak_to() -> None:
    claude = {"protocol": "anthropic", "base_url": "https://api.anthropic.com"}
    assert reachable_url(claude) == "https://api.anthropic.com/v1"
    gemini = {"protocol": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta"}
    assert reachable_url(gemini).endswith("/v1beta/openai")
    assert (
        reachable_url({"base_url": "http://10.0.0.2:1", "append_v1": True})
        == "http://10.0.0.2:1/v1"
    )
    assert reachable_url({"base_url": "http://127.0.0.1:1/v1"}) == ""
    assert reachable_url({"protocol": "anthropic", "base_url": "https://other.example"}) == ""
    # the rule the phone and the desktop use
    assert sync_id("https://Gateway.example:443/v1/") == sync_id("https://gateway.example")


def test_the_chatgpt_sign_in_is_offered_with_a_key_of_its_own(
    pair: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, relay = pair
    signed = {"in": True}
    monkeypatch.setattr(svc.chatgpt, "signed_in", lambda: signed["in"])

    async def models() -> list[str]:
        return ["gpt-x"]

    monkeypatch.setattr(svc.chatgpt.shared()[2], "listed", models)
    _sync(svc)
    assert relay.rows == {}  # no address, no sharing
    svc.settings.server.share_url = "http://192.0.2.7:8787/"
    _sync(svc)
    ((rid, row),) = relay.rows.items()
    assert row["base_url"] == "http://192.0.2.7:8787/chatgpt/v1" and row["models"] == ["gpt-x"]
    assert svc.connections.endpoints.rows() == []  # the runtime uses the sign-in itself
    key = str(svc.app.vault.get(CHATGPT_SHARE_KEY))
    assert row["api_key"] == key

    client = TestClient(create_app(svc.settings, svc))
    ask = {"Authorization": f"Bearer {key}"}
    assert client.get("/chatgpt/v1/models").status_code == 401
    assert (
        client.get(
            "/chatgpt/v1/models", headers={"Authorization": "Bearer secret-token"}
        ).status_code
        == 401
    )
    assert client.get("/chatgpt/v1/models", headers=ask).json()["data"][0]["id"] == "gpt-x"
    assert client.get("/api/state", headers=ask).status_code == 401  # opens nothing else

    signed["in"] = False
    _sync(svc)
    assert relay.rows[rid]["deleted"] is True


def test_a_wiped_store_is_not_filled_again(pair: Any, tmp_path: Path) -> None:
    svc, relay = pair
    _add(svc)
    _sync(svc)
    relay.rows.clear()
    writes = len(relay.writes)
    _sync(svc)
    assert len(relay.writes) == writes and len(svc.connections.endpoints.rows()) == 1

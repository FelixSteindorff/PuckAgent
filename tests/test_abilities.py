"""What a model is offered for, and saying so when it is not known."""

from __future__ import annotations

import httpx
import pytest

from nanomuse.llm.abilities import abilities, narrowed, read_facts


@pytest.mark.parametrize(
    ("model", "fits"),
    [
        ("qwen3-embedding:0.6b", {"recall"}),
        ("text-embedding-3-small", {"recall"}),
        ("BAAI/bge-m3", {"recall"}),
        ("nomic-embed-text:latest", {"recall"}),
        ("qwen-image-3.0", {"image"}),
        ("black-forest-labs/flux-1", {"image"}),
        ("wan2.2-i2v-flash", {"video"}),
        ("gpt-5.2", {"talk", "see"}),
        ("claude-sonnet-5-6", {"talk", "see"}),
        ("deepseek-chat", {"talk"}),
        ("whisper-1", {"hear"}),
        ("bge-reranker-v2", set()),
        ("qwen-image-edit", set()),
    ],
)
def test_the_name_tells(model: str, fits: set[str]) -> None:
    assert {k for k, v in abilities(model).items() if v == "yes"} == fits
    assert "unknown" not in abilities(model).values()


def test_what_is_not_known_is_said_and_not_guessed() -> None:
    assert set(abilities("my-own-finetune").values()) == {"unknown"}
    assert len(abilities("my-own-finetune")) == 7
    # talks for sure; whether it sees, only the server can say
    assert abilities("qwen3:8b") == {"talk": "yes", "see": "unknown"}


def test_the_server_counts_more_than_the_name() -> None:
    assert abilities("my-own-finetune", ["recall"]) == {"recall": "yes"}
    assert abilities("gpt-lookalike-embed", ["talk"]) == {"talk": "yes"}


def test_a_vendor_without_pictures_is_not_offered_for_them() -> None:
    unknown = abilities("something-new")
    assert not {"image", "video"} & set(narrowed(unknown, "https://api.deepseek.com/v1"))
    # a server of one's own has what the person put there
    assert narrowed(unknown, "http://127.0.0.1:11434/v1") == unknown
    assert narrowed(unknown, "https://gateway.example/v1") == unknown


async def test_facts_from_the_servers_own_lists() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/show":
            caps = ["embedding"] if b"tiny" in request.content else ["completion", "vision"]
            return httpx.Response(200, json={"capabilities": caps})
        return httpx.Response(200, json={"data": [{"id": "tiny"}, {"id": "big"}]})

    transport = httpx.MockTransport(answer)
    async with httpx.AsyncClient(transport=transport) as client:
        facts = await read_facts("http://127.0.0.1:11434/v1", "", ["tiny", "big"], client)
        assert facts == {"tiny": ["recall"], "big": ["see", "talk"]}

    def router(request: httpx.Request) -> httpx.Response:
        arch = {"input_modalities": ["text", "image"], "output_modalities": ["text"]}
        return httpx.Response(200, json={"data": [{"id": "x/y", "architecture": arch}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(router)) as client:
        assert await read_facts("https://r.example/v1", "k", ["x/y"], client) == {
            "x/y": ["see", "talk"]
        }

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("gone")

    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as client:
        assert await read_facts("https://r.example/v1", "", ["x"], client) == {}

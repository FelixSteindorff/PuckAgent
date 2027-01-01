"""The numbers of the model calls: what is written, what is not, and how it is read out."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from openai import AsyncOpenAI
from typer.testing import CliRunner

from nanomuse.cli import app
from nanomuse.config import LLMSettings
from nanomuse.llm import session, usage_log
from nanomuse.llm.base import ToolsUnsupported, begin_call, end_call, without_turn_upload
from nanomuse.llm.chatgpt import ChatGPTError
from nanomuse.llm.codex import UpstreamError
from nanomuse.llm.openai_chat import OpenAIChatLLM
from nanomuse.schema import LLMResponse, Message
from nanomuse.server.failures import reason_of


@pytest.fixture()
def file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(usage_log, "_path", None)
    usage_log.keep_in(tmp_path)
    return tmp_path / usage_log.FILE


def _call(model: str = "m", answered: str | None = "m", **usage: Any) -> None:
    call = begin_call(None)
    reply = LLMResponse(content="secret answer", model=answered, usage=usage)
    end_call(call, settings=LLMSettings(model=model), params={"model": model}, response=reply)


def test_each_kind_of_call_is_told_apart(file: Path) -> None:
    for run, on_the_phone in [("person", False), ("person", True), ("schedule", False)]:
        token = session.begin_turn(run, 1, on_the_phone)
        with session.step():
            _call()
        _call()  # a helper that runs along with the turn
        session.end_turn(token)
    for run in ("feed", "goal", "hub"):
        with session.turn(run, 1), session.step():
            _call()
    with session.run("feed"):
        _call()
    with session.run("schedule"):
        _call()  # a title
    with session.turn("person", 1), session.trajectory("t-1"):
        _call()
    kinds = [line["kind"] for line in usage_log.read(file)]
    turns = ["chat", "background", "call", "background", "routine", "background"]
    assert kinds == [*turns, "feed", "goal", "device", "feed", "background", "screen"]
    assert set(kinds) == set(usage_log.KINDS)


def test_numbers_only_and_no_name_of_a_chat(file: Path) -> None:
    with session.conversation("my-private-chat"), without_turn_upload():
        _call("chat:my-private-chat", "gpt", prompt_tokens=10, completion_tokens=2)
        _call("call:my-private-chat", None)
        _call("qwen", "/home/someone/models/qwen.gguf")
        _call("chat:my-private-chat", "chat:my-private-chat")
    text = file.read_text("utf-8")
    assert "private" not in text and "secret" not in text and "someone" not in text
    lines = usage_log.read(file)
    assert [line["model"] for line in lines] == ["gpt", "unknown", "qwen.gguf", "unknown"]
    assert set(lines[0]) == {"ts", "model", "kind", "in", "out", "total_s"}


@pytest.mark.parametrize(
    ("usage", "cached"),
    [
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 4}}, 4),
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 0}}, 0),
        ({"input_tokens": 9, "input_tokens_details": {"cached_tokens": 5}}, 5),
        ({"prompt_tokens": 9, "prompt_cache_hit_tokens": 6}, 6),
        ({"prompt_tokens": 9, "prompt_tokens_details": {}}, None),
        ({"prompt_tokens": 9}, None),
    ],
)
def test_nothing_cached_is_not_the_same_as_not_told(
    usage: dict[str, Any], cached: int | None
) -> None:
    found = usage_log.tokens(usage)
    assert found["in"] == 9 and found.get("cached") == cached


def test_the_oldest_lines_go_first(file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usage_log, "MAX_BYTES", 2000)
    for n in range(100):
        _call(prompt_tokens=n)
        assert file.stat().st_size <= 2000
    kept = [line["in"] for line in usage_log.read(file)]
    assert kept == list(range(kept[0], 100)) and kept[0] > 50
    assert [p.name for p in file.parent.iterdir()] == [file.name]


def test_a_file_that_cannot_be_written_costs_no_answer(tmp_path: Path) -> None:
    usage_log.keep_in(tmp_path / "missing")
    _call()


async def test_the_first_word_is_timed(file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def chunk(**fields: Any) -> bytes:
        base = {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "real"}
        return f"data: {json.dumps({**base, 'choices': [], **fields})}\n\n".encode()

    def answer(_request: httpx.Request) -> httpx.Response:
        delta = [{"index": 0, "delta": {"content": "Hello"}, "finish_reason": "stop"}]
        usage = {"prompt_tokens": 7, "completion_tokens": 1, "total_tokens": 8}
        body = chunk(choices=delta) + chunk(usage=usage) + b"data: [DONE]\n\n"
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    llm = OpenAIChatLLM(LLMSettings(model="chat:x", base_url="http://192.0.2.5/v1", api_key="k"))
    llm.client = AsyncOpenAI(
        base_url="http://192.0.2.5/v1",
        api_key="k",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer)),
    )
    heard: list[str] = []
    await llm.ask([Message.user("hi")], on_delta=heard.append)
    [line] = usage_log.read(file)
    assert heard == ["Hello"] and line["model"] == "real" and line["in"] == 7
    assert 0 <= line["first_word_s"] <= line["total_s"]
    assert "retries" not in line and "error" not in line and "instead" not in line


def _asks(monkeypatch: pytest.MonkeyPatch, answers: list[httpx.Response]) -> OpenAIChatLLM:
    async def no_pause(_seconds: float) -> None: ...

    monkeypatch.setattr("asyncio.sleep", no_pause)
    llm = OpenAIChatLLM(
        LLMSettings(
            model="chat:x", base_url="http://192.0.2.5/v1", api_key="k", stream=False, max_retries=1
        )
    )
    hooks = llm.client._client.event_hooks
    llm.client = AsyncOpenAI(
        base_url="http://192.0.2.5/v1",
        api_key="k",
        max_retries=0,
        http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: answers.pop(0)), event_hooks=hooks
        ),
    )
    return llm


def _good(**headers: str) -> httpx.Response:
    message = {"role": "assistant", "content": "secret"}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    body = {"id": "c", "object": "chat.completion", "created": 0, "model": "big"}
    return httpx.Response(200, json={**body, "choices": [choice]}, headers=headers)


async def test_a_second_try_and_who_stepped_in_are_counted(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stood = session.stepped_in_header("big", "small")
    llm = _asks(monkeypatch, [httpx.Response(503, json={}), _good(**stood), _good()])
    await llm.ask([Message.user("hi")])
    await llm.ask([Message.user("hi")])
    one, two = usage_log.read(file)
    assert one["model"] == "big" and one["retries"] == 1 and one["instead"] == "small"
    assert "retries" not in two and "instead" not in two


async def test_an_error_is_written_down_by_its_reason(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = session.asked_header("büro/model")
    said = {"error": {"message": "secret words: maximum context length"}}
    answers = [
        httpx.Response(401, json={}, headers=named),
        httpx.Response(400, json=said, headers=named),
        *[httpx.Response(503, json={}) for _ in range(2)],
    ]
    llm = _asks(monkeypatch, answers)
    for _ in range(3):
        with pytest.raises(Exception):  # noqa: B017 - whatever the client raises
            await llm.ask([Message.user("hi")])
    lines = usage_log.read(file)
    assert [(x["model"], x["error"], x.get("retries")) for x in lines] == [
        ("büro/model", "key", None),
        ("büro/model", "too_long", None),
        ("unknown", "provider", 1),
    ]
    assert "secret" not in file.read_text("utf-8")
    [named_one, unknown] = sorted(usage_log.summary(lines), key=lambda e: -len(e["errors"]))
    assert named_one["calls"] == 0 and named_one["errors"] == {"key": 1, "too_long": 1}
    assert named_one["total_s"] is None and unknown["retries"] == 1


async def test_what_was_broken_off_is_no_error(file: Path) -> None:
    class Model:
        settings = LLMSettings(model="m")

        @usage_log.counted
        async def ask(self, exc: BaseException) -> None:
            begin_call(None)
            raise exc

    for exc in (asyncio.CancelledError(), ToolsUnsupported("no tools")):
        with pytest.raises(type(exc)):
            await Model().ask(exc)
    assert usage_log.read(file) == []


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (UpstreamError(429, "x", code="quota"), "allowance"),
        (UpstreamError(429, "x", code="rate_limited"), "busy"),
        (UpstreamError(500, "x"), "provider"),
        (ChatGPTError("unreachable", "x"), "network"),
        (ChatGPTError("not_signed_in", "x"), "key"),
        (ValueError("x"), "unknown"),
    ],
)
def test_the_reason_of_a_sign_in_is_its_cause(exc: Exception, code: str) -> None:
    outer = RuntimeError("ChatGPT: x")
    outer.__cause__ = exc
    assert reason_of(outer) == code


def test_the_page_gets_today_and_seven_days(file: Path) -> None:
    now = usage_log.datetime.now(usage_log.UTC)
    line = {"model": "m", "kind": "chat", "in": 10, "out": 1}
    days = [now, now - usage_log.timedelta(days=2), now - usage_log.timedelta(days=8)]
    rows = [{**line, "ts": day.isoformat(timespec="seconds")} for day in days]
    file.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    page = usage_log.overview(file)
    assert page["today"]["all"]["calls"] == 1 and page["week"]["all"]["in"] == 20
    assert [e["model"] for e in page["week"]["each"]] == ["m"]


def test_the_command_says_a_sentence_per_model_and_kind(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NANOMUSE_DATA_DIR", str(file.parent))
    now = usage_log.datetime.now(usage_log.UTC).isoformat()
    chat = {"ts": now, "model": "m", "kind": "chat", "in": 1000, "out": 5, "total_s": 4.0}
    lines = [
        {**chat, "cached": 500, "first_word_s": 2.0},
        {**chat, "cached": 0, "first_word_s": 4.0},
        {**chat, "retries": 1, "instead": "n"},  # said nothing about its cache
        {**chat, "error": "busy"},
        {**chat, "kind": "feed"},
        {**chat, "ts": "2020-01-01T00:00:00+00:00"},
    ]
    file.write_text("".join(json.dumps(line) + "\n" for line in lines) + "{broken", "utf-8")
    # before them the word that no model is set up here
    said = CliRunner().invoke(app, ["usage"]).output.splitlines()
    assert said[-2:] == [
        "m, chat: 3 calls; 3,000 tokens in, 25 percent from the cache; 15 tokens out; "
        "first word after 3.0 seconds; whole answer after 4.0 seconds; stepped in for n 1; "
        "asked again 1; no answer 1 (busy 1).",
        "m, feed: 1 call; 1,000 tokens in, cache not reported; 5 tokens out; "
        "whole answer after 4.0 seconds.",
    ]
    raw = CliRunner().invoke(app, ["usage", "--json", "--days", "0"]).output.splitlines()
    assert [json.loads(line) for line in raw if line.startswith("{")] == lines

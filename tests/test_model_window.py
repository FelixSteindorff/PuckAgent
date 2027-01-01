"""A model that takes less than the chat holds: it says so, and gets a shorter history."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
import openai
import pytest

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.llm.budget import estimate_tokens
from nanomuse.llm.window import SHORTENS, Window, shortens, told, window_of
from nanomuse.schema import LLMResponse, Message
from nanomuse.server import failures
from tests.test_agent import make_agent
from tests.test_model_roles import _choose, world  # noqa: F401


@pytest.mark.parametrize(
    ("said", "window"),
    [
        (
            "Prompt is too long: 60024 tokens > 32768 maximum context length",
            Window(32768, 60024),
        ),
        ("prompt is too long: 210,000 tokens > 200,000 maximum", Window(200000, 210000)),
        (
            "This model's maximum context length is 8192 tokens. However, you requested 10000 "
            "tokens (9000 in the messages, 1000 in the completion).",
            Window(8192, 10000),
        ),
        (
            "the request exceeds the available context size (4096 tokens), try increasing it",
            Window(4096),
        ),
        ("This conversation is too long for the model.", None),
        ("max_tokens must be at most 8192", None),
        ("HTTP 401 no such key", None),
    ],
)
def test_what_a_refusal_says_of_the_window(said: str, window: Window | None) -> None:
    assert window_of(said) == window


def test_the_room_is_counted_as_the_model_counts() -> None:
    assert Window(8000).room(20000) == 7000
    assert Window(8000, 16000).room(20000) == 8750, "it counts fewer tokens than we do"


def refusal(said: str) -> openai.BadRequestError:
    answer = httpx.Response(400, request=httpx.Request("POST", "http://127.0.0.1:1/v1"))
    return openai.BadRequestError(said, response=answer, body=None)


class Small(MockLLM):
    """Takes ``limit`` tokens, which it counts half as many of as we do."""

    limit = 0

    def __init__(self) -> None:
        super().__init__([LLMResponse(content="done", finish_reason="stop") for _ in range(9)])
        self.seen: list[tuple[int, bool]] = []

    async def ask(self, messages: list[Message], **kwargs: Any) -> LLMResponse:
        sent = estimate_tokens(messages, kwargs.get("tools")) // 2
        self.seen.append((sent, shortens.get()))
        if sent > self.limit:
            raise refusal(f"Prompt is too long: {sent} tokens > {self.limit} maximum")
        return await super().ask(messages, **kwargs)


async def test_a_small_model_gets_a_shorter_history_and_the_chat_keeps_it(
    settings: Settings,
) -> None:
    llm = Small()
    agent = make_agent(settings, [])[0]
    agent.llm = llm
    for i in range(30):
        asked = Message.user(f"question {i} " + "word " * 400)
        asked.meta["turn_start"] = asked.meta["user_request"] = True
        agent.messages += [asked, Message.assistant(f"answer {i}")]
    start = estimate_tokens([Message.system(agent.build_system_prompt())], agent.tools.to_params())
    llm.limit = start // 2 + 4000
    before = len(agent.messages)
    assert await agent.run("and now") == "done"
    assert [may for _, may in llm.seen] == [True, True]
    assert llm.seen[0][0] > llm.limit >= llm.seen[1][0]
    assert llm.seen[1][0] > llm.limit // 2, "no shorter than it has to be"
    assert len(agent.messages) == before + 2, "what is stored stays whole"
    # another model may take the next turn: it is given everything again
    llm.limit = 10**6
    await agent.run("once more")
    assert llm.seen[-1][0] > llm.seen[1][0] * 3 // 2


async def test_a_model_that_cannot_take_the_beginning_is_named_as_the_reason(
    settings: Settings,
) -> None:
    llm = Small()
    llm.limit = 1000
    agent = make_agent(settings, [])[0]
    agent.llm = llm
    with pytest.raises(openai.BadRequestError) as refused:
        await agent.run("hello")
    assert failures.describe_failure(refused.value)[0] == "too_long"
    (first, may), (last, in_the_end) = llm.seen
    assert may and not in_the_end and last == first, "whole, for whoever may step in"


class Narrow:
    """The gateway's upstreams: the one at home takes few tokens."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        self.asked.append(model)
        if model == "big":
            said = "Prompt is too long: 60024 tokens > 32768 maximum context length"
            return httpx.Response(400, json={"error": {"message": said}})
        return httpx.Response(200, json={"model": model, "choices": []})


@pytest.mark.parametrize("can_shorten", [True, False])
def test_nobody_steps_in_for_a_length_the_chat_can_be_cut_to(
    world: Any,  # noqa: F811
    can_shorten: bool,
) -> None:
    svc, _, client = world
    _choose(client, "chat", "ep-1", "big")
    upstream = Narrow()
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    headers = {"Authorization": f"Bearer {svc.roles.key()}"}
    answer = client.post(
        "/models/v1/chat/completions",
        json={"model": "chat", "messages": []},
        headers={**headers, **({SHORTENS: "1"} if can_shorten else {})},
    )
    if can_shorten:
        assert answer.status_code == 400 and upstream.asked == ["big"]
        assert window_of(answer.json()["error"]["message"]) == Window(32768, 60024)
    else:
        assert answer.json()["model"] == "qwen" and upstream.asked == ["big", "qwen"]


def test_the_notice_says_too_long_and_not_that_nobody_answers(world: Any) -> None:  # noqa: F811
    svc, _, client = world
    thread = svc.threads["main"]
    thread.model = {"source": "ep-1", "model": "big"}
    svc.roles._client = httpx.AsyncClient(transport=httpx.MockTransport(Narrow()))
    said: list[dict[str, Any]] = []
    svc.ui.emit = said.append
    client.post(
        "/models/v1/chat/completions",
        json={"model": "chat:main", "messages": []},
        headers={"Authorization": f"Bearer {svc.roles.key()}"},
    )
    assert [n["code"] for n in said] == ["chat_model_too_long"]
    assert re.match("This is too long for {model}", said[0]["text"])
    assert said[0]["vars"] == {"model": "big", "other": "qwen"}


@pytest.mark.parametrize("key", ["detail", "error"])
def test_a_server_that_answers_in_its_own_form_is_understood(key: str) -> None:
    answer = httpx.Response(400, request=httpx.Request("POST", "https://example.com/v1"))
    body = {key: "This model's maximum context length is 8192 tokens"}
    exc = openai.BadRequestError("Error code: 400", response=answer, body=body)
    assert window_of(told(exc)) == Window(8192)
    assert failures.describe_failure(exc)[0] == "too_long"

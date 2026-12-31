"""The parts a call is made of, each alone: rights that are handed over, and which questions can be read out."""

from __future__ import annotations

from typing import Any

import pytest

from nanomuse.config import Settings
from nanomuse.llm.mock import MockLLM
from nanomuse.permissions import Kind
from nanomuse.sentinel.gate import current_task
from nanomuse.sentinel.handover import bring_back, hand_over
from nanomuse.server import ask_note
from nanomuse.server.service import MuseService
from tests.test_ask_note import MAIL, asked, card


# ---------------------------------------------------------------------- rights
def test_work_handed_over_takes_what_was_read_and_said_along(settings: Settings) -> None:
    sentinel = MuseService(settings, llm=MockLLM([])).app.sentinel
    sentinel._tainted.add("a")
    sentinel._foreign.add("a")
    token = sentinel.begin_task("Buy it", conversation="a", run="person", request="Buy the red one")
    task: Any = current_task()
    try:
        sentinel._declined[task.id] = {"x"}
        hand_over(sentinel, task, "b", "task_b")
    finally:
        sentinel.end_task(token)
    assert "b" in sentinel._tainted and "b" in sentinel._foreign
    assert list(sentinel._said["b"]) == list(sentinel._said["a"])
    assert sentinel._declined["task_b"] == {"x"}
    # what is said later in one is no word in the other
    sentinel._said["b"].append(sentinel._said["b"][-1])
    assert len(sentinel._said["b"]) != len(sentinel._said["a"])


def test_what_the_work_read_counts_where_it_is_told(settings: Settings) -> None:
    sentinel = MuseService(settings, llm=MockLLM([])).app.sentinel
    bring_back(sentinel, "clean", "a")
    assert "a" not in sentinel._tainted
    sentinel._tainted.add("b")
    bring_back(sentinel, "b", "a")
    assert "a" in sentinel._tainted


# ---------------------------------------------------------------------- what can be read out
def aloud(request: Any, german: bool = True) -> tuple[str, bool]:
    return ask_note.aloud(card(request), request, german)


def test_a_mail_is_read_with_all_it_says() -> None:
    words, whole = aloud(asked(warnings=["ben@example.com is not in the address book"]))
    assert whole
    for part in ("anna@example.com", "ben@example.com", "Friday", "shall we meet at 7?", "Adress"):
        assert part in words


@pytest.mark.parametrize("kind", [k for k in Kind if k != Kind.SEND])
def test_only_sending_can_be_allowed_on_a_call(kind: Kind) -> None:
    assert not aloud(asked(kind=kind))[1]


@pytest.mark.parametrize(
    "more",
    [{"text": "```\ncode\n```"}, {"text": "| a | b |\n|---|---|\n| 1 | 2 |"}, {"unshown": True},
     {"secret": "text"}, {"subject": "a\u200bb"}, {"text": "Your code is 482913."}],
)  # fmt: skip
def test_what_cannot_be_read_whole_is_answered_in_the_app(more: dict[str, Any]) -> None:
    words, whole = aloud(asked(MAIL.model_copy(update=more)))
    assert not whole and "482913" not in words


def test_a_warning_that_is_not_said_in_full_leaves_it_to_the_app() -> None:
    assert not aloud(asked(warnings=["runs `rm -rf /`"]))[1]

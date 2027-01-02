"""A question for the person, with the answers the model proposes.

Where an app shows the chat, the question is the last message of the turn and the answer begins
the next one, minutes or days later (nanomuse/server/questions.py). The proposals are the model's
words, also when they were taken from a mail or a page: picking one answers the question and
agrees to nothing else.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

MOST, LONGEST = 5, 120


@dataclass(frozen=True)
class Ask:
    text: str
    options: tuple[str, ...] = ()

    @classmethod
    def of(cls, question: Any, options: Any = None) -> Ask:
        """As the model wrote it. ValueError when it cannot be put like that."""
        text = str(question or "").strip()
        if not text:
            raise ValueError("the question is empty")
        if options and not isinstance(options, list | tuple):
            raise ValueError("`options` is a list of short answers")
        found = dict.fromkeys(" ".join(str(one).split()) for one in options or [])
        given = tuple(one for one in found if one)
        if len(given) > MOST:
            raise ValueError(f"at most {MOST} options; put the rest into the question")
        if any(len(one) > LONGEST for one in given):
            raise ValueError("an option is a short answer; put the details into the question")
        return cls(text, given if len(given) > 1 else ())

    def listed(self) -> str:
        return "\n".join(f"{n}. {one}" for n, one in enumerate(self.options, 1))

    def written(self, before: str = "") -> str:
        """All of it as text, for where there are no buttons. ``before`` is what the model said
        beside the question, which may hold the question already."""
        before = before.strip()
        head = before if self.text in before else "\n\n".join(p for p in (before, self.text) if p)
        return "\n\n".join(p for p in (head, self.listed()) if p)

    def without_list(self, written: str) -> str:
        """``written`` for where the answers are buttons."""
        listed = self.listed()
        head, found, rest = written.rpartition(listed) if listed else ("", "", written)
        return (head.rstrip() + rest).strip() if found else written.strip()


def chosen(options: Sequence[str], words: str) -> int | None:
    """Which of the answers somebody wrote or said instead of tapping it: the same words, or the
    number it has in the list."""
    said = _plain(words)
    same = [n for n, one in enumerate(options) if _plain(one) == said]
    if same:
        return same[0]
    return (
        int(said) - 1
        if said.isascii() and said.isdigit() and 0 < int(said) <= len(options)
        else None
    )


def _plain(text: str) -> str:
    return " ".join(text.split()).strip(" .!?,;:\"'„“”。！？").casefold()


__all__ = ["Ask", "chosen"]

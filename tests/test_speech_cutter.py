"""The cutter for a text that is still being written (nanomuse/speech/text.py)."""

from __future__ import annotations

import random

import pytest

from nanomuse.speech.text import Cutter, Piece, says_all, sentences

TEXTS = [
    "Ich schaue nach.",
    "Morgen um 9 hast du einen Termin bei Dr. Berg. Danach ist bis 14 Uhr nichts. Ja. Gut. Und am "
    "3. Mai kommt Anna, z. B. mit dem Zug! Soll ich dich erinnern?",
    "# Der Plan\n\n- Milch und Brot kaufen\n- **Wichtig:** den Arzt anrufen\n\nMehr ist es nicht.",
    "Hier ist die Liste:\n\n| Tag | Wetter |\n|---|---|\n| Mo. | Regen. Und Wind. |\n\nAm Montag "
    "regnet es also den ganzen Tag über.",
    "Das geht so:\n\n```python\nprint('Hallo. Welt.')\n```\n\nDanach startest du es neu.",
    "Lies [den Bericht. Er ist lang](https://a.example/b.c?d=e. f) in Ruhe, dann sehen wir weiter.",
    "Es steht auf https://www.news.example/2026/12/a.html, dort findest du alles. Bis dann!",
    "明天有两个会议。第一个在九点。要我提醒你吗？",
    "Der Code dafür ist 482913. Er gilt zehn Minuten und du brauchst ihn nur einmal.",
    "Hier steht es: 482913. Das ist der Code für die Anmeldung, die du gerade begonnen hast.",
    "Das Passwort für die Gäste lautet:\nsonnenblume\nDamit kommen sie in das Netz im Garten.",
    "Das sind 1500 Euro im Jahr. Dazu kommt noch die Steuer, die im Januar fällig wird.",
    "```\nnur Code, der nie zu Ende ist. Wirklich",
    "",
]


def cut(text: str, sizes: random.Random | None, language: str = "de") -> list[Piece]:
    cutter, out, at = Cutter(language), [], 0
    while at < len(text):
        size = sizes.randint(1, 9) if sizes else len(text)
        out += cutter.feed(text[at : at + size])
        at += size
    return out + cutter.end()


@pytest.mark.parametrize("text", TEXTS)
def test_running_text_comes_to_the_same_sentences(text: str) -> None:
    whole = sentences(text, "de")
    assert [p.said for p in cut(text, None)] == whole
    for seed in range(40):
        assert [p.said for p in cut(text, random.Random(seed))] == whole


def test_a_sentence_is_given_out_as_soon_as_it_is_over() -> None:
    cutter = Cutter("de")
    assert cutter.feed("Ich schaue nach.") == []  # it could go on: "nach.de"
    assert [p.said for p in cutter.feed(" Das")] == ["Ich schaue nach."]


def test_nothing_of_a_block_is_said_before_it_is_over() -> None:
    cutter = Cutter("de")
    assert cutter.feed("``") == cutter.feed("`\nrm -rf. Wirklich. ") == []
    assert cutter.feed("| a. b") == []


def test_a_number_waits_for_the_word_that_makes_it_a_code() -> None:
    cutter = Cutter("de")
    assert cutter.feed("Die Nummer ist 482913. Das") == []
    said = cutter.feed(" ist der Code dafür, den du brauchst. Gut so.\n") + cutter.end()
    assert not any("482913" in p.said for p in said)
    assert "482913" in said[0].words


@pytest.mark.parametrize(
    ("text", "whole"),
    [
        ("Hallo Anna, bis Freitag um drei.", True),
        ("Siehe https://a.example/b", True),
        ("Der Code ist 482913.", False),
        ("| a | b |\n|---|---|", False),
        ("So:\n```\nx\n```", False),
        ("![Bild](a.png)", False),
    ],
)
def test_what_is_heard_is_all_there_is(text: str, whole: bool) -> None:
    assert says_all(text) is whole

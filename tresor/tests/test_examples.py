"""The fixed examples all three sides are held to: this guard, the web app
(``web/src/tresor.test.ts``) and the iPhone app (``MinisTests/PuckTresorSealTests.swift``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from puck_proof import people
from puck_proof.box import Envelope, b64, unb64
from puck_tresor.pair import tidy

EXAMPLES: dict[str, Any] = json.loads((Path(__file__).parent / "examples.json").read_text("utf-8"))


def _private(text: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64(text), "big"), ec.SECP256R1())


@pytest.mark.parametrize("one", EXAMPLES["seals"], ids=lambda one: one["name"])
def test_the_guard_reads_and_answers_the_examples(one: dict[str, Any]) -> None:
    guard = Envelope(_private(EXAMPLES["guard"]["private"]))
    assert b64(guard.public) == EXAMPLES["guard"]["key"]
    assert tidy(one["typed"]) == one["code"]
    body, back = guard.open(one["message"], one["code"])
    assert body == json.loads(one["body"])
    nonce = unb64(one["answer"]["nonce"])
    assert b64(back.encrypt(nonce, one["answer_text"].encode(), None)) == one["answer"]["data"]


def test_the_guard_takes_the_signed_example() -> None:
    one = EXAMPLES["approval"]
    text = people.message(one["request"], one["minutes"])
    assert b64(text) == one["signed"]
    device = {"key": people.new_device(one["key"])}
    people.check_device(device, one["signature"], text)
    with pytest.raises(people.NotThem):
        people.check_device(device, one["signature"], people.message(one["request"], 31))

"""What a refused sign-in says: a phone number is named only by a relay that sends SMS."""

from __future__ import annotations

import pytest

from nanomuse.cloud import CloudError


@pytest.mark.parametrize(
    ("code", "message", "said"),
    [
        # a relay from before 0.38 spoke of phone numbers whether or not it could reach one
        (
            "bad_identifier",
            "Enter a mainland phone number or an e-mail address",
            "Enter an e-mail address.",
        ),
        ("bad_identifier", "Enter an e-mail address", "Enter an e-mail address."),
        ("bad_identifier", "", "Enter an e-mail address."),
        (
            "bad_identifier",
            "Enter an e-mail address or a mainland China phone number",
            "Enter an e-mail address or a mainland China phone number.",
        ),
        (
            "channel_unsupported",
            "This relay does not send codes by SMS",
            "This server sends codes by e-mail only.",
        ),
        (
            "channel_unsupported",
            "This server sends codes to mainland China phone numbers only",
            "This server sends codes to mainland China phone numbers only.",
        ),
    ],
)
def test_the_sentence_names_what_the_relay_can_reach(code: str, message: str, said: str) -> None:
    assert CloudError(400, code, message).describe() == said

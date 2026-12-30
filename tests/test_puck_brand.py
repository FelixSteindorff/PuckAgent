"""``scripts/puck_brand.py`` renames the agent and leaves Meta's product its name."""

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "puck_brand.py"
_SPEC = importlib.util.spec_from_file_location("puck_brand", _PATH)
assert _SPEC and _SPEC.loader
puck_brand = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(puck_brand)


@pytest.mark.parametrize(
    "text",
    [
        "unrelated to Meta and its Muse product; Meta and Muse are trademarks",
        "Meta's Muse",
        "Meta’s Muse",
        "ohne Verbindung zu Meta und dessen Produkt Muse; Meta und Muse sind Marken",
    ],
)
def test_metas_product_keeps_its_name(text: str) -> None:
    assert puck_brand.rebrand(text, ".md") == text


def test_the_agent_is_renamed() -> None:
    text = "your Muse, the Mac's Muse, the phone and its Muse"
    assert puck_brand.rebrand(text, ".md") == "your Puck, the Mac's Puck, the phone and its Puck"

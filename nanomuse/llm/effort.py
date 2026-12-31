"""How long a model thinks before it answers: which levels a model has, and how they are sent.

The levels and the field come from the catalogue (``reasoning`` in ``providers.json``, each with
the vendor's page), and where the provider names them itself, from its model list: OpenRouter's
``reasoning.supported_efforts``, the ChatGPT plan's ``supported_reasoning_levels``. A model nobody
says anything about has no levels, and nothing is sent for it. *Automatic* sends nothing either:
the provider decides, as it did before there was a choice. Claude has levels too, but Anthropic's
OpenAI-compatible address, which this runtime uses, ignores them: none are offered there.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

from nanomuse.config import CHATGPT_PROVIDER, SIGN_INS, LLMSettings
from nanomuse.llm import catalogue

LEVELS = ("minimal", "low", "medium", "high", "xhigh", "max")
#: how a level is kept among what is known of a model (``llm/abilities.py``)
FACT = "think:"
#: the fields this runtime can send
_SENT = ("reasoning_effort", "thinking+reasoning_effort", "reasoning.effort")


def _known(levels: Iterable[Any]) -> list[str]:
    named = {str(level).lower() for level in levels}
    return [level for level in LEVELS if level in named]


def listed(row: dict[str, Any]) -> list[str]:
    """The levels a row of a model list names, as facts."""
    said: Any = row.get("supported_reasoning_levels")  # the ChatGPT plan's list
    if isinstance(said, list):
        said = [s.get("effort") if isinstance(s, dict) else s for s in said]
    elif isinstance(reasoning := row.get("reasoning"), dict):
        said = reasoning.get("supported_efforts")
    return [FACT + level for level in _known(said)] if isinstance(said, list) else []


def _hints(slot: LLMSettings) -> dict[str, Any]:
    """What the catalogue says for the place a slot points at."""
    entries = catalogue.load()
    if slot.provider == CHATGPT_PROVIDER:
        entry = entries.get("openai")
    elif slot.provider in SIGN_INS:
        return {}  # Google's sign-in speaks a protocol of its own
    else:
        entry = entries.by_base_url(slot.endpoint or slot.address)
        if entry is None and _at_home(slot.endpoint or slot.address):
            entry = entries.get("ollama")  # the same field in every local server that has one
    return dict(entry.reasoning) if entry is not None else {}


def _at_home(address: str) -> bool:
    from nanomuse.server.models_page import place  # that module uses this one

    return bool(urlsplit(address).hostname) and place(address) != "internet"


def levels(slot: LLMSettings, facts: Iterable[str] | None = None) -> tuple[list[str], str]:
    """The levels a slot's model has, weakest first, and the one it uses when none is sent
    ("" when nobody says)."""
    hints = _hints(slot)
    if hints.get("wire") not in _SENT:
        return [], ""
    named = _known(f.removeprefix(FACT) for f in facts or () if f.startswith(FACT))
    # Ollama's names carry a tag, a gateway's a vendor: the rules are for the vendors' own names
    for rule in hints.get("rules") or []:
        if re.search(rule["models"], slot.model):
            return named or _known(rule["levels"]), str(rule.get("default") or "")
    return named, ""


def fields(slot: LLMSettings, level: str) -> dict[str, Any]:
    """What the request carries for the level."""
    if slot.protocol == "openai_responses":
        return {"reasoning": {"effort": level}}
    wire = _hints(slot).get("wire")
    if wire == "reasoning.effort":
        return {"reasoning": {"effort": level}}
    if wire == "thinking+reasoning_effort":
        return {"thinking": {"type": "enabled"}, "reasoning_effort": level}
    return {"reasoning_effort": level} if wire else {}


__all__ = ["FACT", "LEVELS", "fields", "levels", "listed"]

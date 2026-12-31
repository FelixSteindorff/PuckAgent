"""What some providers want otherwise in a chat request, although they speak the same interface.

Known from the vendors' own pages:

* Anthropic's OpenAI-compatible address takes no ``temperature`` below 1 for its newer models
  (https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk), so none is sent.
* Kimi and DeepSeek want what the model thought back while it uses tools
  (https://platform.kimi.ai/docs/api/chat, https://api-docs.deepseek.com/guides/thinking_mode).

And learned from a refusal that names the field, as OpenAI's reasoning models do: the request goes
out once more without it. The place and the model are remembered until the program ends.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

_NO_TEMPERATURE = ("api.anthropic.com",)
_WANTS_THOUGHTS = ("api.moonshot.cn", "api.moonshot.ai", "api.kimi.com", "api.deepseek.com")
#: (place, model) → the fields it refused, and ``level:…`` for how long it was to think
_refused: dict[tuple[str, str], set[str]] = {}


def _host(url: str | None) -> str:
    return (urlsplit(url or "").hostname or "").lower()


def wants_thoughts(url: str | None) -> bool:
    """Whether earlier ``reasoning_content`` goes back to this address."""
    return _host(url) in _WANTS_THOUGHTS


def _place(url: str | None) -> str:
    """Host and port; a sign-in goes by its own name (``chatgpt``)."""
    parts = urlsplit(url or "")
    return f"{(parts.hostname or '').lower()}:{parts.port}" if parts.hostname else str(url or "")


def level_of(body: dict[str, Any]) -> str:
    """How long the request asks the model to think, wherever it says so; "" when it does not."""
    for part in (body, body.get("extra_body")):
        if isinstance(part, dict):
            reasoning = part.get("reasoning")
            said = part.get("reasoning_effort") or (
                reasoning.get("effort") if isinstance(reasoning, dict) else None
            )
            if said:
                return str(said)
    return ""


def _without_level(body: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in body.items() if k != "reasoning_effort"}
    if "reasoning_effort" in body:
        out.pop("thinking", None)  # it was sent along with the level
    if isinstance(reasoning := out.pop("reasoning", None), dict):
        if rest := {k: v for k, v in reasoning.items() if k != "effort"}:
            out["reasoning"] = rest
    if isinstance(extra := out.pop("extra_body", None), dict):
        if rest := _without_level(extra):
            out["extra_body"] = rest
    return out


def refuses_level(url: str | None, model: str, level: str) -> bool:
    """Whether the model was seen to refuse this level."""
    return f"level:{level}" in _refused.get((_place(url), model), ())


def fit(body: dict[str, Any], url: str | None) -> dict[str, Any]:
    """The request as this place takes it; the same object when nothing has to change."""
    known = _refused.get((_place(url), str(body.get("model") or "")), ())
    out = dict(body)
    if _host(url) in _NO_TEMPERATURE or "temperature" in known:
        out.pop("temperature", None)
    if "max_tokens" in known and "max_tokens" in out:
        out["max_completion_tokens"] = out.pop("max_tokens")
    if f"level:{level_of(body)}" in known:
        out = _without_level(out)
    return body if out == body else out


def _about_level(why: str, level: str) -> bool:
    """Whether a refusal is about how long to think, and not about thoughts left out of a chat."""
    if re.search(r"reasoning[_ ](content|item)", why, re.I):
        return False
    return bool(re.search(rf"reasoning|effort|thinking|['\"`]{re.escape(level)}['\"`]", why, re.I))


def learn(body: dict[str, Any], url: str | None, status: int, why: str) -> bool:
    """A refusal: True when it was about a field that :func:`fit` leaves out from now on."""
    if status not in (400, 422):
        return False
    field, level = "", level_of(body)
    if "max_tokens" in body and "max_completion_tokens" in why:
        field = "max_tokens"
    elif "temperature" in body and re.search(r"\btemperature\b", why, re.I):
        field = "temperature"
    elif level and _about_level(why, level):
        field = f"level:{level}"
    if not field:
        return False
    _refused.setdefault((_place(url), str(body.get("model") or "")), set()).add(field)
    return True


__all__ = ["fit", "learn", "level_of", "refuses_level", "wants_thoughts"]

"""How the tools of connected services stand in a request: short, and whole when it matters.

Every tool goes along with every request, and one service can bring seventy. So the model gets
of each what it needs to choose it and to fill it in: the first sentence, and the names, kinds
and choices of the fields. The whole description comes when a call was wrong: fields that do not
fit are found here, before anybody is asked and before the service hears of it.
"""

from __future__ import annotations

import json
from typing import Any

import jsonschema
from referencing import Registry

#: characters of a description that go along
SENTENCE = 160
#: and of the whole one, with its fields, in an answer
WHOLE = 6000
#: choices that go along; a longer list (time zones, languages) is named in the answer instead
CHOICES = 24
#: what is kept of a field as it is
_KEPT = ("type", "required", "const", "$ref")
_ONE_OF = ("anyOf", "oneOf", "allOf")
_NAMED = ("properties", "$defs", "definitions")


def first_sentence(text: str) -> str:
    """The first sentence of a description, cut at a word when it is long."""
    line = " ".join(text.split())
    end = line.find(". ")
    line = line if end < 0 else line[:end]
    if len(line) <= SENTENCE:
        return line.rstrip(".")
    return line[:SENTENCE].rsplit(" ", 1)[0] + " …"


def outline(schema: Any) -> Any:
    """A schema without its explanations: names, kinds, choices, and what is needed."""
    if not isinstance(schema, dict):
        return schema
    out = {k: schema[k] for k in _KEPT if k in schema}
    if isinstance(choices := schema.get("enum"), list) and len(choices) <= CHOICES:
        out["enum"] = choices
    for key in _NAMED:
        if isinstance(fields := schema.get(key), dict):
            out[key] = {name: outline(field) for name, field in fields.items()}
    if "items" in schema:
        out["items"] = outline(schema["items"])
    for key in _ONE_OF:
        if isinstance(ways := schema.get(key), list):
            out[key] = [outline(way) for way in ways]
    return out


def misfit(args: dict[str, Any], schema: dict[str, Any]) -> str:
    """What is wrong with the fields of a call, in one line; empty when they fit, or when the
    service's own description of them is broken: then only the service can tell."""
    try:
        kind = jsonschema.validators.validator_for(schema, default=jsonschema.Draft202012Validator)
        # a registry of its own: an address in a service's description is never fetched
        check = kind(schema, registry=Registry())
        error = jsonschema.exceptions.best_match(check.iter_errors(args))
    except Exception:  # noqa: BLE001
        return ""
    if error is None:
        known = schema.get("properties")
        unknown = sorted(args.keys() - known.keys()) if isinstance(known, dict) and known else []
        if unknown and not schema.keys() & {"additionalProperties", "patternProperties"}:
            # many services would leave it out without a word
            return f"there is no field {', '.join(unknown)[:200]}"
        return ""
    where = ".".join(str(part) for part in error.absolute_path)
    return f"{where}: {error.message[:300]}" if where else error.message[:300]


def whole(name: str, description: str, schema: dict[str, Any]) -> str:
    """All that the service says about a tool, for the model that got it wrong."""
    fields = json.dumps(
        {k: v for k, v in schema.items() if k != "type"}, ensure_ascii=False, separators=(",", ":")
    )
    return f"What {name} does and takes: {description}\n{fields}"[:WHOLE]


__all__ = ["first_sentence", "misfit", "outline", "whole"]

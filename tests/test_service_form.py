"""The tools of a service in a request: short, and whole when a call was wrong."""

from __future__ import annotations

import urllib.request
from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse import message_step
from nanomuse.permissions import Kind
from nanomuse.schema import RiskLevel
from nanomuse.tools import service_form
from nanomuse.tools.mcp_tools import WHEN_ASKED, MCPTool
from nanomuse.ui import ApprovalDecision, ApprovalRequest
from tests.test_agent import make_agent, tc

SAID = "Adds an entry to a list. The day is written as 2027-01-31. Use `place` for the shop."
TAKES: dict[str, Any] = {
    "type": "object",
    "title": "AddEntry",
    "description": "What an entry is made of",
    "properties": {
        "text": {"type": "string", "description": "What to buy", "maxLength": 20},
        "count": {"type": "integer", "default": 1, "description": "How many"},
        "shelf": {"enum": ["cold", "dry"], "description": "Where it stands"},
        "zone": {"type": "string", "enum": [f"zone-{i}" for i in range(60)]},
        "marks": {"type": "array", "items": {"$ref": "#/$defs/Mark"}},
    },
    "required": ["text"],
    "$defs": {
        "Mark": {
            "type": "object",
            "description": "A mark",
            "properties": {"name": {"type": "string", "description": "Its name"}},
            "required": ["name"],
        }
    },
}


class Service:
    def __init__(self, text: str = "added", wrong: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.answer = SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)], isError=wrong
        )

    async def call_tool(self, name: str, args: dict[str, Any]) -> Any:
        self.calls.append(args)
        return self.answer


def entry(service: Service | None = None, **more: Any) -> MCPTool:
    given = {"description": SAID, "parameters": TAKES, "risk": RiskLevel.SENSITIVE, **more}
    return MCPTool(
        name="shopping__add_entry",
        original_name="add_entry",
        server="shopping",
        session=service or Service(),
        **given,
    )


def test_a_request_carries_what_is_needed_to_choose_and_to_fill_in():
    shown = entry().to_param()["function"]
    assert shown["description"] == "Adds an entry to a list"
    fields = shown["parameters"]["properties"]
    assert fields.pop("step") == {"type": "string"}
    assert fields == {
        "text": {"type": "string"},
        "count": {"type": "integer"},
        "shelf": {"enum": ["cold", "dry"]},
        "zone": {"type": "string"},
        "marks": {"type": "array", "items": {"$ref": "#/$defs/Mark"}},
    }
    assert shown["parameters"]["required"] == ["text", "step"]
    assert shown["parameters"]["$defs"]["Mark"] == {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    }


def test_what_puck_adds_to_a_description_is_never_cut():
    ours = WHEN_ASKED + message_step.HINT
    shown = entry(description=SAID + ours, ours=ours).to_param()["function"]
    assert shown["description"] == "Adds an entry to a list" + ours


def test_a_long_first_sentence_is_cut_at_a_word():
    short = service_form.first_sentence("word " * 100)
    assert len(short) <= service_form.SENTENCE + 2 and short.endswith("word …")
    assert service_form.first_sentence("One line.\n\nAnother. ") == "One line"


@pytest.mark.parametrize(
    ("args", "named"),
    [
        ({}, "'text' is a required property"),
        ({"text": "milk", "count": "two"}, "count: 'two' is not of type 'integer'"),
        ({"text": "milk", "shelf": "warm"}, "shelf: 'warm' is not one of"),
        ({"text": "milk", "zone": "zone-99"}, "zone: 'zone-99' is not one of"),
        ({"text": "milk", "marks": [{}]}, "marks.0: 'name' is a required property"),
        ({"text": "milk", "amount": 2}, "there is no field amount"),
    ],
)
async def test_wrong_fields_come_back_before_anybody_is_asked(settings, monkeypatch, args, named):
    service = Service()
    agent, _, ui, *_ = make_agent(settings, [])
    asked: list[Any] = []

    async def person(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(request)
        return ApprovalDecision(approved=True)

    monkeypatch.setattr(ui, "ask_approval", person)
    tool = entry(service, kind=Kind.BUY)
    result = await agent.sentinel.guard(tc("shopping__add_entry", step="Add it", **args), tool)
    assert result.error and result.error.startswith("Nothing was done: ") and named in result.error
    assert "The day is written as 2027-01-31" in result.error and "How many" in result.error
    assert service.calls == [] and asked == []
    result = await agent.sentinel.guard(tc("shopping__add_entry", step="Add", text="milk"), tool)
    assert result.output == "added" and len(asked) == 1 and service.calls == [{"text": "milk"}]


def test_fields_that_fit_are_left_alone():
    assert entry().refusal({"text": "milk", "count": 2, "marks": [{"name": "soon"}]}) == ""
    free = {"type": "object", "properties": {}, "additionalProperties": True}
    assert entry(parameters=free).refusal({"anything": 1}) == ""
    assert entry(parameters={"type": "object"}).refusal({"anything": 1}) == ""


@pytest.mark.parametrize("field", [{"type": "no such type"}, {"$ref": "https://example.org/x"}])
def test_a_broken_description_is_left_to_the_service(field, monkeypatch):
    def fetched(*_: Any, **__: Any) -> Any:
        raise AssertionError("an address in a description was fetched")

    monkeypatch.setattr(urllib.request, "urlopen", fetched)
    broken = {"type": "object", "properties": {"text": field}}
    assert entry(parameters=broken).refusal({"text": "milk"}) == ""


async def test_the_whole_description_follows_what_the_service_refused():
    refused = await entry(Service("the day is unclear", wrong=True)).execute(text="milk")
    assert refused.error and refused.error.startswith("the day is unclear\n")
    assert "The day is written as 2027-01-31" in refused.error
    done = await entry(Service()).execute(text="milk")
    assert done.output == "added" and not done.error


def test_the_sentinel_still_reads_the_whole_description():
    step = entry(kind=Kind.CHANGE).assess({"text": "milk"})
    assert step.service is not None and step.service.says == SAID

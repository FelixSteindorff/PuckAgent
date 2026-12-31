"""Reading at a connected service never asks, sending and publishing always do."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse import connector_access as access
from nanomuse import connectors
from nanomuse.config import MCPServerSettings, MCPToolPolicy, SentinelSettings
from nanomuse.permissions import Kind
from nanomuse.sentinel.policy import Decision, Policy
from nanomuse.tools.mcp_tools import MCPManager


def tool(name: str, read_only: bool | None = None) -> Any:
    notes = None if read_only is None else SimpleNamespace(read_only_hint=read_only)
    return SimpleNamespace(name=name, annotations=notes, description="", input_schema=None)


@pytest.mark.parametrize(
    ("name", "hint", "kind"),
    [
        ("list_issues", None, "read"),
        ("notion-get-comments", None, "read"),
        ("get_post", None, "read"),
        ("GetLiveContext", None, "read"),
        ("HassTurnOn", None, "change"),
        ("slack_send_message", None, "change"),
        ("create_pull_request", None, "change"),
        ("get_or_create_page", None, "change"),
        ("delete_repository", None, "delete"),
        ("issue", None, "unclear"),
        ("issue", True, "read"),
        ("issue", False, "change"),
        ("post_status", True, "change"),  # the stricter of the two
        ("get_things", False, "change"),
    ],
)
def test_what_a_tool_does(name: str, hint: bool | None, kind: str) -> None:
    assert access.kind(tool(name, hint)) == kind


def offered(cfg: MCPServerSettings, *tools: Any) -> dict[str, Any]:
    manager = MCPManager([cfg])
    assert manager._add_tools(cfg, None, SimpleNamespace(tools=list(tools)))
    return {t.original_name: t for t in manager.tools}


def server(connector_id: str, **more: Any) -> MCPServerSettings:
    row = connectors.entry(connector_id)
    body = connectors.server_body(row, "http://192.168.1.5", "k")
    body.pop("secret", None)
    return MCPServerSettings.model_validate({**body, **more})


def decide(tools: dict[str, Any], name: str, mode: str = "ask") -> Decision:
    policy = Policy(SentinelSettings.model_validate({"mode": mode}))
    # private data was read before: the hardest case for a call that leaves the machine
    return policy.evaluate(name, {}, tools[name].assess({}), tainted=True).decision


def test_a_service_signed_in_to() -> None:
    tools = offered(
        server("github"), tool("list_issues", True), tool("add_comment"), tool("mystery")
    )
    assert decide(tools, "list_issues") == Decision.ALLOW
    assert decide(tools, "add_comment") == Decision.ASK
    assert decide(tools, "mystery") == Decision.ASK
    assert tools["add_comment"].assess({}).kind == Kind.SEND
    # reading only: nothing else is there to be called
    assert set(
        offered(server("github", access="read"), tool("list_issues", True), tool("add_comment"))
    ) == {"list_issues"}


def test_a_service_at_home() -> None:
    tools = offered(server("home-assistant"), tool("HassTurnOn"), tool("delete_scene"))
    assert decide(tools, "HassTurnOn") == Decision.ALLOW
    assert decide(tools, "delete_scene") == Decision.ASK


@pytest.mark.parametrize(
    ("name", "fields", "kind"),
    [
        # to a person, or for money
        ("send_message", ["text"], Kind.SEND),
        ("signal__send_message", ["recipient_id", "text"], Kind.SEND),
        ("message_send", ["text"], Kind.SEND),
        ("mail_senden", [], Kind.SEND),
        ("reply_to_message", [], Kind.SEND),
        ("invite_member", [], Kind.SEND),
        ("send_notification", ["chatId", "text"], Kind.SEND),
        ("broadcast", ["recipients", "text"], Kind.SEND),
        ("place_order", [], Kind.BUY),
        ("order_groceries", [], Kind.BUY),
        ("buy_ticket", [], Kind.BUY),
        ("book_table", [], Kind.BUY),
        ("create_booking", [], Kind.BUY),
        ("transfer_money", [], Kind.BUY),
        # stays in the house
        ("HassBroadcast", ["message"], Kind.CHANGE),
        ("send_notification", ["message", "device"], Kind.CHANGE),
        ("send_message_to_device", ["device_id", "message"], Kind.CHANGE),
        ("announce", ["message"], Kind.CHANGE),
        ("send_command", ["entity_id"], Kind.CHANGE),
        ("post_document", ["file", "correspondent"], Kind.CHANGE),
        ("add_comment", ["task_id", "text"], Kind.CHANGE),
        ("add_to_shopping_list", ["item"], Kind.CHANGE),
        ("add_to_purchase_list", ["item"], Kind.CHANGE),
        ("order_list", [], Kind.CHANGE),
        ("update_book", [], Kind.CHANGE),
        ("transfer_playback", [], Kind.CHANGE),
        ("charge_car", [], Kind.CHANGE),
        ("subscribe_feed", ["url"], Kind.CHANGE),
        # a draft is not sent
        ("create_message_draft", ["to", "text"], Kind.CHANGE),
    ],
)
def test_what_leaves_the_house_asks(name: str, fields: list[str], kind: Kind) -> None:
    listed = tool(name)
    listed.input_schema = {"type": "object", "properties": {f: {} for f in fields}}
    tools = offered(server("home-assistant"), listed)
    assert tools[name].assess({}).kind == kind
    asks = kind != Kind.CHANGE
    assert decide(tools, name) == (Decision.ASK if asks else Decision.ALLOW)
    # Independent does not send or buy unasked either
    assert decide(tools, name, "auto") == (Decision.ASK if asks else Decision.ALLOW)


def test_home_assistant_whole() -> None:
    whole = MCPServerSettings(name="home-assistant", url="http://home:8123/api/mcp")
    tools = offered(whole, tool("homeassistant__call_action"), tool("system_log__get_logs", True))
    # it can do anything Home Assistant can, a message to somebody's phone included
    assert decide(tools, "homeassistant__call_action") == Decision.ASK
    assert tools["homeassistant__call_action"].assess({}).kind == Kind.SEND
    assert decide(tools, "system_log__get_logs") == Decision.ALLOW


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("create_issue", Kind.SEND),
        ("reply_to_thread", Kind.SEND),
        ("merge_pull_request", Kind.SEND),
        ("create_draft", Kind.CHANGE),
        ("update_page", Kind.CHANGE),
        ("trash_message", Kind.CHANGE),
        ("delete_page", Kind.DESTROY),
        ("cancel_subscription", Kind.DESTROY),
        ("place_order", Kind.BUY),
        ("create_booking", Kind.BUY),
        ("mail_senden", Kind.SEND),
    ],
)
def test_the_name_says_what_kind_of_step(name: str, kind: Kind) -> None:
    listed = tool(name)
    assert access.step(listed, access.kind(listed)) == kind


def test_a_server_added_by_hand() -> None:
    own = MCPServerSettings(name="mine", url="https://tools.example.org/mcp")
    tools = offered(own, tool("list_notes"), tool("add_note"), tool("send_note"), tool("mystery"))
    kinds = {name: t.assess({}).kind for name, t in tools.items()}
    assert kinds == {
        "list_notes": Kind.READ,
        "add_note": Kind.CHANGE,
        "send_note": Kind.SEND,
        "mystery": Kind.CHANGE,
    }
    assert tools["add_note"].assess({"attendees": ["a"]}).kind == Kind.SEND


def test_the_owners_word_goes_first() -> None:
    calm = MCPToolPolicy.model_validate({"risk": "moderate"})
    tools = offered(server("github", tools={"add_comment": calm}), tool("add_comment"))
    assert tools["add_comment"].risk.value == "moderate"
    strict = offered(server("github", risk="sensitive"), tool("list_issues", True))
    assert strict["list_issues"].risk.value == "sensitive"
    # a server of the same name at another address was added by hand
    own = MCPServerSettings(name="github", url="https://git.example.org/mcp")
    assert offered(own, tool("add_comment"))["add_comment"].risk.value == "moderate"


def test_permissions_asked_for() -> None:
    for row in connectors.catalogue()["connectors"]:
        scopes = row["auth"].get("scopes")
        if scopes:
            # Google's scope for changing something includes the one for reading it
            more = {*scopes["write"], *(s + ".readonly" for s in scopes["write"])}
            assert set(scopes["read"]) <= more or row["id"] == "github"
            assert not [s for s in scopes["read"] if "write" in s or s == "repo"]
        if row["auth"].get("clientIdRequired"):
            setup = row["auth"]["setup"]
            assert setup["link"]["read"].startswith("https://")
            assert len({len(steps) for steps in setup["steps"].values()}) == 1

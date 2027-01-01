"""What a chat marked as private asks about that another does not, at the two freer levels.

The mark outlives a restart, and the main chat never ends. So what it costs is written down here,
with the real tools: a call that is not in the table is treated alike in both chats."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nanomuse.config import SandboxSettings, SentinelSettings
from nanomuse.sandbox import Sandbox
from nanomuse.schema import RiskLevel
from nanomuse.sentinel.policy import Policy
from nanomuse.tools.base import BaseTool
from nanomuse.tools.browser import Browser
from nanomuse.tools.devices import DeviceShell
from nanomuse.tools.mcp_tools import MCPTool
from nanomuse.tools.shell import PythonExecute, Shell
from nanomuse.tools.web import WebFetch


def service(**fields: Any) -> MCPTool:
    return MCPTool(
        name="service__do",
        description="does",
        parameters={"type": "object", "properties": {}},
        risk=RiskLevel.MODERATE,
        server="service",
        original_name="do",
        remote_host="service.example.com",
        egress=True,
        session=None,
        **fields,
    )


class Cut(Sandbox):
    """The server's container with the home network closed: no box, and commands without network."""

    cuts_network = True  # type: ignore[assignment]


def calls(tmp_path: Path) -> dict[str, tuple[BaseTool, dict[str, Any]]]:
    # as in a container whose owner left `guard_commands` off: nothing takes the network away
    bare = Sandbox(SandboxSettings(mode="off"), workspace=tmp_path)
    cut = Cut(SandboxSettings(mode="off"), workspace=tmp_path)
    boxed = Sandbox(SandboxSettings(), workspace=tmp_path, probe=False)
    boxed.active = boxed.blocks_network = True
    on_page = Browser()
    on_page._last_host = "forum.example.org"
    return {
        "a command on the server": (Shell(workspace=tmp_path, sandbox=bare), {"command": "ls"}),
        "a command there with the rules set": (
            Shell(workspace=tmp_path, sandbox=cut),
            {"command": "ls"},
        ),
        "a script there with the rules set": (
            PythonExecute(workspace=tmp_path, sandbox=cut),
            {"code": "print(1)"},
        ),
        "a script there that says it needs the network": (
            PythonExecute(workspace=tmp_path, sandbox=cut),
            {"code": "import mine", "network": True},
        ),
        "a command in a box": (Shell(workspace=tmp_path, sandbox=boxed), {"command": "ls"}),
        "a command in a box, with the network": (
            Shell(workspace=tmp_path, sandbox=boxed),
            {"command": "curl https://new.example.org"},
        ),
        "a script on the server": (
            PythonExecute(workspace=tmp_path, sandbox=bare),
            {"code": "print(1)"},
        ),
        "a script in a box": (
            PythonExecute(workspace=tmp_path, sandbox=boxed),
            {"code": "print(1)"},
        ),
        "a command on a device": (
            DeviceShell.model_construct(),
            {"device": "desk", "command": "ls"},
        ),
        "a page at an address nobody named": (WebFetch(), {"url": "https://new.example.org/a"}),
        "typing on a page": (on_page, {"action": "type", "text": "hello"}),
        "a click": (on_page, {"action": "click", "index": 1}),
        "a service of the person's": (service(settled=True), {}),
        "a service added by hand": (service(), {}),
    }


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (
            "auto",
            {
                "a command on the server": "allow -> ask",
                "a command in a box, with the network": "allow -> ask",
                "a script on the server": "allow -> ask",
                "a script there that says it needs the network": "allow -> ask",
                "a command on a device": "allow -> ask",
                "a page at an address nobody named": "allow -> deny",
                "typing on a page": "allow -> ask",
                "a service added by hand": "allow -> ask",
            },
        ),
        (
            # commands are a question at this level anyway; in a private chat the yes holds for
            # the one tool and not for every command
            "ask",
            {
                "a command on the server": "command -> share",
                "a command in a box, with the network": "command -> share",
                "a script on the server": "command -> share",
                "a script there that says it needs the network": "command -> share",
                "a command on a device": "command -> share",
                "a page at an address nobody named": "allow -> deny",
                "typing on a page": "allow -> ask",
                "a service added by hand": "allow -> ask",
            },
        ),
    ],
)
def test_what_a_private_chat_asks_about(tmp_path: Path, mode: str, expected: dict[str, str]):
    policy = Policy(SentinelSettings(mode=mode))
    found = {}
    for what, (tool, args) in calls(tmp_path).items():
        plain, private = (
            policy.evaluate(tool.name, args, tool.assess(args), tainted=t) for t in (False, True)
        )
        if plain.decision != private.decision:
            found[what] = f"{plain.decision.value} -> {private.decision.value}"
        elif plain.kind != private.kind:
            found[what] = f"{plain.kind.value} -> {private.kind.value}"
    assert found == expected

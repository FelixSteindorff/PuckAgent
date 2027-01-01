"""Commands and the home network. Whether the kernel holds to the rules is
tests/image_apart_check.sh, in the real image; here: what the rules are made of, that a doubt
stops commands, and what Puck says about it."""

from __future__ import annotations

import ipaddress
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from nanomuse import fence
from nanomuse.config import load_settings
from nanomuse.fence import Fence

ROUTE = """Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT
eth0\t00000000\t017100CB\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth0\t007100CB\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0
"""


@pytest.fixture
def here(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """The start in a container, with an nft that notes what it gets."""
    got = SimpleNamespace(text="", code=0, config=tmp_path / "config.toml")

    def nft(argv: list[str], *, input: str, **_: object) -> subprocess.CompletedProcess[str]:
        got.text = input
        return subprocess.CompletedProcess(argv, got.code, "", "Operation not permitted\n")

    monkeypatch.setattr(fence, "STATE_FILE", tmp_path / "fence.json")
    monkeypatch.setattr(fence, "_state", None)
    monkeypatch.setattr(fence.subprocess, "run", nft)
    files = {"/proc/net/route": ROUTE, "/etc/resolv.conf": "nameserver 192.168.1.1\n"}
    monkeypatch.setattr(fence, "_text", files.__getitem__)
    monkeypatch.setenv(fence.HOST_ADDRESSES, "198.51.100.7,192.168.1.9")
    return got


@pytest.mark.parametrize(
    ("text", "net", "ports"),
    [
        ("192.168.1.20", "192.168.1.20/32", ""),
        ("192.168.1.20:8123", "192.168.1.20/32", "8123"),
        ("192.168.1.7/24:80-90", "192.168.1.0/24", "80-90"),
        ("[fd00::5]:443", "fd00::5/128", "443"),
        ("[fd00::]/64", None, ""),
        ("fd00::/64", "fd00::/64", ""),
        ("home.example", None, ""),
        ("home.example:80", None, ""),
        ("192.168.1.20:0", None, ""),
        ("192.168.1.20:90-80", None, ""),
        ("192.168.1.20:1-2-3", None, ""),
        ("192.168.1.20:-", None, ""),
        ("192.168.1.20 accept; #", None, ""),
        ("", None, ""),
    ],
)
def test_a_released_place_is_an_address(text: str, net: str | None, ports: str) -> None:
    if net is None:
        with pytest.raises(ValueError):
            fence.place(text)
    else:
        assert (str(fence.place(text).net), fence.place(text).ports) == (net, ports)


def test_what_is_near_is_read_from_the_routes_and_the_environment() -> None:
    near = [str(n) for n in fence.own_networks(ROUTE)]
    assert near == ["203.0.113.1/32", "203.0.113.0/24"]
    assert [str(n) for n in fence.host_addresses("198.51.100.7, 10.0.0.2/24 x")] == [
        "198.51.100.7/32",
        "10.0.0.2/32",
    ]
    assert fence.host_addresses("") == []


def test_the_rules_close_what_is_near_and_come_after_what_is_released(
    here: SimpleNamespace,
) -> None:
    here.config.write_text(
        '[network]\nguard_commands = true\ncommands_may_reach = ["192.168.1.20:8123", "nas"]\n'
    )
    assert fence.set_up(1500, here.config) == ""
    lines = [line.strip() for line in here.text.splitlines()]
    released = lines.index("ip daddr 192.168.1.20/32 tcp dport 8123 accept")
    closed = next(i for i, line in enumerate(lines) if "admin-prohibited" in line)
    assert (
        released
        < closed
        < lines.index("meta nfproto ipv6 reject with icmpv6 type addr-unreachable")
    )
    assert "ip daddr 192.168.1.1 udp dport 53 accept" in lines, "the name server still answers"
    assert "meta skuid 1500 jump commands" in lines, "nobody else is held back"
    nets = [
        ipaddress.ip_network(n) for n in lines[closed].split("{ ")[1].split(" }")[0].split(", ")
    ]
    for near in (
        "10.1.2.3 172.17.0.1 192.168.1.1 100.64.0.1 169.254.169.254 203.0.113.9 198.51.100.7"
    ).split():
        assert any(ipaddress.ip_address(near) in n for n in nets), near
    assert not any(ipaddress.ip_address("1.1.1.1") in n for n in nets)
    now = fence.state()
    assert (now.state, now.may_reach, now.ignored) == ("on", ["192.168.1.20:8123"], ["nas"])
    assert json.loads(fence.STATE_FILE.read_text())["state"] == "on", "for a second program"
    assert "nas" in fence.notice()


def test_a_command_without_the_network_reaches_nothing(here: SimpleNamespace) -> None:
    here.config.write_text("[network]\nguard_commands = true\n")
    assert fence.set_up(1500, here.config, offline=1501) == ""
    lines = [line.strip() for line in here.text.splitlines()]
    nothing = lines.index("meta skgid 1501 reject with icmpx type no-route")
    assert nothing < lines.index("meta skuid 1500 jump commands"), "before anything is let through"
    fence.set_up(1500, here.config)
    assert "skgid" not in here.text, "no group for it, no rule"


@pytest.mark.parametrize(
    ("config", "state"),
    [(None, "open"), ("", "open"), ("[network]\nguard_commands = false\n", "off")],
)
def test_an_installation_from_before_stays_as_it_is(
    here: SimpleNamespace, config: str | None, state: str
) -> None:
    if config is not None:
        here.config.write_text(config)
    assert fence.set_up(1500, here.config) == ""
    assert not here.text, "no rule is set"
    assert fence.state().state == state
    assert ("guard_commands = true" in fence.notice()) == (state == "open")
    assert fence.describe() == "" and fence.hint("No route to host") == ""


def test_a_doubt_stops_commands(here: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    here.config.write_text("[network]\nguard_commands = true\n")
    here.code = 1
    assert "NET_ADMIN" in fence.set_up(1500, here.config)
    assert fence.state() == Fence("failed", "Operation not permitted")
    here.code = 0
    for broken in ("[network\n", "network = 3\n", "[network]\ncommands_may_reach = 5\n"):
        here.config.write_text(broken)
        assert fence.set_up(1500, here.config), broken
        assert fence.state().state == "failed"

    def gone(*_: object, **__: object) -> None:
        raise FileNotFoundError("nft")

    here.config.write_text("[network]\nguard_commands = true\n")
    monkeypatch.setattr(fence.subprocess, "run", gone)
    assert "nft" in fence.set_up(1500, here.config)


def test_the_model_is_told_why_and_that_only_the_person_can_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fence, "_state", Fence("on", may_reach=["192.168.1.20:8123"]))
    said = fence.hint("curl: (7) Failed to connect to 192.168.1.5 port 80: No route to host")
    assert "commands_may_reach" in said and "only the person" in said
    assert fence.hint("all fine") == ""
    assert "192.168.1.20:8123" in fence.describe()


async def test_a_connector_program_is_told_too(monkeypatch: pytest.MonkeyPatch) -> None:
    from nanomuse.schema import ToolResult
    from nanomuse.tools.mcp_tools import MCPTool

    monkeypatch.setattr(fence, "_state", Fence("on"))
    tool = MCPTool.model_construct(program=True)
    for result in (ToolResult(output="EHOSTUNREACH"), ToolResult.fail("EHOSTUNREACH")):
        told = tool.with_hint(result)
        assert "commands_may_reach" in f"{told.output}{told.error}"
        assert told.ok == result.ok
    far = MCPTool.model_construct(program=False)
    assert far.with_hint(ToolResult(output="EHOSTUNREACH")).output == "EHOSTUNREACH"


def test_the_files_of_an_installation_agree() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[1]
    fresh = tomllib.loads((root / "server/config.toml.example").read_text())
    assert fresh["network"] == {"guard_commands": True, "commands_may_reach": []}
    compose = (root / "server/docker-compose.yml").read_text()
    assert "NET_ADMIN, SETPCAP" in compose
    assert fence.HOST_ADDRESSES in (root / "server/install.sh").read_text()


def test_the_switch_is_a_setting(tmp_path: Path) -> None:
    file = tmp_path / "config.toml"
    file.write_text('[network]\nguard_commands = true\ncommands_may_reach = ["10.0.0.1"]\n')
    network = load_settings(file).network
    assert network.guard_commands is True and network.commands_may_reach == ["10.0.0.1"]

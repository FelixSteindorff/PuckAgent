"""Commands reach the internet and stay out of the home network, in the server's container.

Commands run as a user of their own there (nanomuse/apart.py), and the kernel knows which user
a packet comes from. So one step at the start, still as root, sets rules for that user alone:
what is private, the container's own networks and the machine it runs on are refused, but for
the places the person released (``[network] commands_may_reach``). Puck itself keeps its ways
to the model, the mail server and the connected services.

A second rule is for the group of a command that needs no network (``apart.OFFLINE``): it reaches
nothing, neither the internet nor a name server nor a program on the container's own loopback.

What decides is the address a packet goes to, never a name, so a name that leads into the home
network opens nothing. IPv6 is refused as a whole unless released: devices at home have
addresses there that look like any other on the internet.

``guard_commands`` is on in a new installation. Where it is not set nothing changes and Puck
says that commands can reach the home network. Where it is on and the rules cannot be set, no
command starts (the helper refuses it with the reason).

Standard library only, and nothing of nanomuse: it is used before root is gone.
"""

from __future__ import annotations

import ctypes
import ipaddress
import json
import os
import re
import struct
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

NFT = "/usr/sbin/nft"
TABLE = "puck_commands"
#: written by root at the start, read by whoever wants to say how things are
STATE_FILE = Path("/run/puck-fence.json")
#: the machine's own addresses, which it cannot see from inside; server/install.sh writes them
HOST_ADDRESSES = "NANOMUSE_HOST_ADDRESSES"
NET_ADMIN, SETPCAP = 12, 8

Net = ipaddress.IPv4Network | ipaddress.IPv6Network

#: everything that is not the public internet
_NOT_PUBLIC = tuple(
    ipaddress.IPv4Network(n)
    for n in (
        "0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.0.0.0/24 "
        "192.168.0.0/16 198.18.0.0/15 224.0.0.0/4 240.0.0.0/4"
    ).split()
)


@dataclass(frozen=True)
class Fence:
    """How it stands: ``on``; ``open`` (never decided) and ``off`` (decided against), where
    commands reach the home network; ``failed``, where none runs; ``none`` outside the
    container, where nothing here applies."""

    state: str = "none"
    problem: str = ""
    may_reach: list[str] = field(default_factory=list)
    #: entries of the list that say nothing an address could be compared with
    ignored: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Place:
    """One released address or network, with its ports or for all of them."""

    net: Net
    ports: str = ""


def place(text: str) -> Place:
    """``192.168.1.20``, ``192.168.1.20:8123``, ``192.168.1.0/24:80-90``, ``[fd00::5]:443``.
    No names: what one leads to can change, and whoever answers for it would decide."""
    text = text.strip()
    found = re.fullmatch(
        r"\[([^\]]+)\](?::([\d-]+))?|([^:]+)(?::([\d-]+))?|([0-9a-fA-F:]+(?:/\d+)?)", text
    )
    if not found:
        raise ValueError(text)
    net = ipaddress.ip_network(found[1] or found[3] or found[5], strict=False)
    ports = found[2] or found[4] or ""
    if ports:
        ends = [int(p) for p in ports.split("-")]
        if len(ends) > 2 or ends != sorted(ends) or not all(0 < p < 65536 for p in ends):
            raise ValueError(text)
    return Place(net, ports)


def _config(path: Path, reader: int | None) -> str:
    """The file, for ``reader`` where only that user may read it: in the container root has
    no right to pass over permissions."""
    try:
        return path.read_text("utf-8")
    except PermissionError:
        if not reader:
            raise
    if sys.platform != "win32":
        os.seteuid(reader)
        try:
            return path.read_text("utf-8")
        finally:
            os.seteuid(0)
    else:
        raise PermissionError(path)


def read(config: Path, reader: int | None = None) -> tuple[bool | None, list[Place], list[str]]:
    """``[network]`` of the configuration file: the switch, the places, what was not one."""
    import tomllib

    try:
        table = tomllib.loads(_config(config, reader)).get("network", {})
    except FileNotFoundError:
        return None, [], []
    wanted = table.get("guard_commands")
    places, ignored = [], []
    for entry in table.get("commands_may_reach", []):
        try:
            places.append(place(str(entry)))
        except ValueError:
            ignored.append(str(entry))
    return wanted if wanted is None else bool(wanted), places, ignored


# ------------------------------------------------------------------ what is near
def own_networks(route: str) -> list[Net]:
    """The networks the container stands in and its ways out, from ``/proc/net/route``: a
    container network may use any range, also one that looks public."""
    out: list[Net] = []
    for line in route.splitlines()[1:]:
        cells = line.split()
        if len(cells) < 8:
            continue
        there, gateway, mask = (
            ipaddress.IPv4Address(struct.pack("<I", int(cells[i], 16))) for i in (1, 2, 7)
        )
        if int(gateway):
            out.append(ipaddress.IPv4Network(gateway))
        elif int(mask):
            out.append(ipaddress.IPv4Network(f"{there}/{mask}", strict=False))
    return out


def host_addresses(text: str) -> list[Net]:
    out: list[Net] = []
    for word in re.split(r"[\s,]+", text.strip()):
        try:
            out.append(ipaddress.ip_network(ipaddress.ip_interface(word).ip))
        except ValueError:
            continue
    return out


def nameservers(resolv: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    out = []
    for name in re.findall(r"^\s*nameserver\s+([^\s%]+)", resolv, re.MULTILINE):
        try:
            out.append(ipaddress.ip_address(name))
        except ValueError:
            continue
    return out


# ------------------------------------------------------------------ the rules
def rules(
    uid: int,
    places: Iterable[Place] = (),
    near: Iterable[Net] = (),
    names: Iterable[ipaddress.IPv4Address | ipaddress.IPv6Address] = (),
    offline: int = 0,
) -> str:
    """What nft gets. The container's own loopback stays open: Docker's name service is there,
    and what a command starts itself."""
    lines = ['oifname "lo" accept']
    for server in names:
        family = "ip" if server.version == 4 else "ip6"
        lines += [f"{family} daddr {server} {kind} dport 53 accept" for kind in ("udp", "tcp")]
    for one in places:
        there = f"{'ip' if one.net.version == 4 else 'ip6'} daddr {one.net}"
        if one.ports:
            lines += [f"{there} {kind} dport {one.ports} accept" for kind in ("tcp", "udp")]
        else:
            lines.append(f"{there} accept")
    v4 = [n for n in (*_NOT_PUBLIC, *near) if isinstance(n, ipaddress.IPv4Network)]
    closed = ", ".join(str(n) for n in ipaddress.collapse_addresses(v4))
    lines += [
        f"ip daddr {{ {closed} }} reject with icmp type admin-prohibited",
        "meta nfproto ipv6 reject with icmpv6 type addr-unreachable",
    ]
    inside = "\n    ".join(lines)
    nothing = f"meta skgid {offline} reject with icmpx type no-route\n    " if offline else ""
    return f"""table inet {TABLE}
delete table inet {TABLE}
table inet {TABLE} {{
  chain commands {{
    {inside}
  }}
  chain out {{
    type filter hook output priority filter; policy accept;
    {nothing}meta skuid {uid} jump commands
  }}
}}
"""


def set_up(uid: int, config: Path, reader: int | None = None, offline: int = 0) -> str:
    """Set the rules for the user the commands run as. Call as root, before anything runs as
    that user. ``reader`` is Puck's own user, whose file ``config`` is; ``offline`` the group that
    gets no network. Returns why no command
    may run; empty when they may."""
    wanted: bool | None = None
    places: list[Place] = []
    ignored: list[str] = []
    problem = ""
    try:
        wanted, places, ignored = read(config, reader)
        if wanted:
            text = rules(
                uid,
                places,
                own_networks(_text("/proc/net/route"))
                + host_addresses(os.environ.get(HOST_ADDRESSES, "")),
                nameservers(_text("/etc/resolv.conf")),
                offline,
            )
            done = subprocess.run(
                [NFT, "-f", "-"],
                input=text,
                capture_output=True,
                text=True,
                timeout=20,
                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
                cwd="/",
            )
            problem = "" if done.returncode == 0 else done.stderr.strip()[:300] or "nft failed"
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        # a file that cannot be read may have said yes
        wanted, problem = True, f"{type(exc).__name__}: {exc}"[:300]
    if not wanted:
        state = "open" if wanted is None else "off"
    else:
        state = "failed" if problem else "on"
    _say(Fence(state, problem, [_words(p) for p in places], ignored))
    if state != "failed":
        return ""
    return (
        "no command runs, because the rules that keep commands out of the home network could not "
        f"be set ({problem}). The container needs `cap_add: [NET_ADMIN, SETPCAP]`, or "
        "`guard_commands = false` under [network] in config.toml to go without them"
    )


def _words(one: Place) -> str:
    net = str(one.net.network_address) if one.net.num_addresses == 1 else str(one.net)
    if one.net.version == 6 and one.ports:
        net = f"[{net}]"
    return f"{net}:{one.ports}" if one.ports else net


def _text(path: str) -> str:
    return Path(path).read_text("ascii", "replace")


def _say(fence: Fence) -> None:
    global _state
    _state = fence
    STATE_FILE.unlink(missing_ok=True)
    STATE_FILE.write_text(json.dumps(asdict(fence)), "utf-8")
    STATE_FILE.chmod(0o644)


# ------------------------------------------------------------------ giving the right up
def give_up() -> None:
    """Give up the right to change the network, for this process and all it starts: also for a
    program that would get root's rights back, where the container may say so (SETPCAP)."""
    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        for right in (NET_ADMIN, SETPCAP):  # the second is what the call itself needs
            libc.prctl(24, right, 0, 0, 0)  # PR_CAPBSET_DROP; refused without SETPCAP
        head = (ctypes.c_uint32 * 2)(0x20080522, 0)
        sets = (ctypes.c_uint32 * 6)()
        if libc.capget(head, sets) == 0:
            for i in range(3):  # effective, permitted, inheritable
                sets[i] &= ~(1 << NET_ADMIN | 1 << SETPCAP)
            libc.capset(head, sets)
        with open("/proc/self/status", encoding="ascii") as file:
            for line in file:
                if line.startswith(("CapEff", "CapPrm", "CapInh")):
                    if int(line.split()[1], 16) & (1 << NET_ADMIN):
                        raise SystemExit(
                            "nanomuse: could not give up the right to change the network"
                        )


# ------------------------------------------------------------------ inside Puck
_state: Fence | None = None


def state() -> Fence:
    """How it stands; for a second program in the container (``nanomuse doctor``) as well."""
    global _state
    if _state is None:
        try:
            _state = Fence(**json.loads(STATE_FILE.read_text("utf-8")))
        except (OSError, ValueError, TypeError):
            _state = Fence()
    return _state


def notice() -> str:
    """What the log and ``nanomuse doctor`` say when something is to be done; else empty."""
    now = state()
    if now.state == "failed":
        return f"no command runs: the way into the home network could not be closed ({now.problem})"
    if now.state == "open":
        return (
            "commands can reach the home network. `guard_commands = true` under [network] in "
            "config.toml keeps them out, `false` leaves it so without this line "
            "(server/README.md, Commands and the home network)"
        )
    if now.ignored:
        return "commands_may_reach takes addresses, not: " + ", ".join(now.ignored)
    return ""


_REFUSED = re.compile(
    r"No route to host|EHOSTUNREACH|host is unreachable|Errno 113|Communication prohibited"
    r"|administratively prohibited|Packet filtered",
    re.IGNORECASE,
)


def hint(said: str) -> str:
    """A line for the model when a command was refused its way; empty otherwise."""
    if state().state != "on" or not _REFUSED.search(said):
        return ""
    return (
        "[Commands and connector programs do not reach the home network here, and nothing over "
        "IPv6. If this address is there, only the person can release it: "
        '`commands_may_reach = ["ADDRESS:PORT"]` under [network] in config.toml, then a restart. '
        "Tell them the address and the port; do not look for a way around it.]"
    )


def describe(cuts_network: bool = False) -> str:
    """For the model's instructions: what commands reach. ``cuts_network``: one that does not
    need the network runs without it."""
    now = state()
    if now.state != "on":
        return ""
    also = f", and in the home network only {', '.join(now.may_reach)}" if now.may_reach else ""
    reach = f"the internet{also}{'' if also else ', not the home network'}"
    if cuts_network:
        return (
            f" A command that needs the network reaches {reach}; any other runs without it. "
            "What a command leaves running ends with it."
        )
    return f" They reach {reach}."


__all__ = [
    "Fence",
    "Place",
    "describe",
    "give_up",
    "hint",
    "notice",
    "place",
    "rules",
    "set_up",
    "state",
]

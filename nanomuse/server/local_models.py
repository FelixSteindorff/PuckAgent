"""Looking for model servers in the home network, when the person asks for it.

One look at a time, started by a button and by nothing else: no tool of the agent leads here.
Only private IPv4 addresses, at most a /24, only the ports the known servers listen on, a few
connections at once. Each is asked one reading question, ``GET /v1/models``, without any key,
through no proxy, following no redirect. What answers is shown; connecting it is another step.
"""

from __future__ import annotations

import asyncio
import ipaddress
import itertools
import json
import socket
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

import httpx

from nanomuse.background import spawn
from nanomuse.sandbox import in_container
from nanomuse.server.connections import _model_ids

#: the port each server listens on unless told otherwise
PORTS: dict[int, str] = {
    11434: "Ollama",
    1234: "LM Studio",
    8000: "oMLX / vLLM",
    8080: "llama.cpp",
}
#: what a server calls itself in ``owned_by``
_OWNERS = {"library": "Ollama", "vllm": "vLLM", "llamacpp": "llama.cpp", "omlx": "oMLX"}
PRIVATE = tuple(
    ipaddress.IPv4Network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
)
SMALLEST_PREFIX = 24
AT_ONCE = 32
CONNECT_S = 0.6
ANSWER_S = 3.0
MAX_BYTES = 1_000_000
MAX_MODELS = 200


class BadRange(ValueError):
    """``code``: ``range_unreadable``, ``range_public`` or ``range_large``."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def is_private(address: ipaddress.IPv4Address) -> bool:
    return any(address in net for net in PRIVATE)


def read_range(text: str) -> ipaddress.IPv4Network:
    """A range as typed: ``192.168.1.0/24``, ``192.168.1.*`` or one address."""
    text = text.strip()
    if text.endswith(".*"):
        text = text[:-2] + ".0/24"
    try:
        net = ipaddress.IPv4Network(text, strict=False)
    except ValueError:
        raise BadRange("range_unreadable") from None
    if not any(net.subnet_of(p) for p in PRIVATE):
        raise BadRange("range_public")
    if net.prefixlen < SMALLEST_PREFIX:
        raise BadRange("range_large")
    return net


def own_addresses() -> list[ipaddress.IPv4Address]:
    """This machine's private addresses, by the way it would take to each private range. A
    datagram socket that is only connected sends nothing."""
    out: list[ipaddress.IPv4Address] = []
    for target in ("192.168.255.254", "10.255.255.254", "172.31.255.254"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect((target, 9))
                address = ipaddress.IPv4Address(s.getsockname()[0])
            except (OSError, ValueError):
                continue
        if is_private(address) and not address.is_loopback and address not in out:
            out.append(address)
    return out


def _refused(exc: BaseException | None) -> bool:
    while exc is not None:
        if isinstance(exc, ConnectionRefusedError):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


class LocalModels:
    """The one look around, and what it found."""

    def __init__(self, own_port: int = 0) -> None:
        self.own_port = own_port
        self.ports: dict[int, str] = dict(PORTS)
        self.addresses: Callable[[], list[ipaddress.IPv4Address]] = own_addresses
        #: private machines Puck already talks to
        self.known: Callable[[], list[ipaddress.IPv4Address]] = list
        self.state = "idle"  # idle | running | done | stopped
        self.range = ""
        self.done = 0
        self.total = 0
        #: machines other than this one that answered at all, if only by refusing
        self.alive: set[str] = set()
        self.found: list[dict[str, Any]] = []
        self._task: asyncio.Task[None] | None = None

    def networks(self) -> tuple[list[ipaddress.IPv4Network], list[ipaddress.IPv4Network]]:
        """The ranges around the machines known already, the one with most of them first, and
        this machine's own. In a container the own one is only the network of the containers."""

        def around(found: list[ipaddress.IPv4Address]) -> list[ipaddress.IPv4Network]:
            nets = [
                ipaddress.IPv4Network(f"{a}/{SMALLEST_PREFIX}", strict=False)
                for a in found
                if not a.is_loopback and is_private(a)
            ]
            return [net for net, _ in Counter(nets).most_common()]

        own = around(self.addresses())
        near = around(self.known())
        if in_container():  # the host's end of that network says nothing about the home
            near = [n for n in near if n not in own]
        return near, own

    def view(self) -> dict[str, Any]:
        near, own = self.networks()
        return {
            "state": self.state,
            "range": self.range,
            # what an empty field means comes first
            "own": [str(n) for n in dict.fromkeys([*near, *own])],
            "near": [str(n) for n in near],
            "container": in_container(),
            "done": self.done,
            "total": self.total,
            "alive": len(self.alive),
            "found": self.found,
        }

    def start(self, typed: str = "") -> None:
        """Raises :class:`BadRange`; a look under way goes on."""
        if self.state == "running":
            return
        own = self.addresses()
        if typed.strip():
            net = read_range(typed)
        elif nets := [*itertools.chain(*self.networks())]:
            net = nets[0]
        else:
            raise BadRange("range_none")
        hosts = [str(h) for h in net.hosts()]
        if not typed.strip():
            hosts.insert(0, "127.0.0.1")
        mine = {"127.0.0.1", *map(str, own)}
        spots = [
            (h, p) for p in self.ports for h in hosts if not (h in mine and p == self.own_port)
        ]
        self.range, self.done, self.total = str(net), 0, len(spots)
        self.alive, self.found, self.state = set(), [], "running"
        self._task = spawn(self._look(spots, mine), "looking for model servers")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _look(self, spots: Iterable[tuple[str, int]], mine: set[str]) -> None:
        queue = iter(spots)
        try:
            async with httpx.AsyncClient(
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(ANSWER_S, connect=CONNECT_S),
                limits=httpx.Limits(max_connections=AT_ONCE, max_keepalive_connections=0),
            ) as client:

                async def work() -> None:
                    for host, port in queue:
                        await self._ask(client, host, port, mine)
                        self.done += 1

                async with asyncio.TaskGroup() as group:
                    for _ in range(AT_ONCE):
                        group.create_task(work())
            self.state = "done"
        finally:
            if self.state == "running":
                self.state = "stopped"

    async def _ask(self, client: httpx.AsyncClient, host: str, port: int, mine: set[str]) -> None:
        address = f"http://{host}:{port}/v1"
        body = b""
        try:
            async with asyncio.timeout(ANSWER_S + CONNECT_S):
                async with client.stream("GET", f"{address}/models") as r:
                    status = r.status_code
                    if status == 200:
                        async for chunk in r.aiter_bytes():
                            body += chunk
                            if len(body) > MAX_BYTES:
                                return
        except httpx.ConnectError as exc:
            if _refused(exc):  # nothing on this port, but a machine
                self._saw(host, mine)
            return
        except (httpx.HTTPError, TimeoutError, OSError):
            return
        self._saw(host, mine)
        models: list[str] = []
        kind = self.ports.get(port, "")
        if status == 200:
            try:
                data = json.loads(body)
            except ValueError:
                return
            rows = data.get("data") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                return
            models = [m[:200] for m in _model_ids(data)[:MAX_MODELS]]
            owner = next((str(x.get("owned_by")) for x in rows if isinstance(x, dict)), "")
            kind = _OWNERS.get(owner.lower(), kind)
        elif status not in (401, 403):
            return
        row = {
            "address": address,
            "host": host,
            "port": port,
            "kind": kind,
            "models": models,
            "needs_key": status != 200,
        }
        if host in mine:
            # this machine under two names is one find; the address others can reach stays
            twin = next((f for f in self.found if f["host"] in mine and f["port"] == port), None)
            if twin is not None:
                if twin["host"] != "127.0.0.1":
                    return
                self.found.remove(twin)
        self.found.append(row)

    def _saw(self, host: str, mine: set[str]) -> None:
        if host not in mine:
            self.alive.add(host)


__all__ = ["PORTS", "BadRange", "LocalModels", "is_private", "own_addresses", "read_range"]

"""Where a server is: on this machine, at home, or on the internet.

The one place that answers this for the models: whether one may step in for another
(:mod:`nanomuse.server.model_roles`), whether the person is asked before texts of theirs go
somewhere (:mod:`nanomuse.server.models_page`), and which private sources the Feed may ask
(:mod:`nanomuse.server.feed_privacy`). Two answers, for two kinds of doubt:

* :func:`place` reads the address alone and asks nobody. What it cannot tell counts as the
  internet, so a question before something is sent is asked once too often, never once too few.
* :class:`Places` also looks a name up, and remembers the last sure answer: a name that nobody
  can look up right now is where it was yesterday. It says "" when it does not know.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from nanomuse.background import spawn
from nanomuse.llm import catalogue

HERE, HOME, INTERNET = "here", "home", "internet"
#: where :class:`Places` keeps what it learned, by name
DATA_KEY = "places"
PRIVATE = tuple(
    ipaddress.IPv4Network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
)
#: also a network of one's own: a VPN such as Tailscale, and a cable without a router
_ALSO_OWN = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)
_HOME_SUFFIXES = (".local", ".lan", ".home", ".internal", ".home.arpa", ".localhost")
#: a name is looked up again after this long, in the background
AGAIN_S = 600.0
#: one that nobody could look up, after this long
UNKNOWN_AGAIN_S = 10.0
#: how long a request waits for a name nobody has looked up yet
FIRST_LOOK_S = 3.0


def is_private(address: ipaddress.IPv4Address) -> bool:
    return any(address in net for net in PRIVATE)


def _host(address: str) -> str:
    try:
        return (urlsplit(address).hostname or "").lower()
    except ValueError:
        return ""


def place(address: str) -> str:
    """``here``, ``home`` or ``internet``, by the address alone. A name that does not tell counts
    as the internet: the remark about it is then one too many, never one too few."""
    host = _host(address)
    if host in ("localhost", "::1", "0.0.0.0", "host.docker.internal"):
        return HERE
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return HOME if host and ("." not in host or host.endswith(_HOME_SUFFIXES)) else INTERNET
    if ip.is_loopback:
        return HERE
    private = is_private(ip) if isinstance(ip, ipaddress.IPv4Address) else ip.is_private
    return HOME if private else INTERNET


def _own(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """An address in a network of one's own. A range that is neither that nor the internet is
    not: some proxies answer every name on the internet with 198.18.x.x."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_unspecified:
        return True
    if isinstance(ip, ipaddress.IPv4Address) and is_private(ip):
        return True
    return any(ip in net for net in _ALSO_OWN)


def look_up(host: str) -> str | None:
    """``home`` when every address of the name lies in a network of one's own, ``internet`` when
    every one is public, "" for anything between. None when nobody can look it up."""
    try:
        found = {str(info[4][0]) for info in socket.getaddrinfo(host, None)}
        addresses = [ipaddress.ip_address(a) for a in found]
    except (OSError, UnicodeError, ValueError):
        return None
    if not addresses:
        return None
    if all(_own(a) for a in addresses):
        return HOME
    return INTERNET if all(a.is_global for a in addresses) else ""


def at_home(host: str) -> bool:
    """Whether every address of ``host`` lies in a network of one's own. A name nobody can
    resolve is somewhere else."""
    return look_up(host) == HOME


class Places:
    """``data`` is the store of the connections, ``save`` writes it."""

    def __init__(self, data: Callable[[], dict[str, Any]], save: Callable[[], None]) -> None:
        self._data, self._save = data, save
        #: name → when it was looked up
        self._looked: dict[str, float] = {}
        self._looking: set[str] = set()

    def of(self, address: str) -> str:
        """``here``, ``home``, ``internet``, or "" when nobody knows."""
        host = self._open(address)
        if host is not None:
            return str((self._data().get(DATA_KEY) or {}).get(host) or "")
        said = place(address)
        if said == INTERNET:
            try:
                return HOME if _own(ipaddress.ip_address(_host(address))) else INTERNET
            except ValueError:
                pass
        return said

    @staticmethod
    def _open(address: str) -> str | None:
        """The name that has to be looked up; None when the address tells."""
        host = _host(address)
        if not host or place(address) != INTERNET or catalogue.load().by_base_url(address):
            return None
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return host
        return None

    async def look(self, addresses: Iterable[str]) -> None:
        """Looks up what is not known, and waits a moment for it. What was looked up a while ago
        is looked up again beside the work."""
        known, now = self._data().get(DATA_KEY) or {}, time.monotonic()

        def fresh(host: str) -> bool:
            rest = AGAIN_S if host in known else UNKNOWN_AGAIN_S
            return host in self._looking or now - self._looked.get(host, -rest) < rest

        due = {h for a in addresses if (h := self._open(a)) is not None and not fresh(h)}
        if not due:
            return
        self._looking |= due
        task = spawn(self._look(due), "looking up where the models are")
        if any(h not in known for h in due):
            await asyncio.wait([task], timeout=FIRST_LOOK_S)

    async def _look(self, hosts: set[str]) -> None:
        async def one(host: str) -> None:
            try:
                found = await asyncio.to_thread(look_up, host)
            finally:
                self._looking.discard(host)
                self._looked[host] = time.monotonic()
            if found is None:
                return  # it is where it was
            known = dict(self._data().get(DATA_KEY) or {})
            if known.get(host) != found:
                self._data()[DATA_KEY] = {**known, host: found}
                self._save()

        await asyncio.gather(*(one(h) for h in hosts))


__all__ = [
    "HERE",
    "HOME",
    "INTERNET",
    "Places",
    "at_home",
    "is_private",
    "look_up",
    "place",
]

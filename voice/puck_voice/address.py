"""Where a device finds this service.

A container knows only its address inside. The ports are the same outside (docker-compose
publishes them one to one), so the answer names each of them again at the addresses of the machine.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket


async def _addresses(names: str) -> list[str]:
    out: list[str] = []
    for name in (n.strip().strip("[]") for n in names.split(",")):
        if not name:
            continue
        try:
            found = await asyncio.get_running_loop().getaddrinfo(name, None, type=socket.SOCK_DGRAM)
        except OSError:
            continue
        for *_, where in found:
            address = str(where[0]).split("%")[0]
            if address not in out and not ipaddress.ip_address(address).is_unspecified:
                out.append(address)
    return out


async def seen_from_outside(sdp: str, names: str) -> str:
    """``sdp`` with the machine's addresses beside the container's own. ``names``: addresses or
    names, with commas between them."""
    addresses = await _addresses(names)
    lines: list[str] = []
    for line in sdp.split("\r\n"):
        lines.append(line)
        parts = line.split(" ")
        if not line.startswith("a=candidate:") or parts[7:8] != ["host"]:
            continue
        inside = ipaddress.ip_address(parts[4])
        for i, address in enumerate(addresses):
            if ipaddress.ip_address(address).version != inside.version or address == parts[4]:
                continue
            # a foundation of its own, and a little less wanted than the one before
            again = [f"{parts[0]}{i}", *parts[1:3], str(int(parts[3]) - 256 * (i + 1)), address]
            lines.append(" ".join([*again, *parts[5:]]))
    return "\r\n".join(lines)

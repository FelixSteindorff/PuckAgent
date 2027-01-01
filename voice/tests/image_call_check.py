"""Calls the container from outside, started as server/docker-compose.yml says (Docker, Linux).

It builds the image and checks what no unit test can: the published ports lead to a call, a call
takes one port and none outside of them, two calls fit, and the log names no address.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import aiohttp

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
from test_voice import told, tone  # noqa: E402

from puck_voice.app import HEAD  # noqa: E402
from puck_voice.device import Device  # noqa: E402

ROOT = Path(__file__).parents[2]
NAME = "puck-voice-check"


def run(*args: str, **more: str) -> str:
    env = {**os.environ, **more}
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True, env=env).stdout


def held(table: str) -> list[int]:
    """The ports in /proc/net/udp without the lines of Docker's own name server (127.0.0.11). Its
    port comes from the same range, so the service may hold the same number on its own address."""
    line = r"^ *\d+: (?![0-9A-F]*0B00007F:)[0-9A-F]+:([0-9A-F]{4})"
    return sorted({int(m, 16) for m in re.findall(line, table, re.M)})


def ports() -> list[int]:
    """The UDP ports the service holds."""
    return held(run("docker", "exec", f"{NAME}-voice-1", "cat", "/proc/net/udp", "/proc/net/udp6"))


async def call(session: aiohttp.ClientSession, inside: str, outside: str, both: Any) -> None:
    device = Device()
    async with session.ws_connect(f"http://{inside}:8791/call") as ws:
        await ws.send_json({"do": "offer", "sdp": await device.offer(), "host": outside})
        sdp = (await told(ws, "answer"))["sdp"]
        # only the way a device in the network has
        lines = [li for li in sdp.split("\r\n") if f" {inside} " not in li or "candidate" not in li]
        assert any(f" {outside} " in li for li in lines), "the machine's address is not named"
        await device.take("\r\n".join(lines))
        await told(ws, "link", on=True)
        await ws.send_bytes(HEAD.pack(1, 24_000) + tone(3))
        await told(ws, "played", n=1, share=1.0)
        assert device.loud > 100, "no sound arrived"
        await both.wait()
        taken = ports()
        await both.wait()
        assert len(taken) == 2 and all(8800 <= p <= 8819 for p in taken), taken
        print("a call works; ports of the two:", taken)
        await ws.send_json({"do": "end"})
    await device.close()


async def check(folder: Path) -> None:
    compose = ("docker", "compose", "-p", NAME, "-f", str(folder / "docker-compose.yml"))
    try:
        run(*compose, "--profile", "voice", "up", "-d", "--no-build", "--no-deps", "voice")
        found = json.loads(run("docker", "inspect", f"{NAME}-voice-1"))[0]
        inside = next(iter(found["NetworkSettings"]["Networks"].values()))["IPAddress"]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # sends nothing; says which address this machine uses
            outside = s.getsockname()[0]
        async with aiohttp.ClientSession() as session:
            for _ in range(60):
                try:
                    async with session.get(f"http://{inside}:8791/healthz") as there:
                        assert there.status == 200
                    break
                except aiohttp.ClientError:
                    await asyncio.sleep(0.5)
            both = asyncio.Barrier(2)
            await asyncio.gather(*(call(session, inside, outside, both) for _ in range(2)))
        await asyncio.sleep(1)
        print("ports after the calls:", ports())
        print(
            run("docker", "stats", "--no-stream", "--format", "memory {{.MemUsage}}", found["Id"])
        )
        log = run("docker", "logs", found["Id"])
        assert outside not in log and "candidate" not in log, log
    finally:
        run(*compose, "--profile", "voice", "down", "-t", "1")


def main() -> None:
    run("docker", "build", "-q", "-t", "puck-voice", str(ROOT / "voice"))
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(ROOT / "server/docker-compose.yml", tmp)
        for name in ("app.env", "relay.env"):
            (Path(tmp) / name).touch()
        asyncio.run(check(Path(tmp)))


if __name__ == "__main__":
    main()

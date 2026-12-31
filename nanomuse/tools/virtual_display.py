"""A screen nobody looks at, for a browser that runs with a window on a machine without one.

Chromium with a window needs an X server. On a server or in a container there is none, so
:class:`VirtualDisplay` starts Xvfb, which draws into memory. It runs only while the browser
does, takes a free display number, and admits only programs that hold its key: what the browser
shows can include the person's sign-ins, and an open X server would let every other account on
the machine watch and type.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from nanomuse import apart

START_TIMEOUT_S = 15.0
_AUTH = b"MIT-MAGIC-COOKIE-1"
_UNIX = getattr(socket, "AF_UNIX", 1)  # there is no Xvfb on Windows, and no such name


def has_screen(env: Mapping[str, str] | None = None) -> bool:
    """Whether this machine shows windows already: always outside Linux, there by its desktop."""
    env = os.environ if env is None else env
    return not sys.platform.startswith("linux") or bool(
        env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")
    )


def available() -> bool:
    """Whether Xvfb is installed."""
    return shutil.which("Xvfb") is not None


def _authority(cookie: bytes) -> bytes:
    """An Xauthority file with one entry, valid for every display of this machine."""
    fields = (b"", b"", _AUTH, cookie)
    return b"\xff\xff" + b"".join(struct.pack(">H", len(f)) + f for f in fields)


def _connect(number: int, cookie: bytes) -> socket.socket:
    """Sign in to the display. The connection is held for as long as the display is needed:
    Xvfb ends with its last client, so it goes too when this process is killed."""
    sock = socket.socket(_UNIX, socket.SOCK_STREAM)
    sock.settimeout(START_TIMEOUT_S)
    path = f"/tmp/.X11-unix/X{number}"
    try:
        try:
            sock.connect(path)
        except OSError:
            sock.connect("\0" + path)

        def padded(value: bytes) -> bytes:
            return value + b"\0" * (-len(value) % 4)

        head = struct.pack("<cxHHHHxx", b"l", 11, 0, len(_AUTH), len(cookie))
        sock.sendall(head + padded(_AUTH) + padded(cookie))
        if sock.recv(1) != b"\x01":
            raise RuntimeError("the virtual screen refused its own key")
    except BaseException:
        sock.close()
        raise
    return sock


def _only_ours(number: int) -> None:
    """Refuse a display that somebody else answers for. It has two addresses, a file and a name
    in the kernel, and a program picks either. A command of the agent could have taken one of
    them before: it would get the key, and see and type along from the middle."""
    path = f"/tmp/.X11-unix/X{number}"
    for address in (path, "\0" + path):
        with socket.socket(_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(START_TIMEOUT_S)
            try:
                sock.connect(address)
                owner = apart.peer(sock)
            except OSError as exc:
                raise RuntimeError(f"the virtual screen lacks an address: {exc}") from exc
            if owner != getattr(os, "getuid")():  # noqa: B009 - Linux only
                raise RuntimeError("another user answers at the virtual screen's address")


class VirtualDisplay:
    """One Xvfb, started for one browser and stopped with it."""

    def __init__(self, width: int = 1920, height: int = 1080) -> None:
        self.size = (width, height)
        self._process: subprocess.Popen[bytes] | None = None
        self._dir: Path | None = None
        self._client: socket.socket | None = None
        self._number = -1

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def env(self) -> dict[str, str]:
        """The environment of a program that draws on this display."""
        env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
        return {**env, "DISPLAY": f":{self._number}", "XAUTHORITY": str(self._authority_file)}

    @property
    def _authority_file(self) -> Path:
        assert self._dir is not None
        return self._dir / "authority"

    async def start(self) -> None:
        await self.stop()
        try:
            await asyncio.to_thread(self._start)
        except BaseException as exc:
            await self.stop()
            if isinstance(exc, OSError):
                raise RuntimeError(f"the virtual screen did not start: {exc}") from exc
            raise

    def _start(self) -> None:
        self._dir = Path(tempfile.mkdtemp(prefix="puck-display-"))
        cookie = secrets.token_bytes(16)
        self._authority_file.write_bytes(_authority(cookie))
        self._authority_file.chmod(0o600)
        width, height = self.size
        log = self._dir / "log"
        read_fd, write_fd = os.pipe()
        try:
            with log.open("wb") as out:
                self._process = subprocess.Popen(
                    [
                        "Xvfb",
                        *("-displayfd", str(write_fd)),
                        *("-screen", "0", f"{width}x{height}x24"),
                        *("-auth", str(self._authority_file)),
                        *("-nolisten", "tcp"),
                        # pictures by way of memory that every user of the machine may read:
                        # not with a user beside us who must not see them
                        *(("-extension", "MIT-SHM") if apart.on() else ()),
                        "-terminate",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=out,
                    pass_fds=(write_fd,),
                )
        except BaseException:
            os.close(read_fd)
            raise
        finally:
            os.close(write_fd)
        number = self._read_number(read_fd)
        if not number.isdigit():
            said = log.read_text(errors="replace").strip().splitlines()
            reason = said[-1][:200] if said else "no answer"
            raise RuntimeError(f"the virtual screen did not start: {reason}")
        self._number = int(number)
        self._client = _connect(self._number, cookie)
        if apart.on():  # after the client that keeps Xvfb running
            _only_ours(self._number)

    @staticmethod
    def _read_number(fd: int) -> str:
        """The display number Xvfb took, once it is ready; empty when it ended or hangs."""
        said = b""
        with os.fdopen(fd, "rb", buffering=0) as pipe:
            while not said.endswith(b"\n"):
                if not select.select([pipe], [], [], START_TIMEOUT_S)[0]:
                    break
                chunk = pipe.read(16)
                if not chunk:
                    break
                said += chunk
        return said.decode("ascii", "replace").strip()

    async def stop(self) -> None:
        client, self._client = self._client, None
        process, self._process = self._process, None
        folder, self._dir = self._dir, None
        if client is not None:
            client.close()
        if process is not None:
            if process.poll() is None:
                process.terminate()
            try:
                await asyncio.to_thread(process.wait, 5)
            except subprocess.TimeoutExpired:
                process.kill()
                await asyncio.to_thread(process.wait)
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)


__all__ = ["VirtualDisplay", "available", "has_screen"]

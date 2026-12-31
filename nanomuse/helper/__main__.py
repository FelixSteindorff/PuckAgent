"""``nanomuse helper``: the program Puck's app starts while "Puck may use this computer" is on.

It talks with the app over its standard input and output, one JSON object a line, so that the
key is in no command line, no environment and no file of its own. When the input ends, so does
the helper: without the app nobody could be asked.

From the app::

    {"type": "start", "hub": "wss://…", "key": "…", "device": "…", "server": "…",
     "name": "…", "lang": "de", "folder": "…", "closed": ["…"]}
    {"type": "answer", "id": "…", "allow": true}
    {"type": "accept_level"}
    {"type": "agreed", "command": "…", "folder": "…", "yes": true}
    {"type": "stop"}

To the app::

    {"type": "state", "state": "connected|connecting|disconnected|refused", "detail": "…"}
    {"type": "level", "level": "cautious", "wanted": "balanced"}
    {"type": "ask", "id": "…", "title": "…", "text": "…", "note": "…", "scope": "…",
     "seconds": 180}
    {"type": "closed", "id": "…", "status": "approved|denied|cancelled"}
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

from nanomuse.certs import ensure_ca_bundle
from nanomuse.helper.core import Helper
from nanomuse.helper.rules import ACTIONS
from nanomuse.hub.client import HubClient
from nanomuse.logger import logger, setup_logging

_LINE_MAX = 1_000_000
_CERTIFICATES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch, Alpine
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora
    "/etc/ssl/ca-bundle.pem",  # openSUSE
    "/etc/ssl/cert.pem",
)


def _keep_to_oneself() -> None:
    """Other programs of the same person cannot read this one's memory, where the key is."""
    if sys.platform.startswith("linux"):
        import ctypes

        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE


def _own_libraries_only_here() -> None:
    """The packed program finds its libraries through a variable that everything it starts would
    inherit. They get back what was there before."""
    if getattr(sys, "frozen", False):
        for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "LIBPATH"):
            before = os.environ.pop(f"{name}_ORIG", None)
            os.environ.pop(name, None)
            if before:
                os.environ[name] = before


def _trust_what_the_system_trusts() -> None:
    """The packed OpenSSL looks where the machine it was built on keeps its certificates. The
    list of this system comes first, with an authority the person added for a relay of their own."""
    if sys.platform.startswith("linux") and not os.environ.get("SSL_CERT_FILE"):
        for path in _CERTIFICATES:
            if os.path.isfile(path):
                os.environ["SSL_CERT_FILE"] = path
                return
    ensure_ca_bundle()


def _read_lines(loop: asyncio.AbstractEventLoop, lines: asyncio.Queue[dict[str, Any] | None]):
    def put(item: dict[str, Any] | None) -> None:
        try:
            loop.call_soon_threadsafe(lines.put_nowait, item)
        except RuntimeError:
            pass  # the loop is closed: we are on the way out

    for raw in iter(lambda: sys.stdin.buffer.readline(_LINE_MAX), b""):
        try:
            said = json.loads(raw)
        except ValueError:
            continue
        if isinstance(said, dict):
            put(said)
    put(None)


async def serve() -> int:
    loop = asyncio.get_running_loop()
    lines: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    threading.Thread(target=_read_lines, args=(loop, lines), daemon=True).start()
    out = sys.stdout.buffer
    speaking = threading.Lock()

    def tell(message: dict[str, Any]) -> None:
        with speaking:
            try:
                out.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
                out.flush()
            except (OSError, ValueError):
                pass  # the app is gone; the end of the input says so too

    start = await lines.get()
    if start is None:
        return 0
    wanted = ("hub", "key", "device", "server", "name", "folder")
    if start.get("type") != "start" or not all(str(start.get(k) or "") for k in wanted):
        logger.error("the first line has to be a complete start message")
        return 2
    closed = [str(p) for p in start.get("closed") or []]
    # this very program: a changed helper would no longer keep the rules
    closed.append(str(Path(__file__).resolve().parent.parent))
    if getattr(sys, "frozen", False):
        closed.append(os.path.dirname(os.path.realpath(sys.executable)))
    # a whole Puck of an earlier or a second installation keeps its keys here
    closed += [str(Path.home() / ".nanomuse"), os.environ.get("NANOMUSE_DATA_DIR") or ""]

    async def push(body: dict[str, Any]) -> bool:
        return await client.push(body)

    helper = Helper(
        folder=Path(str(start["folder"])),
        server=str(start["server"]),
        name=str(start["name"]),
        closed=closed,
        tell=tell,
        push=push,
        lang=str(start.get("lang") or "en"),
    )
    client = HubClient(
        url=str(start["hub"]),
        api_key=str(start["key"]),
        device_id=str(start["device"]),
        name=helper.name,
        actions=list(ACTIONS),
        on_call=helper.on_call,
        on_state=lambda state, detail: tell({"type": "state", "state": state, "detail": detail}),
    )
    start.clear()
    await asyncio.to_thread(helper.tidy)
    helper.say_level()
    client.start()
    try:
        while (said := await lines.get()) is not None:
            kind = said.get("type")
            if kind == "answer":
                allow = said.get("allow") is True
                helper.questions.answer(str(said.get("id") or ""), allow, "computer")
            elif kind == "accept_level":
                helper.accept_level()
            elif kind == "agreed":
                command, folder = str(said.get("command") or ""), str(said.get("folder") or "")
                helper.questions.agree(command, folder, said.get("yes") is True)
            elif kind == "stop":
                break
    finally:
        await client.stop()
        await helper.close()
    return 0


def main() -> int:
    setup_logging("INFO")
    _keep_to_oneself()
    _own_libraries_only_here()
    _trust_what_the_system_trusts()
    try:
        return asyncio.run(serve())
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    # a running command may hold a thread; the person said stop, so nothing waits for it
    code = main()
    sys.stdout.flush()
    os._exit(code)

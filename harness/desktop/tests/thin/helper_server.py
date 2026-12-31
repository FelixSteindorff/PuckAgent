"""A throwaway relay and Puck server for helper.mjs. One JSON object a line comes in, ``{"call":
action, "args": {…}}``, ``{"level": mode}`` or ``{"sign_out": key prefix}``, and one goes out for it."""

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path

import httpx
import uvicorn

from nanomuse.config import Settings
from nanomuse.hub.client import HubError
from nanomuse.llm import MockLLM
from nanomuse.server import create_app
from nanomuse.server.service import MuseService

work = Path(sys.argv[1])
root = Path(__file__).resolve().parents[4]


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def out(**message) -> None:
    print("@" + json.dumps(message), flush=True)


async def main() -> None:
    at, base_port = port(), port()
    relay = f"http://127.0.0.1:{base_port}"
    log = work / "relay.log"
    env = {
        **os.environ, "PYTHONPATH": str(root / "cloud"), "CLOUD_DB": str(work / "cloud.db"),
        "PUBLIC_BASE": relay, "GITHUB_COLLECT": "0", "CODE_SENDER": "log",
    }  # fmt: skip
    with log.open("wb") as fh:
        proc = subprocess.Popen(
            [sys.executable, "-m", "nanomuse_cloud", "--port", str(base_port)],
            env=env, cwd=work, stdout=fh, stderr=fh,
        )  # fmt: skip
    settings = Settings()
    settings.data_dir = work / "data"
    settings.agent.workspace = work / "workspace"
    settings.server.token = "tok"
    settings.cloud.base_url = relay
    settings.sentinel.mode = "strict"
    settings.llm.api_key = "test"
    settings.ensure_dirs()
    svc = MuseService(settings, llm=MockLLM([]))
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings, service=svc), port=at, log_level="error")
    )
    running = asyncio.create_task(server.serve())
    async with httpx.AsyncClient() as http:
        for _ in range(200):
            try:
                if (await http.get(relay + "/v1/config")).status_code == 200 and server.started:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
    await svc.hub.request_code("kim@example.org")
    while not (code := re.search(r"verification code .*: (\d+)", log.read_text())):
        await asyncio.sleep(0.05)
    await svc.hub.verify("kim@example.org", code[1])
    out(ready=f"http://127.0.0.1:{at}/#token=tok")

    async def do(said: dict) -> None:
        try:
            if "call" in said:
                desks = [d for d in svc.hub.others() if d.get("online") and "level" in d["actions"]]
                if not desks:
                    raise HubError("device_offline", "no computer")
                body = await svc.hub.call(desks[0]["id"], said["call"], said["args"], timeout=60)
                out(id=said["id"], ok=True, body=body)
            elif "level" in said:
                svc.update_settings({"sentinel_mode": said["level"]})
                out(id=said["id"], ok=True)
            elif "sessions" in said:
                out(id=said["id"], ok=True, body=await svc.hub.sessions())
            elif "sign_out" in said:
                await svc.hub.cloud._request("DELETE", f"/v1/me/sessions/{said['sign_out']}")
                out(id=said["id"], ok=True)
        except HubError as exc:
            out(id=said["id"], ok=False, error=exc.code, message=exc.message)

    lines: asyncio.Queue[str | None] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def read() -> None:
        for line in sys.stdin:
            loop.call_soon_threadsafe(lines.put_nowait, line)
        loop.call_soon_threadsafe(lines.put_nowait, None)

    threading.Thread(target=read, daemon=True).start()
    tasks = set()
    while (line := await lines.get()) is not None:
        tasks.add(asyncio.create_task(do(json.loads(line))))
    proc.terminate()
    server.should_exit = True
    await running


asyncio.run(main())

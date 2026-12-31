"""The server and the helper on a person's computer together: the key, the level, the refusals in
words; and once the whole way with a real relay between a server, a helper and a phone."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from nanomuse.cloud import CloudError
from nanomuse.config import Settings
from nanomuse.helper.rules import ACTIONS
from nanomuse.hub.client import HubClient, HubError
from nanomuse.hub.helpers import QUESTION_S, Helpers, is_helper, refusal
from nanomuse.llm import MockLLM
from nanomuse.server import create_app
from nanomuse.server.service import HubService, MuseService

ROOT = Path(__file__).resolve().parent.parent
#: PUCK_HELPER=harness/desktop/helper/puck-helper tries the packed program on the whole way
HELPER = os.environ.get("PUCK_HELPER", "").split() or [sys.executable, "-m", "nanomuse.helper"]
DESK = {"id": "desk", "name": "Desk", "kind": "computer", "online": True, "actions": [*ACTIONS]}
FULL = {"id": "full", "name": "Old", "kind": "computer", "online": True, "actions": ["info"]}
PHONE = {"id": "phone", "name": "Phone", "kind": "phone", "online": True, "actions": ["info"]}


def test_refusals_say_what_to_do_instead() -> None:
    assert is_helper(DESK) and not is_helper(PHONE) and not is_helper(None)
    assert "device_shell" in refusal(DESK, "task")
    assert "helper on Desk" in refusal(DESK, "screen")
    assert "takes no tasks" in refusal(FULL, "task")
    for device, action in ((DESK, "shell"), (PHONE, "task"), (FULL, "shell"), ({}, "task")):
        assert refusal(device, action) == ""


class Hub:
    """What :class:`Helpers` needs of the service."""

    def __init__(self, mode: str = "strict") -> None:
        self.settings = SimpleNamespace(
            sentinel=SimpleNamespace(mode=mode), hub=SimpleNamespace(enabled=True)
        )
        self.devices = [DESK, FULL, PHONE]
        connected = asyncio.Event()
        connected.set()
        self.client: Any = SimpleNamespace(
            connected=connected, others=lambda: self.devices, call=self._sent
        )
        self.called: list[tuple[str, str, Any]] = []
        self.fails = False
        self.device_id = "server"
        self.signed_in = True

    async def _sent(self, to: str, action: str, args: Any, **more: Any) -> dict[str, Any]:
        self.called.append((to, action, more.get("timeout")))
        return {}

    async def call(self, to: str, action: str, args: Any, timeout: float = 0) -> dict[str, Any]:
        self.called.append((to, action, args))
        if self.fails:
            raise HubError("device_offline", "gone")
        return {}

    def device(self, device_id: str) -> dict[str, Any] | None:
        return next((d for d in self.devices if d["id"] == device_id), None)


async def test_the_level_is_told_once_for_each_connection_and_change() -> None:
    hub = Hub()
    helpers = Helpers(hub)  # type: ignore[arg-type]

    async def told() -> list[Any]:
        helpers.tell_level()
        await asyncio.sleep(0.01)
        out = [args for _, _, args in hub.called]
        assert {(to, action) for to, action, _ in hub.called} <= {("desk", "level")}
        hub.called.clear()
        return out

    assert await told() == [{"level": "cautious"}]
    assert await told() == []
    hub.settings.sentinel.mode = "auto"
    assert await told() == [{"level": "independent"}]
    hub.devices = [{**DESK, "online": False}]
    assert await told() == []
    hub.devices = [DESK]
    hub.fails = True
    assert len(await told()) == 1
    assert len(await told()) == 1, "what did not arrive is said again"
    hub.client.connected.clear()
    assert await told() == []


async def test_a_call_that_may_be_asked_about_gets_the_time_for_it() -> None:
    hub = Hub()
    hub.helpers = Helpers(hub)  # type: ignore[attr-defined, arg-type]
    for to, action, timeout in (
        ("desk", "shell", 150 + QUESTION_S),
        ("desk", "info", 150),
        ("full", "shell", 150),
    ):
        await HubService.call(hub, to, action, {}, timeout=150)  # type: ignore[arg-type]
        assert hub.called.pop() == (to, action, timeout)
    with pytest.raises(HubError, match="no Puck runs on Desk"):
        await HubService.call(hub, "desk", "task", {})  # type: ignore[arg-type]
    assert hub.called == []


@pytest.mark.parametrize(
    ("named", "ours", "used"),
    [
        ("https://relay.example", "http://relay:8787", "https://relay.example"),
        ("http://127.0.0.1:8787", "https://relay.example", "https://relay.example"),
        ("http://127.0.0.1:8787", "http://127.0.0.1:8787", "http://127.0.0.1:8787"),
        ("", "http://relay:8787", "http://relay:8787"),
    ],
)
async def test_the_key_comes_with_the_address_for_the_world(
    named: str, ours: str, used: str
) -> None:
    class Cloud:
        base_url = ours
        api_key = ""

        async def me(self) -> dict[str, Any]:
            return {"base_url": named}

        async def session_key(self, device: str, ttl: int) -> dict[str, Any]:
            assert (device, ttl) == ("Desk", 90 * 86400)
            return {"api_key": "k", "expires_at": 5}

    hub = Hub()
    hub.cloud = Cloud()  # type: ignore[attr-defined]
    hub._key = lambda: "own"  # type: ignore[attr-defined]
    issued = await Helpers(hub).key("Desk")  # type: ignore[arg-type]
    assert issued == {
        "api_key": "k",
        "expires_at": 5,
        "base_url": used,
        "hub": used.replace("http", "ws", 1) + "/v1/hub",
        "server": "server",
        "level": "cautious",
    }
    hub.signed_in = False
    with pytest.raises(CloudError):
        await Helpers(hub).key("Desk")  # type: ignore[arg-type]


# ---------------------------------------------------------------------- the whole way
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for(what: Callable[[], Any], timeout: float = 15.0) -> Any:
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if value := what():
            return value
        time.sleep(0.03)
    raise AssertionError("it did not happen in time")


@pytest.fixture
def relay(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    port = free_port()
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "cloud"),
        "CLOUD_DB": str(tmp_path / "relay" / "cloud.db"),
        "PUBLIC_BASE": f"http://127.0.0.1:{port}",
        "GITHUB_COLLECT": "0",
        "CODE_SENDER": "log",
    }
    (tmp_path / "relay").mkdir()
    log = tmp_path / "relay" / "log"
    with log.open("wb") as out:
        proc = subprocess.Popen(
            [sys.executable, "-m", "nanomuse_cloud", "--port", str(port), "--log-level", "info"],
            env=env,
            cwd=tmp_path,
            stdout=out,
            stderr=out,
        )
    base = f"http://127.0.0.1:{port}"
    try:

        def up() -> bool:
            if proc.poll() is not None:
                pytest.skip("the relay does not start here: " + log.read_text()[-200:])
            try:
                return httpx.get(base + "/v1/config").status_code == 200
            except httpx.HTTPError:
                return False

        wait_for(up, 30)
        yield base, log
    finally:
        proc.terminate()
        proc.wait(10)


class Computer:
    """The helper as a process of its own, and the app beside it."""

    def __init__(self, home: Path, issued: dict[str, Any]):
        self.said: list[dict[str, Any]] = []
        self.asked: queue.Queue[dict[str, Any]] = queue.Queue()
        self.proc = subprocess.Popen(
            HELPER,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
            cwd=ROOT,
        )
        threading.Thread(target=self._listen, daemon=True).start()
        self.tell(
            type="start",
            hub=issued["hub"],
            key=issued["api_key"],
            server=issued["server"],
            device="desk-1",
            name="Desk",
            folder=str(home / ".config" / "helper"),
        )

    def _listen(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            message = json.loads(line)
            self.said.append(message)
            if message["type"] == "ask":
                self.asked.put(message)

    def tell(self, **message: Any) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(message).encode() + b"\n")
        self.proc.stdin.flush()

    def last(self, kind: str) -> dict[str, Any]:
        return next((m for m in reversed(self.said) if m["type"] == kind), {})


@pytest.mark.skipif(os.name == "nt", reason="the command is a POSIX one")
def test_the_whole_way(relay: tuple[str, Path], tmp_path: Path, settings: Settings) -> None:
    base, log = relay
    s = settings
    s.server.token = "tok"
    s.cloud.base_url = base
    s.sentinel.mode = "ask"
    svc = MuseService(s, llm=MockLLM([]))
    home = tmp_path / "home"
    home.mkdir()
    (home / "old.txt").write_text("before")
    client = TestClient(create_app(s, service=svc), headers={"Authorization": "Bearer tok"})
    with client:
        assert client.post("/api/computer/key", json={"name": "Desk"}).status_code == 409
        client.post("/api/cloud/code", json={"identifier": "kim@example.org"}).raise_for_status()
        code = wait_for(lambda: re.search(r"verification code .*: (\d+)", log.read_text()))[1]
        client.post(
            "/api/cloud/verify", json={"identifier": "kim@example.org", "code": code}
        ).raise_for_status()
        password = "a throwaway one 42"
        client.post("/api/cloud/password", json={"password": password}).raise_for_status()
        assert client.portal is not None
        portal = client.portal

        def call(action: str, **args: Any) -> dict[str, Any]:
            return portal.call(lambda: svc.hub.call("desk-1", action, args, timeout=20))

        assert TestClient(client.app).post("/api/computer/key", json={}).status_code == 401
        issued = client.post("/api/computer/key", json={"name": "Desk"}).json()
        desk = Computer(home, issued)
        try:
            wait_for(lambda: desk.last("state").get("state") == "connected")
            # the level the person chose arrives by itself, and asks once before it counts
            question = desk.asked.get(timeout=10)
            assert "Balanced" in question["text"]
            desk.tell(type="answer", id=question["id"], allow=True)
            wait_for(lambda: desk.last("level").get("level") == "balanced")
            info = call("info")
            assert info["helper"] is True and info["name"] == "Desk"
            # what the level allows, without a question
            data = base64.b64encode(b"new").decode()
            call("file.put", path=str(home / "new.txt"), data=data)
            assert (home / "new.txt").read_text() == "new" and desk.asked.empty()
            assert base64.b64decode(call("file.get", path=str(home / "old.txt"))["data"]) == (
                b"before"
            )
            with pytest.raises(HubError, match="closed on this computer"):
                call("files", path=str(home / ".ssh"))
            with pytest.raises(HubError, match="no Puck runs on Desk"):
                call("task", text="x")

            # a phone answers, with the card the iPhone app knows
            signed = httpx.post(
                base + "/v1/auth/login",
                json={
                    "identifier": "kim@example.org",
                    "password": password,
                    "device": "Phone",
                    "device_id": "phone-1",
                    "device_kind": "phone",
                },
            ).json()
            answered: list[dict[str, Any]] = []

            def run_phone(stop: threading.Event) -> None:
                async def phone() -> None:
                    one = HubClient(
                        issued["hub"], signed["api_key"], "phone-1", "Phone",
                        actions=["info", "approve.any"], kind="phone",
                    )  # fmt: skip
                    frames: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
                    usual = one._on_frame

                    def on_frame(frame: dict[str, Any]) -> None:
                        if frame.get("type") == "event" and not frame.get("id"):
                            frames.put_nowait(frame)
                        usual(frame)

                    one._on_frame = on_frame  # type: ignore[method-assign]
                    one.start()
                    while not stop.is_set():
                        try:
                            frame = await asyncio.wait_for(frames.get(), 0.1)
                        except TimeoutError:
                            continue
                        body = frame["body"]
                        answered.append(body)
                        if body["stage"] == "approval":
                            said = {"approval_id": body["approval_id"], "allow": True}
                            answered.append(await one.call(frame["from"]["id"], "approve", said))
                    await one.stop()

                asyncio.run(phone())

            stop = threading.Event()
            thread = threading.Thread(target=run_phone, args=(stop,))
            thread.start()
            try:
                wait_for(lambda: (svc.hub.device("phone-1") or {}).get("online"))
                done = call("shell", command="echo from the desk", cwd=str(home))
                assert done["stdout"] == "from the desk\n"
                assert answered[0]["any_device"] is True
                assert answered[0]["task"]["title"] == "Allow Puck to do this on Desk?"
                wait_for(lambda: len(answered) == 3)
                assert {"ok": True} in answered
                assert any(b.get("status") == "approved" for b in answered)
            finally:
                stop.set()
                thread.join(10)

            # the server cannot agree to its own step
            desk.asked.get(timeout=5)  # the one the phone answered
            asking = threading.Thread(
                target=lambda: pytest.raises(
                    HubError, call, "file.put", path=str(home / "old.txt"), data=data, force=True
                )
            )
            asking.start()
            question = desk.asked.get(timeout=10)
            own = {"approval_id": question["id"], "allow": True}
            hub = svc.hub.client
            assert hub is not None
            said = portal.call(lambda: hub.call("desk-1", "approve", own, timeout=20))
            assert said == {"ok": False}
            desk.tell(type="answer", id=question["id"], allow=False)
            asking.join(10)
            assert (home / "old.txt").read_text() == "before"

            # a more careful level counts at once
            client.put("/api/settings", json={"sentinel_mode": "strict"}).raise_for_status()
            wait_for(lambda: desk.last("level") == {
                "type": "level", "level": "cautious", "wanted": "cautious",
            })  # fmt: skip
            # signed out: the hub lets it go
            httpx.post(
                issued["base_url"] + "/v1/auth/sign-out",
                headers={"Authorization": f"Bearer {issued['api_key']}"},
                json={},
            ).raise_for_status()
            wait_for(lambda: desk.last("state").get("state") == "refused")
        finally:
            assert desk.proc.stdin is not None
            desk.proc.stdin.close()
            assert desk.proc.wait(15) == 0

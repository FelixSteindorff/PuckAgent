"""The look for model servers: where it may look, what it asks, and what it leaves alone.
Only servers of the test's own on 127.0.0.1."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from nanomuse.server import local_models
from nanomuse.server.local_models import BadRange, LocalModels, read_range


class Fake:
    """One server: a status, a body, and every request it got."""

    def __init__(self, status: int = 200, body: Any = None, headers: dict[str, str] | None = None):
        self.seen: list[tuple[str, str, dict[str, str]]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                fake.seen.append((self.command, self.path, dict(self.headers)))
                data = json.dumps(body).encode()
                self.send_response(status)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = do_GET

            def log_message(self, *args: Any) -> None:
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture()
def fakes() -> Iterator[list[Fake]]:
    made: list[Fake] = []
    yield made
    for f in made:
        f.close()


async def look(scan: LocalModels, typed: str) -> dict[str, Any]:
    scan.start(typed)
    assert scan._task is not None
    await scan._task
    return scan.view()


@pytest.mark.parametrize(
    ("typed", "code"),
    [
        ("8.8.8.0/24", "range_public"),
        ("0.0.0.0/0", "range_public"),
        ("169.254.169.254", "range_public"),
        ("100.64.0.0/24", "range_public"),
        ("172.32.0.0/24", "range_public"),
        ("192.168.0.0/16", "range_large"),
        ("10.0.0.0/23", "range_large"),
        ("router.example", "range_unreadable"),
        ("http://192.168.1.1", "range_unreadable"),
        ("::1", "range_unreadable"),
    ],
)
def test_a_range_that_is_not_looked_at(typed: str, code: str) -> None:
    with pytest.raises(BadRange) as refused:
        read_range(typed)
    assert refused.value.code == code


def test_a_range_as_people_type_it() -> None:
    assert str(read_range("192.168.7.*")) == "192.168.7.0/24"
    assert str(read_range(" 10.1.2.77/24 ")) == "10.1.2.0/24"
    assert str(read_range("172.16.0.9")) == "172.16.0.9/32"


async def test_finds_with_one_reading_question_and_no_key(
    fakes: list[Fake], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-never")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    models = {"object": "list", "data": [{"id": "qwen3:8b", "owned_by": "library"}]}
    fakes += [Fake(200, models), Fake(401, {"error": "key"}), Fake(200, {"hello": "printer"})]
    scan = LocalModels()
    scan.ports = {f.port: f"kind {i}" for i, f in enumerate(fakes)}
    view = await look(scan, "127.0.0.1")
    assert view["state"] == "done" and view["done"] == view["total"] == 3
    found = {f["port"]: f for f in view["found"]}
    assert set(found) == {fakes[0].port, fakes[1].port}
    assert found[fakes[0].port]["models"] == ["qwen3:8b"]
    assert found[fakes[0].port]["kind"] == "Ollama"
    assert found[fakes[0].port]["address"] == f"http://127.0.0.1:{fakes[0].port}/v1"
    assert found[fakes[1].port]["needs_key"] and not found[fakes[1].port]["models"]
    for fake in fakes:
        assert [(m, p) for m, p, _ in fake.seen] == [("GET", "/v1/models")]
        assert "sk-never" not in str(fake.seen)
        assert not {"authorization", "x-api-key", "cookie"} & {k.lower() for k in fake.seen[0][2]}


async def test_no_redirect_is_followed(fakes: list[Fake]) -> None:
    models = {"data": [{"id": "elsewhere"}]}
    fakes.append(Fake(200, models))
    fakes.append(
        Fake(302, {}, {"Location": f"http://127.0.0.1:{fakes[0].port}/v1/models"}),
    )
    scan = LocalModels()
    scan.ports = {fakes[1].port: "x"}
    view = await look(scan, "127.0.0.1")
    assert view["found"] == [] and fakes[1].seen and not fakes[0].seen


async def test_never_more_than_so_many_at_once_and_it_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = most = 0
    hosts: set[str] = set()

    async def ask(self: Any, client: Any, host: str, port: int, mine: Any) -> None:
        nonlocal now, most
        now += 1
        most = max(most, now)
        hosts.add(host)
        try:
            await asyncio.sleep(0.01)
        finally:
            now -= 1

    monkeypatch.setattr(LocalModels, "_ask", ask)
    scan = LocalModels(own_port=8000)
    scan.addresses = lambda: [ipaddress.IPv4Address("192.168.7.5")]
    view = await look(scan, "")
    assert most <= local_models.AT_ONCE
    # its own network and itself; its own port is not asked
    assert view["range"] == "192.168.7.0/24" and view["total"] == 255 * 4 - 2
    assert all(h == "127.0.0.1" or h.startswith("192.168.7.") for h in hosts)

    scan.start("")
    await asyncio.sleep(0.02)
    await scan.stop()
    assert scan.view()["state"] == "stopped" and scan.done < scan.total and now == 0


def test_without_a_network_of_its_own_it_asks_for_a_range() -> None:
    scan = LocalModels()
    scan.addresses = list
    with pytest.raises(BadRange) as refused:
        scan.start("")
    assert refused.value.code == "range_none" and scan.state == "idle"

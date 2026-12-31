from __future__ import annotations

import http.client
import json
import threading
from collections.abc import Iterator

import pytest
from conftest import PIN
from fakes import PASSWORD, SECRET, FakeProvider
from person import Person

from puck_tresor.desk import Desk
from puck_tresor.server import make_server

TOKEN = "k" * 40
SHOP = "https://shop.com/login"


class Client:
    def __init__(self, port: int):
        self.port = port

    def __call__(
        self, path: str, body: object = None, method: str = "POST", **headers: str
    ) -> tuple[int, dict]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Authorization": f"Bearer {TOKEN}", **headers}
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        connection.request(method, path, data, headers)
        answer = connection.getresponse()
        out = json.loads(answer.read())
        connection.close()
        return answer.status, out


@pytest.fixture
def client(desk: Desk) -> Iterator[Client]:
    server = make_server(desk, TOKEN, ("127.0.0.1", 0))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}).start()
    yield Client(server.server_address[1])
    server.shutdown()
    server.server_close()


def opened(client: Client, person: Person) -> str:
    """Asked by Puck, answered by somebody, all of it over the wire."""
    person.send = lambda message: client("/v1/person", message)[1]
    status, asked = client("/v1/request", {"task": "t1", "reason": "why not", "url": SHOP})
    assert status == 200 and asked["state"] == "waiting"
    assert person.answer(minutes=5, kind="pin", pin=PIN)["vault"]["locks_in"] == 300
    return str(client("/v1/wait", {"id": asked["id"]})[1]["grant"])


def test_the_whole_way(client: Client, person: Person, capfd: pytest.CaptureFixture[str]) -> None:
    grant = opened(client, person)
    status, found = client("/v1/logins", {"grant": grant, "url": SHOP})
    assert status == 200 and SECRET not in json.dumps(found)
    assert found["site"] == "shop.com"
    wanted = {"grant": grant, "url": SHOP, "id": found["logins"][0]["id"]}
    assert client("/v1/login", wanted) == (200, {"username": "me", "password": SECRET})
    assert client("/v1/code", wanted) == (200, {"code": "123456", "seconds": 20})
    evil = {**wanted, "url": "https://evil.com/"}
    assert client("/v1/login", evil) == (403, {"error": "wrong_site"})
    assert client("/v1/status")[1] == {
        "missing": "",
        "waiting": False,
        "open": True,
        "confirm": True,
    }
    assert client("/v1/lock")[1]["open"] is False
    assert client("/v1/login", wanted) == (403, {"error": "locked"})
    log = "".join(capfd.readouterr())
    assert "/v1/login refused wrong_site" in log
    for secret in (SECRET, PASSWORD, "123456", grant, PIN, "why not", "evil.com", TOKEN):
        assert secret not in log


@pytest.mark.parametrize(
    "given", ["", "Bearer ", "Bearer " + "x" * 40, TOKEN, f"bearer {TOKEN}", f"Bearer {TOKEN}ä"]
)
def test_only_with_the_key(client: Client, provider: FakeProvider, given: str) -> None:
    for path in ("/v1/request", "/v1/person", "/v1/status", "/v1/lock", "/v1/login", "/nothing"):
        given_raw = given.encode("latin-1").decode("latin-1")
        assert client(path, Authorization=given_raw) == (401, {"error": "not_signed_in"})
    assert not provider.is_open


def test_health_says_nothing(client: Client) -> None:
    assert client("/healthz", method="GET", Authorization="") == (200, {"ok": True})
    assert client("/v1/status", method="GET")[0] == 404


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"[]",
        b"{",
        b"\xff",
        {"url": 5},
        {"url": SHOP},
        {"url": SHOP, "task": "x" * 300},
    ],
)
def test_broken_requests(client: Client, provider: FakeProvider, body: object) -> None:
    status, answer = client("/v1/request", body)
    assert status == 400 and answer["error"] in ("bad_request", "bad_address")
    assert not provider.is_open


def test_pages_and_large_bodies_are_turned_away(client: Client) -> None:
    assert client("/v1/status", Origin="https://evil.com")[0] == 403
    assert client("/v1/status", b" " * 70_000)[0] == 413


def test_an_error_inside_locks_and_stays_quiet(
    client: Client,
    person: Person,
    provider: FakeProvider,
    monkeypatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    grant = opened(client, person)

    def broken(entry_id: str) -> None:
        raise RuntimeError(SECRET)

    monkeypatch.setattr(provider, "entry", broken)
    status, answer = client("/v1/login", {"grant": grant, "url": SHOP, "id": "shop"})
    assert (status, answer) == (500, {"error": "failed"}) and not provider.is_open
    assert SECRET not in "".join(capfd.readouterr())


def test_a_short_key_is_no_key(desk: Desk) -> None:
    with pytest.raises(ValueError):
        make_server(desk, "short", ("127.0.0.1", 0))

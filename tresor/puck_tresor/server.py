"""The guard's few HTTP calls, for Puck on the internal network only.

Every call but ``/healthz`` carries the key both containers got at installation. Answers are JSON;
a refusal is ``{"error": code}``. ``/v1/person`` is the one call Puck makes for somebody else: it
passes on what a person's device sealed for the guard, and the sealed answer. The log has the call
and its outcome, never what was asked for.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import signal
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from puck_tresor.desk import Desk
from puck_tresor.guard import Refused

MAX_BODY = 65_536
STATUS = {
    "bad_request": 400,
    "bad_address": 400,
    "not_found": 404,
    "limit": 429,
    "unavailable": 502,
}


def _text(body: dict[str, Any], name: str, longest: int = 4096) -> str:
    value = body.get(name, "")
    if not isinstance(value, str) or len(value) > longest:
        raise Refused("bad_request")
    return value


def _lock(desk: Desk, body: dict[str, Any]) -> dict[str, Any]:
    desk.guard.lock("puck")
    return desk.ready()


CALLS: dict[str, Callable[[Desk, dict[str, Any]], dict[str, Any]]] = {
    "/v1/status": lambda desk, body: desk.ready(),
    "/v1/public": lambda desk, body: desk.public(),
    "/v1/person": lambda desk, body: desk.person(body),
    "/v1/means": lambda desk, body: desk.means(),
    "/v1/confirm": lambda desk, body: desk.confirm(body),
    "/v1/request": lambda desk, body: desk.request(body),
    "/v1/wait": lambda desk, body: desk.wait(body),
    "/v1/cancel": lambda desk, body: desk.cancel(body),
    "/v1/lock": _lock,
    "/v1/logins": lambda desk, body: {
        "logins": desk.guard.logins(_text(body, "grant"), _text(body, "url")),
        "site": desk.guard.domain(_text(body, "url")),
    },
    "/v1/login": lambda desk, body: dict(
        desk.guard.login(_text(body, "grant"), _text(body, "id"), _text(body, "url"))
    ),
    "/v1/code": lambda desk, body: desk.guard.code(
        _text(body, "grant"), _text(body, "id"), _text(body, "url")
    ),
}
# asked again and again while somebody waits
QUIET = ("/v1/status", "/v1/public", "/v1/person", "/v1/wait")


def make_server(desk: Desk, token: str, address: tuple[str, int]) -> ThreadingHTTPServer:
    if len(token) < 32:
        raise ValueError("the token has to have at least 32 characters")
    expected = hashlib.sha256(f"Bearer {token}".encode()).digest()

    class Handler(BaseHTTPRequestHandler):
        timeout = 20
        server_version = "tresor"
        sys_version = ""

        def _answer(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _refuse(self, status: int, code: str) -> None:
            self.close_connection = True
            self._answer(status, {"error": code})

        def do_GET(self) -> None:
            if self.path == "/healthz":
                self._answer(200, {"ok": True})
            else:
                self._refuse(404, "not_found")

        def do_POST(self) -> None:
            given = self.headers.get("Authorization", "").encode("utf-8", "replace")
            if not hmac.compare_digest(hashlib.sha256(given).digest(), expected):
                return self._refuse(401, "not_signed_in")
            # Puck's own code sends none; a page in a browser does
            if self.headers.get("Origin") is not None:
                return self._refuse(403, "origin")
            call = CALLS.get(self.path)
            length = self.headers.get("Content-Length", "")
            if call is None:
                return self._refuse(404, "not_found")
            if not length.isdigit() or int(length) > MAX_BODY:
                return self._refuse(413, "bad_request")
            try:
                body = json.loads(self.rfile.read(int(length)) or b"{}")
                if not isinstance(body, dict):
                    raise Refused("bad_request")
                answer = call(desk, body)
            except ValueError:
                return self._refuse(400, "bad_request")
            except Refused as exc:
                note(f"{self.path} refused {exc.code}")
                return self._refuse(STATUS.get(exc.code, 403), exc.code)
            except OSError:
                raise
            except Exception as exc:  # noqa: BLE001 - its text may hold what must not be logged
                note(f"{self.path} failed {type(exc).__name__}")
                desk.guard.lock("error")
                return self._refuse(500, "failed")
            if self.path not in QUIET:
                note(f"{self.path} done")
            self._answer(200, answer)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request: Any, client_address: Any) -> None:
            note("connection lost")

    return Server(address, Handler)


def note(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def run(desk: Desk, token: str, address: tuple[str, int]) -> None:
    server = make_server(desk, token, address)
    stop = threading.Event()

    def ticker() -> None:
        while not stop.wait(5):
            desk.tick()

    def quit_(*_: object) -> None:
        stop.set()
        threading.Thread(target=server.shutdown).start()

    signal.signal(signal.SIGTERM, quit_)
    signal.signal(signal.SIGINT, quit_)
    threading.Thread(target=ticker, daemon=True).start()
    note("ready, locked")
    try:
        server.serve_forever()
    finally:
        desk.guard.lock("stop")

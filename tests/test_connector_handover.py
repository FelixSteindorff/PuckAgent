"""A sign-in that begins in the desktop app's window and ends in the browser."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from nanomuse import connectors
from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.server import handover
from nanomuse.server.api import create_app
from nanomuse.server.service import MuseService
from tests.test_connectors import Vendor

HERE = {"Origin": "https://puck.test"}


class Puck:
    """One server, seen by the window that begins and by a browser that knows nothing."""

    def __init__(self, app: Any, vendor: str):
        self.window = TestClient(app, base_url="https://puck.test")
        self.window.headers["Authorization"] = "Bearer secret-token"
        self.browser = TestClient(app, base_url="https://puck.test")
        self.vendor = vendor

    def begin(self, **more: Any) -> tuple[str, dict[str, str]]:
        body = {"window": True, **more}
        said = self.window.post("/api/connectors/vendor", json=body, headers=HERE)
        assert said.status_code == 200, said.text
        asked = {k: v[0] for k, v in parse_qs(urlsplit(said.json()["sign_in"]).query).items()}
        assert asked["code_challenge_method"] == "S256"
        back = urlsplit(asked["redirect_uri"]).path
        return back, {"code": "good", "state": asked["state"], "iss": self.vendor}

    def comes_back(self, back: str, answer: dict[str, str], who: TestClient | None = None) -> str:
        said = (who or self.browser).get(back, params=answer, follow_redirects=False)
        assert said.status_code == 303
        return str(said.headers["location"])

    def enter(self, code: str, who: TestClient | None = None) -> Any:
        return (who or self.window).post("/api/connectors/sign-in/code", json={"code": code})

    def added(self) -> list[str]:
        return list(self.window.get("/api/connectors").json()["added"])


@pytest.fixture
def puck(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[Puck]:
    pytest.importorskip("mcp.client.oauth")
    settings.server.token = "secret-token"
    server = ThreadingHTTPServer(("127.0.0.1", 0), Vendor)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    row = {"id": "vendor", "name": "Vendor", "url": base + "/mcp", "auth": {"kind": "oauth"}}
    monkeypatch.setattr(connectors, "entry", lambda _id: row)
    app = create_app(settings, MuseService(settings, llm=MockLLM([])))
    with TestClient(app) as running:
        puck = Puck(app, base)
        # all of them on the loop the server lives on
        puck.window.portal = puck.browser.portal = running.portal
        yield puck
    server.shutdown()


def shown(where: str) -> str:
    assert where.startswith("/#sign-in-code="), where
    return where.partition("=")[2]


def test_the_browser_gets_a_code_and_the_window_connects_with_it(puck: Puck) -> None:
    where = puck.comes_back(*puck.begin())
    code = shown(where)
    assert len(code) == 8 and "good" not in where and puck.browser.cookies == {}
    assert puck.added() == [], "coming back connects nothing"
    done = puck.enter(f"{code[:4]} {code[4:]}")
    assert done.json() == {"connected": "vendor"} and puck.added() == ["vendor"]
    assert puck.enter(code).status_code == 400, "a code is used once"


def test_a_code_is_worth_nothing_outside_the_window_that_began(puck: Puck) -> None:
    code = shown(puck.comes_back(*puck.begin()))
    assert puck.enter(code, puck.browser).status_code == 401
    # somebody with the app's token, but in another program
    puck.browser.headers["Authorization"] = "Bearer secret-token"
    assert puck.enter(code, puck.browser).status_code == 400
    assert puck.added() == []
    assert puck.enter(code).status_code == 200


def test_the_window_is_not_told_the_code_nor_that_there_is_one(puck: Puck) -> None:
    # somebody who sent another person the link, to get at their account, has only the window
    back, answer = puck.begin()
    before = puck.enter("00000000")
    code = shown(puck.comes_back(back, answer))
    after = puck.enter("00000000" if code != "00000000" else "00000001")
    assert (before.status_code, before.text) == (after.status_code, after.text)
    assert code not in puck.window.get("/api/connectors").text
    for _ in range(handover.TRIES - 2):
        last = puck.enter("abc")
    assert "Too many" in last.json()["detail"]
    assert puck.enter(code).status_code == 400 and puck.added() == []


def test_a_return_that_nobody_began_or_that_comes_again_is_refused(puck: Puck) -> None:
    back, answer = puck.begin()
    assert "connector=failed" in puck.comes_back(back, {**answer, "state": "made-up"})
    assert "connector=failed" in puck.comes_back(back, {"code": "good"})
    code = shown(puck.comes_back(back, answer))
    # again, and with a code for somebody else's account: neither replaces the first
    assert puck.comes_back(back, answer) == "/#sign-in-failed=expired"
    assert puck.comes_back(back, {**answer, "code": "theirs"}) == "/#sign-in-failed=expired"
    assert puck.enter(code).status_code == 200
    assert "connector=failed" in puck.comes_back(back, answer), "nor after it is done"
    assert puck.added() == ["vendor"]


def test_what_was_begun_in_a_browser_still_ends_only_there(puck: Puck) -> None:
    back, answer = puck.begin(window=False)
    assert "connector=failed" in puck.comes_back(back, answer)
    assert puck.enter("12345678").status_code == 400
    # a cookie of a window's sign-in is not carried over into one of the browser's
    puck.begin()
    back, answer = puck.begin(window=False)
    assert "connector=failed" in puck.comes_back(back, answer)
    assert puck.comes_back(back, answer, puck.window) == "/?connector=vendor#connections"


def test_a_new_start_ends_the_one_before(puck: Puck) -> None:
    old = shown(puck.comes_back(*puck.begin()))
    new = shown(puck.comes_back(*puck.begin()))
    if old != new:
        assert puck.enter(old).status_code == 400
    assert puck.enter(new).status_code == 200


def test_a_refusal_at_the_service_is_said_in_the_browser_in_our_words(puck: Puck) -> None:
    back, answer = puck.begin()
    no = {"state": answer["state"], "error": "access_denied", "error_description": "Call 123"}
    assert puck.comes_back(back, no) == "/#sign-in-failed=cancelled"
    odd = {**no, "error": "<script>"}
    assert puck.comes_back(back, odd) == "/#sign-in-failed=other"
    # nothing a stranger sends that way ends the sign-in
    assert puck.enter(shown(puck.comes_back(back, answer))).status_code == 200


def test_a_code_the_vendor_does_not_take_is_said_in_the_window(puck: Puck) -> None:
    back, answer = puck.begin()
    said = puck.enter(shown(puck.comes_back(back, {**answer, "code": "bad"})))
    assert said.status_code == 400 and "client ID" in said.json()["detail"]
    assert puck.added() == []


def test_time_runs_out(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(handover.time, "monotonic", lambda: now[0])
    windows = handover.Handovers()
    session = windows.begin()
    code = windows.put(session, "https://puck.test/back")
    now[0] = handover.CODE_S
    with pytest.raises(handover.NoMatch, match="expired"):
        windows.take(session, code)
    late = windows.begin()
    now[0] += handover.WINDOW_S
    assert not windows.waits(late)
    with pytest.raises(handover.NoMatch, match="expired"):
        windows.put(late, "https://puck.test/back")

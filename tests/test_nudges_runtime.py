"""The release check (C2) and the feed's daily routine (C5). No request leaves the machine:
every relay here is a mock transport or a monkeypatched client."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from nanomuse.config import Settings
from nanomuse.llm import MockLLM
from nanomuse.schema import LLMResponse
from nanomuse.server import create_app, update
from nanomuse.server.service import MuseService


# ----------------------------------------------------------------------------- the server
@pytest.fixture()
def server(settings: Settings):  # noqa: ANN201
    settings.server.token = "secret-token"
    llm = MockLLM([])
    service = MuseService(settings, llm=llm)
    app = create_app(settings, service)
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield client, service, llm


def test_an_older_page_hears_that_it_never_asks_for_a_star(server):
    client, *_ = server
    view = client.get("/api/nudges").json()
    star = view["policy"]["star"]
    assert star["enabled"] is False and star["max_asks"] == 0
    assert not any(star["moments"].values())


# ----------------------------------------------------------------------------- release check
def test_release_check_asks_the_mirror_first_and_github_second(monkeypatch):
    asked: list[str] = []
    index = {
        "repo": "FelixSteindorff/PuckAgent",
        "releases": [
            {"tag": "v0.1.40", "name": "0.1.40", "published_at": "2026-10-01", "assets": []},
            {"tag": "v0.1.39", "name": "0.1.39", "published_at": "2026-09-20", "assets": []},
        ],
    }
    mirror_ok = True

    class Client:
        def __init__(self, *a, **k): ...

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, **kwargs):  # noqa: ANN001
            asked.append(url)
            if url == update.INDEX_URL:
                assert kwargs["timeout"] == update.INDEX_TIMEOUT_S
                if not mirror_ok:
                    raise update.httpx.ConnectError("mirror down")
                return httpx.Response(200, json=index, request=httpx.Request("GET", url))
            return httpx.Response(
                200,
                json={
                    "tag_name": "v0.1.41",
                    "html_url": "https://github.com/FelixSteindorff/PuckAgent/releases/tag/v0.1.41",
                },
                request=httpx.Request("GET", url),
            )

    monkeypatch.setattr(update.httpx, "AsyncClient", Client)
    monkeypatch.delenv("NANOMUSE_CLOUD_KEY", raising=False)
    monkeypatch.delenv("NANOMUSE_NO_UPDATE_CHECK", raising=False)

    check = update.UpdateCheck(True, current="0.1.35")
    view = asyncio.run(check.view())
    assert asked == [update.INDEX_URL]  # the mirror answered: GitHub is not asked
    assert view["latest"] == "0.1.40" and view["newer"] is True and view["source"] == "index"
    assert view["url"].endswith("/releases/tag/v0.1.40")
    assert view["download_url"] == update.DOWNLOAD_PAGE
    assert view["checked_at"] and datetime.fromisoformat(view["checked_at"]).tzinfo is not None
    # the cache holds for a day; "check now" asks again
    asyncio.run(check.view())
    assert len(asked) == 1
    mirror_ok = False
    view = asyncio.run(check.view(force=True))
    assert asked[1:] == [update.INDEX_URL, update.RELEASES_API]
    assert view["latest"] == "0.1.41" and view["source"] == "github" and view["error"] is None
    assert update.latest_from_index({"releases": [{"tag": "nightly"}]}) == ""
    assert (
        update.latest_from_index({"releases": [{"tag": "v0.1.2"}, {"tag": "v0.1.10"}]}) == "v0.1.10"
    )


async def test_a_test_version_is_ahead_of_what_is_published(monkeypatch):
    found = {"tag": "v1.2.0"}
    agents: list[str] = []

    class Client:
        def __init__(self, **_kwargs: object) -> None: ...
        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *_exc: object) -> None: ...
        async def get(self, url: str, headers: dict[str, str], **_kwargs: object):
            agents.append(headers["User-Agent"])
            request = update.httpx.Request("GET", url)
            return update.httpx.Response(200, json={"releases": [found]}, request=request)

    now = [0.0]
    monkeypatch.setattr(update.httpx, "AsyncClient", Client)
    monkeypatch.setattr(update.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(update, "enabled", lambda _setting: True)
    check = update.UpdateCheck(True, current="1.3.0")
    view = await check.view()
    assert (view["latest"], view["ahead"], view["newer"]) == ("1.2.0", True, False)
    assert agents == ["Puck/1.3.0"]
    # the release of the test version is likely the next news: asked again after an hour
    found["tag"] = "v1.3.0"
    now[0] = update.RETRY_S - 1
    assert (await check.view())["ahead"] is True
    now[0] = update.RETRY_S + 1
    view = await check.view()
    assert (view["latest"], view["ahead"], view["newer"]) == ("1.3.0", False, False)
    now[0] += update.CACHE_S - 1
    await check.view()
    assert len(agents) == 2


def test_api_update_check_now(server, monkeypatch):
    client, _, _ = server
    monkeypatch.delenv("NANOMUSE_CLOUD_KEY", raising=False)
    monkeypatch.delenv("NANOMUSE_NO_UPDATE_CHECK", raising=False)
    forced: list[bool] = []

    async def fake_view(self: update.UpdateCheck, force: bool = False) -> dict:
        forced.append(force)
        return {"current": self.current, "enabled": True, "latest": None, "newer": False}

    monkeypatch.setattr(update.UpdateCheck, "view", fake_view)
    client.get("/api/update")
    client.get("/api/update?refresh=1")
    assert forced == [False, True]


# ----------------------------------------------------------------------------- feed routine
def test_feed_routine_is_due_at_its_time_and_the_first_day_is_written_on_onboarding(server):
    client, service, llm = server
    service.set_feed_instructions("Short.")
    # written before today's (or yesterday's) scheduled time → due; after it → not
    scheduled = service.feed_scheduled_at()
    data = service.feed_posts()
    data["generated_at"] = (scheduled - timedelta(hours=5)).astimezone(UTC).isoformat()
    service._save_feed(data)
    assert service.feed_posts_due()
    data["generated_at"] = (scheduled + timedelta(minutes=1)).astimezone(UTC).isoformat()
    service._save_feed(data)
    assert not service.feed_posts_due()
    # a batch asked for by hand minutes ago is today's batch, even before the hour
    data["generated_at"] = datetime.now(UTC).isoformat()
    service._save_feed(data)
    assert not service.feed_posts_due()
    # the hour itself is honoured: "7:30" stored as "07:30", the scheduled moment has it
    service.set_feed_instructions(time="7:30")
    assert service.feed_scheduled_at().strftime("%H:%M") == "07:30"

    # the first run complete, a model there: the first feed day is written in the background
    service._save_feed({**service.feed_posts(), "posts": [], "generated_at": None})
    service.app.goals.create("Prepare the review", steps=["Draft the agenda"])
    service.settings.agent.user_profile = "Open each review with the decision."
    llm.script.append(
        LLMResponse(
            content=json.dumps(
                [
                    {
                        "title": "Day one",
                        "body": "Agenda: open with the decision, then review the draft.",
                        "form": "brief",
                        "why_now": "The review needs an agenda.",
                        "anchor": "S1",
                        "sources": [
                            {"id": "S1", "quote": "Draft the agenda"},
                            {"id": "S2", "quote": "Open each review with the decision."},
                        ],
                    }
                ]
            )
        )
    )
    r = client.post("/api/onboarded", json={"done": True})
    assert r.json() == {"onboarded": True, "feed_started": True}
    for _ in range(100):
        if service.feed_posts()["posts"]:
            break
        time.sleep(0.05)
    assert [p["title"] for p in service.feed_posts()["posts"]] == ["Day one"]
    assert service.feed_posts()["generated_at"]
    # with posts there already, onboarding again writes nothing
    assert client.post("/api/onboarded", json={"done": True}).json()["feed_started"] is False
    # background: the main thread saw no turn (a C1 task is a person-started turn)
    main = service.threads["main"]
    assert not [e for e in main.timeline.events if e.get("type") in ("user", "assistant")]


def test_feed_routine_backs_off_after_a_failed_batch(server, monkeypatch):
    client, service, llm = server
    service.set_feed_instructions("Short.")
    assert service.feed_posts_due()
    attempts = 0

    async def boom(n: int = 3, *, scheduled: bool = False) -> dict:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("model down")

    monkeypatch.setattr(service, "write_feed_posts", boom)
    asyncio.run(service._run_feed_routine())
    asyncio.run(service._run_feed_routine())
    assert attempts == 1  # the next try is an hour later, not the next tick
    service._feed_failed_at = None
    asyncio.run(service._run_feed_routine())
    assert attempts == 2

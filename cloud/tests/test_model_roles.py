"""The choice of model for every device, handed on to the runtime behind the relay."""

from __future__ import annotations

import json

import httpx
from test_accounts import auth, make
from test_cloud import sign_up


async def test_roles_are_read_and_chosen_through_the_relay():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "mac"))["api_key"]
    path = "/v1/me/models/roles"
    # an ordinary relay has no such choice
    assert (await client.get(path, headers=auth(key))).status_code == 404

    object.__setattr__(settings, "model_roles", True)
    seen: list[tuple[str, str, str, bytes]] = []

    def runtime(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers.get("authorization", ""), request.content))
        if b"huge" in request.content:
            return httpx.Response(400, json={"error": {"message": "no model 'huge'"}})
        if b"down" in request.content:
            return httpx.Response(401, json={"error": {"message": "bad local token"}})
        return httpx.Response(200, json={"on": True})

    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(runtime))
    assert (await client.get(path)).status_code == 401 and not seen
    assert (await client.get(path, headers=auth(key))).json() == {"on": True}
    body = {"role": "chat", "source": "ep-1", "model": "big", "extra": "x"}
    assert (await client.put(path, headers=auth(key), json=body)).status_code == 200
    method, url, bearer, content = seen[-1]
    assert (method, url) == ("PUT", settings.upstream_base.rstrip("/") + "/roles")
    assert bearer == f"Bearer {settings.upstream_key}"
    assert json.loads(content) == {"role": "chat", "source": "ep-1", "model": "big"}
    bad = await client.put(path, headers=auth(key), json={**body, "model": "huge"})
    assert bad.status_code == 400 and "huge" in bad.json()["error"]["message"]
    # the relay's own key being wrong is not the person's sign-in being wrong
    assert (await client.put(path, headers=auth(key), json={**body, "model": "down"})).status_code == 502


async def test_the_models_page_goes_through_the_relay():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "mac"))["api_key"]
    path = "/v1/me/models/page"
    assert (await client.get(path, headers=auth(key))).status_code == 404

    object.__setattr__(settings, "model_roles", True)
    seen: list[tuple[str, str, bytes]] = []

    def runtime(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.content))
        return httpx.Response(200, json={"on": True, "error": {"code": "in_use", "detail": ""}})

    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(runtime))
    assert (await client.post(path, json={"op": "scan"})).status_code == 401 and not seen
    assert (await client.get(path, headers=auth(key))).json()["on"] is True
    assert seen[-1][1].endswith("/page")
    # what an app has words for is handed on, and nothing else
    await client.get(f"{path}?speech=1&standin=1&other=1", headers=auth(key))
    assert seen[-1][1].endswith("/page?speech=1&standin=1")
    await client.get(f"{path}?speech=1&standin=1&call=1", headers=auth(key))
    assert seen[-1][1].endswith("/page?speech=1&standin=1&call=1")
    body = {"op": "remove", "provider": "ep-1", "tasks": ["chat"]}
    assert (await client.post(path, headers=auth(key), json=body)).json()["error"]["code"] == "in_use"
    assert seen[-1][:2] == ("POST", settings.upstream_base.rstrip("/") + "/page")
    assert json.loads(seen[-1][2]) == body
    assert (await client.post(path, headers=auth(key), json={**body, "x": "y" * 40_000})).status_code == 400


async def test_goals_and_routines_are_changed_through_the_relay():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "mac"))["api_key"]
    path = "/v1/me/plan"
    assert (await client.post(path, headers=auth(key), json={"op": "goal_new"})).status_code == 404

    object.__setattr__(settings, "model_roles", True)
    seen: list[tuple[str, str, bytes]] = []

    def runtime(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.content))
        if b"gone" in request.content:
            return httpx.Response(410, json={"error": {"message": "no such goal"}})
        return httpx.Response(200, json={"id": "g_1", "plan": {"goals": []}})

    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(runtime))
    assert (await client.post(path, json={"op": "goal_new"})).status_code == 401 and not seen
    body = {"op": "goal_new", "title": "Run"}
    assert (await client.post(path, headers=auth(key), json=body)).json()["id"] == "g_1"
    assert seen[-1][:2] == ("POST", settings.upstream_base.rstrip("/") + "/plan") and json.loads(seen[-1][2]) == body
    assert (await client.get(path, headers=auth(key))).status_code == 200 and seen[-1][0] == "GET"
    gone = await client.post(path, headers=auth(key), json={"op": "goal_change", "id": "gone"})
    assert gone.status_code == 410 and "no such goal" in gone.json()["error"]["message"]
    assert (await client.post(path, headers=auth(key), json={**body, "description": "x" * 40_000})).status_code == 400


async def test_rooms_and_files_come_through_the_relay():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "mac"))["api_key"]
    assert (await client.get("/v1/me/files/a.txt", headers=auth(key))).status_code == 404

    object.__setattr__(settings, "model_roles", True)
    seen: list[str] = []

    def runtime(request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode()
        seen.append(path)
        if path.endswith("gone.txt"):
            return httpx.Response(410, json={"error": {"message": "no such file"}})
        if "/files/" in path:
            return httpx.Response(200, content=b"%PDF bytes")
        return httpx.Response(200, json={"files": []} if path.endswith("/files") else {"stamp": "s"})

    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(runtime))
    assert (await client.get("/v1/me/rooms")).status_code == 401
    assert (await client.get("/v1/me/files/a.txt")).status_code == 401 and not seen
    assert (await client.get("/v1/me/rooms", headers=auth(key))).json() == {"stamp": "s"}
    assert (await client.get("/v1/me/files", headers=auth(key))).json() == {"files": []}
    got = await client.get("/v1/me/files/reports/Mai%20%C3%BCber.pdf", headers=auth(key))
    assert got.content == b"%PDF bytes" and got.headers["cache-control"] == "no-store"
    assert seen[-1].endswith("/files/reports/Mai%20%C3%BCber.pdf")
    assert (await client.get("/v1/me/files/gone.txt", headers=auth(key))).status_code == 410
    count = len(seen)
    assert (await client.get("/v1/me/files/a/%2E%2E/%2E%2E/plan", headers=auth(key))).status_code == 400
    assert len(seen) == count


async def test_the_avatar_studio_is_reached_through_the_relay():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138088", "mac"))["api_key"]
    path = "/v1/me/avatar"
    # a relay without a runtime
    assert (await client.get(path, headers=auth(key))).status_code == 404
    assert (await client.get(f"{path}/s1/0", headers=auth(key))).status_code == 404

    object.__setattr__(settings, "model_roles", True)
    seen: list[tuple[str, str, bytes]] = []
    old = False

    def runtime(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.raw_path.decode(), request.content))
        if old:
            return httpx.Response(404, json={"detail": "Not Found"})
        if request.url.path.endswith("/s1/2"):
            return httpx.Response(200, content=b"picture")
        if "/avatar/" in request.url.path:
            return httpx.Response(410, json={"error": {"message": "no such picture"}})
        return httpx.Response(200, json={"available": True, "current": None})

    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(runtime))
    for call in (client.get(path), client.post(path, json={"op": "moods"}), client.get(f"{path}/s1/2")):
        assert (await call).status_code == 401
    assert not seen
    assert (await client.get(path, headers=auth(key))).json()["available"] is True
    body = {"op": "begin", "description": "a robot owl"}
    assert (await client.post(path, headers=auth(key), json=body)).status_code == 200
    assert seen[-1][0] == "POST" and seen[-1][1].endswith("/avatar") and json.loads(seen[-1][2]) == body
    assert (await client.post(path, headers=auth(key), json={**body, "x": "y" * 5000})).status_code == 400
    got = await client.get(f"{path}/s1/2", headers=auth(key))
    assert got.content == b"picture" and got.headers["cache-control"] == "no-store"
    assert (await client.get(f"{path}/s1/3", headers=auth(key))).status_code == 410
    # a session id cannot leave the studio
    await client.get(f"{path}/..%2F..%2Fplan/3", headers=auth(key))
    assert "/../" not in seen[-1][1]
    # a runtime from before this passage: the app hears that it is too old, not that it is gone
    old = True
    for answer in (await client.get(path, headers=auth(key)), await client.post(path, headers=auth(key), json=body)):
        assert answer.status_code == 404 and answer.json()["error"]["code"] == "too_old"


async def test_the_followed_sources_are_reached_through_the_relay():
    app, client, sender, _up, _cloud, settings = make()
    key = (await sign_up(client, sender, "13800138089", "mac"))["api_key"]
    path = "/v1/me/watches"
    assert (await client.get(path, headers=auth(key))).status_code == 404
    object.__setattr__(settings, "model_roles", True)
    seen: list[tuple[str, str, bytes]] = []
    old = False

    def runtime(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.content))
        return httpx.Response(404, json={"detail": "Not Found"}) if old else httpx.Response(200, json={"watches": []})

    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(runtime))
    assert (await client.get(path)).status_code == 401 and not seen
    assert (await client.get(path, headers=auth(key))).json() == {"watches": []}
    body = {"op": "take_over", "watches": [{"kind": "feed", "target": "https://example.org/" + "a" * 400, "status": "active"}] * 500}
    assert (await client.post(path, headers=auth(key), json=body)).status_code == 200
    assert seen[-1][0] == "POST" and seen[-1][1].endswith("/watches") and json.loads(seen[-1][2]) == body
    old = True
    answer = await client.post(path, headers=auth(key), json=body)
    assert answer.status_code == 404 and answer.json()["error"]["code"] == "too_old"

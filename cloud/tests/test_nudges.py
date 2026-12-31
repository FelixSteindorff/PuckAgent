"""Nobody is asked for a star on GitHub: apps from before 0.38 ask the relay when they may, and
hear "never", also where an operator had stored a policy of their own."""

from __future__ import annotations

from test_accounts import auth, make
from test_cloud import sign_up

ADMIN = {"X-Admin-Token": "admin"}


async def test_older_apps_hear_never():
    app, client, sender, up, cloud, settings = make()
    cloud.db.settings_put("nudges", {"version": 7, "star": {"enabled": True, "text": "please"}})
    policy = (await client.get("/v1/nudges")).json()
    star = policy["star"]
    assert star["enabled"] is False and star["max_asks"] == 0 and star["text"] == ""
    assert not any(star["moments"].values())
    # the shape those apps read: every key they knew is there
    assert set(star) == {"enabled", "url", "moments", "cooldown_days", "max_asks", "text", "text_zh"}
    assert set(star["moments"]) == {"signed_in", "tasks", "new_look", "exhausted", "days_used", "goal_done"}
    key = (await sign_up(client, sender, "13800138000", "pixel"))["api_key"]
    me = (await client.get("/v1/me", headers=auth(key))).json()
    assert me["nudges"] == policy
    assert (await client.get("/v1/admin/nudges", headers=ADMIN)).status_code == 404
    assert (await client.put("/v1/admin/nudges", headers=ADMIN, json={"star": {"enabled": True}})).status_code == 404

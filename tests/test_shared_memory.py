"""What remember and forget do to MEMORY.md, and the plan other devices see."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nanomuse.cloud import CloudError
from nanomuse.goals import GoalStore
from nanomuse.hub.docs_sync import DocsSync
from nanomuse.memory import MemoryStore
from nanomuse.persona_docs import PersonaDocStore
from nanomuse.reminders import ReminderStore
from nanomuse.server.shared_plan import SharedPlan
from nanomuse.tools.memory_tools import Forget, Remember


@pytest.mark.asyncio
async def test_remember_and_forget_keep_the_shared_memory(tmp_path: Path) -> None:
    docs = PersonaDocStore(tmp_path)
    docs.write("memory", "# Memory\n\n## Work\n- Office on Monday\n")
    changed: list[str] = []
    docs.on_change(changed.append)
    store = MemoryStore(tmp_path / "m.db")
    remember, forget = Remember(store=store, docs=docs), Forget(store=store, docs=docs)

    await remember.execute(content="Likes window seats")
    await remember.execute(content="Likes window seats")
    text = docs.read("memory")
    assert text.count("- Likes window seats") == 1 and "- Office on Monday" in text
    assert changed == ["memory"]

    old = store.matching("window")[0]
    await remember.execute(content="Likes aisle seats", replaces=old.id)
    text = docs.read("memory")
    assert "window" not in text and "- Likes aisle seats" in text

    # a line another device wrote is forgotten too, headings stay
    out = await forget.execute(query="office")
    assert "shared MEMORY.md" in out.output
    assert docs.read("memory") == "# Memory\n\n## Work\n- Likes aisle seats\n"
    await forget.execute(memory_id=store.matching("aisle")[0].id)
    assert "aisle" not in docs.read("memory")


@pytest.mark.asyncio
async def test_plan_goes_out_once_per_change(tmp_path: Path) -> None:
    sent: list[dict] = []

    class Cloud:
        api_key = ""

        async def _request(self, method: str, path: str, body: dict) -> dict:
            assert (method, path) == ("PUT", "/v1/me/docs/plan")
            # as the relay does: a change has to name the revision it replaces
            if sent and body.get("base_rev") != len(sent):
                raise CloudError(409, "doc_conflict", "newer", {"current": {"rev": len(sent)}})
            sent.append(json.loads(body["content"]))
            return {"rev": len(sent)}

    app = SimpleNamespace(
        docs=PersonaDocStore(tmp_path),
        goals=GoalStore(tmp_path / "g.db"),
        reminders=ReminderStore(tmp_path / "r.db"),
    )
    hub = SimpleNamespace(
        svc=SimpleNamespace(
            app=app,
            roles=SimpleNamespace(on=True),
            interests_view=lambda: [],
            settings=SimpleNamespace(sentinel=SimpleNamespace(mode="ask")),
            mail_text_notified=False,
            voice=SimpleNamespace(view=dict),
        ),
        cloud=Cloud(),
        device_id="d",
        signed_in=True,
        _key=lambda: "k",
    )
    hub.svc.rooms = SimpleNamespace(badge=dict, ops=dict)
    hub.svc.shared_plan = SharedPlan(hub.svc)
    sync = DocsSync(hub)
    app.goals.create("Read more", "", ["Pick a book"])
    app.reminders.create("Weekly look back", repeat="weekly mon 09:00", kind="task")
    assert await sync.push_plan() and await sync.push_plan()
    assert len(sent) == 1
    assert sent[0]["goals"][0]["next"] == "Pick a book"
    assert sent[0]["routines"][0]["repeat"] == "weekly mon 09:00"
    app.goals.set_status(app.goals.list()[0].id, "done")
    await sync.push_plan()
    assert sent[1]["goals"] == []
